"""Finite context partitions for standalone TARL optional Boolean and string fields."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from itertools import product
from math import prod
from typing import Any

from utf.tarl.context import ContextResolutionError, PreparedContext, prepare_context
from utf.tarl.core import EOF, EQEQ, IDENT, LPAREN, NE, PolicyParser, SafeExpr
from utf.tarl.schema import ContextSchema
from utf.tarl.spec import TarlPolicy

_MAX_CONTEXTS = 4096
_MAX_RULE_EVALUATIONS = 65_536
_MAX_RULES = 128
_ABSENT = object()


class UnsupportedOptionalAnalysis(ValueError):
    """The optional Boolean model cannot reason exactly about this policy."""


def _has_optional_rule(policy: TarlPolicy, names: frozenset[str]) -> bool:
    for rule in policy.rules:
        try:
            tokens = PolicyParser._tokenize(rule.condition)
        except (SafeExpr.ParseError, ValueError):
            continue
        if any(
            token.type == IDENT
            and token.value.upper() in names
            and following.type == LPAREN
            for token, following in zip(tokens, tokens[1:], strict=False)
        ):
            return True
    return False


def _uses_optional(policies: tuple[TarlPolicy, ...], names: frozenset[str]) -> bool:
    for policy in policies:
        if _has_optional_rule(policy, names):
            return True
        source = policy.source.upper()
        if any(name in source for name in names):
            try:
                source_policy = PolicyParser.parse(policy.source)
            except (SafeExpr.ParseError, ValueError):
                continue
            if _has_optional_rule(source_policy, names):
                return True
    return False


def uses_optional_boolean(policies: tuple[TarlPolicy, ...]) -> bool:
    return _uses_optional(policies, frozenset({"IS_TRUE"}))


def uses_optional_field(policies: tuple[TarlPolicy, ...]) -> bool:
    return _uses_optional(policies, frozenset({"IS_TRUE", "VALUE_OR"}))


def _condition_kind(
    node: tuple,
    kinds: dict[str, str],
    literals: set[str],
    *,
    disclosure_grants: set[str] | None = None,
) -> str:
    def kind_of(part: tuple) -> str:
        return _condition_kind(
            part, kinds, literals, disclosure_grants=disclosure_grants
        )

    tag = node[0]
    if tag == "string":
        literals.add(node[1])
        return "string"
    if tag == "bool":
        return "bool"
    if tag in {"ident", "attr", "is_true"}:
        name = node[1] if tag == "ident" else ".".join(node[1])
        kind = kinds.get(name)
        if kind is None or (tag == "is_true" and kind != "bool"):
            raise UnsupportedOptionalAnalysis(f"unsupported field '{name}'")
        return kind
    if tag == "value_or":
        name = ".".join(node[1])
        kind = kinds.get(name)
        if kind is None or kind != kind_of(node[2]):
            raise UnsupportedOptionalAnalysis(f"unsupported fallback for '{name}'")
        return kind
    if tag in {"and", "or", "not"}:
        if all(kind_of(part) == "bool" for part in node[1:]):
            return "bool"
    elif tag == "compare":
        _, operator, left, right = node
        if operator in {EQEQ, NE}:
            kind = kind_of(left)
            if kind in {"bool", "string"} and kind == kind_of(right):
                if (
                    kind == "bool"
                    or disclosure_grants is not None
                    or "string" in {left[0], right[0]}
                ):
                    return "bool"
                raise UnsupportedOptionalAnalysis(
                    "string equality requires a string literal on one side"
                )
    elif tag in {"in", "not_in"}:
        left, right = node[1:]
        if (
            disclosure_grants is not None
            and left[0] == "string"
            and right == ("ident", "authority_grants")
        ):
            disclosure_grants.add(left[1])
            return "bool"
        if right[0] == "set":
            kind = kind_of(left)
            if kind in {"string", "bool"} and all(
                kind_of(item) == kind and (kind == "bool" or item[0] == "string")
                for item in right[1]
            ):
                return "bool"
    raise UnsupportedOptionalAnalysis(f"unsupported condition expression '{tag}'")


@dataclass(frozen=True)
class _CompiledPolicy:
    schema: ContextSchema
    conditions: tuple[tuple, ...]

    def matches(self, context: PreparedContext) -> tuple[bool, ...] | None:
        if self.schema.validate(context):
            return None
        return tuple(
            SafeExpr._eval_node(node, context.canonical) for node in self.conditions
        )


def _check_policy_metadata(policy: TarlPolicy) -> None:
    if policy.parent or policy.composition or policy.includes or policy.has_stop:
        raise UnsupportedOptionalAnalysis("policy composition is outside the model")
    if any(
        value is not None
        for value in (
            policy.supersedes,
            policy.valid_from,
            policy.valid_until,
            policy.on_expiry,
            policy.if_unresolved_after,
            policy.revert_to,
        )
    ) or any(rule.duration_seconds is not None for rule in policy.rules):
        raise UnsupportedOptionalAnalysis("time-bound policies are outside the model")


def _compile(policy: TarlPolicy, literals: set[str]) -> _CompiledPolicy:
    from utf.thirsty_lang.proof_obligations import derive_context_schema

    _check_policy_metadata(policy)
    parsed = PolicyParser.parse(policy.source)
    _check_policy_metadata(parsed)
    if [str(rule) for rule in parsed.rules] != [str(rule) for rule in policy.rules]:
        raise UnsupportedOptionalAnalysis("policy rules differ from the schema source")
    derived = derive_context_schema(policy.source)
    if not derived.complete:
        raise UnsupportedOptionalAnalysis("the derived context schema is incomplete")
    schema = ContextSchema.from_dict(derived.to_dict())
    kinds = {}
    for spec in schema.fields:
        if spec.kinds not in {("bool",), ("string",)}:
            raise UnsupportedOptionalAnalysis(
                f"field '{spec.name}' is outside the Boolean and string model"
            )
        kinds[spec.name] = spec.kinds[0]
    conditions = []
    for rule in policy.rules:
        parser = SafeExpr(PolicyParser._tokenize(rule.condition))
        node = parser.parse_expr()
        if (
            parser.current().type != EOF
            or _condition_kind(node, kinds, literals) != "bool"
        ):
            raise UnsupportedOptionalAnalysis("expected a complete Boolean condition")
        conditions.append(node)
    return _CompiledPolicy(schema, tuple(conditions))


@dataclass
class _Path:
    children: dict[str, _Path] = field(default_factory=dict)
    kinds: set[str] = field(default_factory=set)

    def scalar_examples(self, strings: list[str]) -> list[Any]:
        # One invalid scalar also represents a non-object at an ancestor path.
        values = [_ABSENT, None]
        if "bool" in self.kinds:
            values.extend((False, True))
        if "string" in self.kinds:
            values.extend(strings)
        return values

    def object_count(self, strings: list[str]) -> int:
        return prod(
            len(child.scalar_examples(strings))
            + (child.object_count(strings) if child.children else 0)
            for child in self.children.values()
        )

    def object_examples(self, strings: list[str]) -> Iterator[dict[str, Any]]:
        def values(child: _Path) -> list[Any]:
            examples = child.scalar_examples(strings)
            if child.children:
                examples.extend(child.object_examples(strings))
            return examples

        for row in product(*(values(child) for child in self.children.values())):
            yield {
                key: value
                for key, value in zip(self.children, row, strict=True)
                if value is not _ABSENT
            }


@dataclass(frozen=True)
class ContextCase:
    context: dict[str, Any]
    # None means that this policy denies before evaluating any rule.
    matches: tuple[tuple[bool, ...] | None, ...]


def partition_cases(*policies: TarlPolicy) -> list[ContextCase]:
    """One normalized JSON context for every distinguishable input class."""
    rule_count = sum(len(policy.rules) for policy in policies)
    if rule_count > _MAX_RULES:
        raise UnsupportedOptionalAnalysis(
            "too many rules for optional Boolean analysis"
        )
    try:
        literals: set[str] = set()
        compiled = [_compile(policy, literals) for policy in policies]
        other = "<other>"
        while other in literals:
            other += "_"
        strings = [*sorted(literals), other]

        paths = _Path()
        for model in compiled:
            for spec in model.schema.fields:
                branch = paths
                for part in spec.name.split("."):
                    branch = branch.children.setdefault(part, _Path())
                branch.kinds.update(spec.kinds)
        case_count = paths.object_count(strings)
        if (
            case_count > _MAX_CONTEXTS
            or case_count * rule_count > _MAX_RULE_EVALUATIONS
        ):
            raise UnsupportedOptionalAnalysis(
                f"optional Boolean analysis exceeds the context budget ({case_count} classes)"
            )

        cases = []
        for context in paths.object_examples(strings):
            prepared = prepare_context(context)
            cases.append(
                ContextCase(
                    context, tuple(model.matches(prepared) for model in compiled)
                )
            )
        return cases
    except UnsupportedOptionalAnalysis:
        raise
    except (
        ContextResolutionError,
        SafeExpr.ParseError,
        ValueError,
        RecursionError,
    ) as exc:
        raise UnsupportedOptionalAnalysis(
            f"policy or context could not be modeled: {exc}"
        ) from exc
