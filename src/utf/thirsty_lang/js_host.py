"""Runtime support for Node artifacts built with a host-selected TARL policy."""

import json
import os
import shutil
import sqlite3
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast

from utf.tarl.archive import TarlAuditArchive
from utf.tarl.launch_binding import LaunchBinding
from utf.tarl.schema import ContextSchema
from utf.thirsty_lang import (
    async_dns as dns_tasks,
)
from utf.thirsty_lang import (
    async_https as https_tasks,
)
from utf.thirsty_lang import (
    js_async_dns,
    js_async_https,
    js_casing,
    js_dns,
    js_https,
    js_https_stream,
    js_log,
    js_tasks,
    js_timezone,
    js_toml,
    js_url,
    js_yaml,
)
from utf.thirsty_lang.execution import (
    FILE_INPUT_LIMIT_ERROR,
    FILE_OUTPUT_LIMIT_ERROR,
    INTEGER_BITS_ENV,
    TOTAL_SEQUENCE_LIMIT_ERROR,
    ExecutionLimits,
)
from utf.thirsty_lang.js_binary import BINARY_RUNTIME
from utf.thirsty_lang.js_crypto import COMPUTE, CRYPTO_RUNTIME, ENTROPY_OPS
from utf.thirsty_lang.js_csv import CSV_RUNTIME
from utf.thirsty_lang.js_file_lines import FILE_LINES_RUNTIME
from utf.thirsty_lang.js_generators import (
    GENERATOR_ITEM_CHECK,
    GENERATOR_ITERATION,
    GENERATOR_RUNTIME,
    GENERATOR_TERMINAL_HOOKS,
)
from utf.thirsty_lang.js_grapheme import REPLY_OPS, REPLY_TYPES
from utf.thirsty_lang.js_grapheme import RUNTIME as GRAPHEME_RUNTIME
from utf.thirsty_lang.js_input import DIRECTORY_ENTRY_LIMIT, INPUT_LIMIT
from utf.thirsty_lang.js_sqlite_snapshot import SQLITE_SNAPSHOT_RUNTIME
from utf.thirsty_lang.js_statistics import RUNTIME as STATISTICS_RUNTIME
from utf.thirsty_lang.js_stdin import launch_with_stdin
from utf.thirsty_lang.js_stdlib import (
    FILE_CHUNK_RUNTIME,
    GUEST_OPERATION_FAILED,
    JSON_INTEGER_DIGITS,
    JSON_TEXT_LIMIT,
    JSON_WIRE_LIMIT,
    NODE_STDLIB,
    RANGE_ITERATION,
    RANGE_RUNTIME,
    RANGE_TAG,
    RESERVOIR_RUNTIME,
    SEQUENCE_STOP_STATUS,
)
from utf.thirsty_lang.js_tscgb import TSCGB_RUNTIME
from utf.thirsty_lang.js_unfold import (
    STREAM_OPERATOR_EXPORTS,
    STREAM_OPERATOR_RUNTIME,
    UNFOLD_CONTRACT,
    UNFOLD_DISPLAY,
    UNFOLD_ITEM_CHECK,
    UNFOLD_ITERATION,
    UNFOLD_REFINEMENT,
    UNFOLD_RUNTIME,
    UNFOLD_TAG,
)
from utf.thirsty_lang.mutable_contracts import MAX_DICTIONARY_ENTRIES
from utf.thirsty_lang.network_budget import NETWORK_INPUT_ENV, NETWORK_OPERATIONS_ENV
from utf.thirsty_lang.node_file_output import (
    BUDGET_ENV,
    FILE_INPUT_STOP_STATUS,
    FILE_OUTPUT_STOP_STATUS,
    file_output_budget,
)
from utf.thirsty_lang.package_manager import content_integrity, runtime_integrity
from utf.thirsty_lang.source_diagnostics import DebugSite
from utf.thirsty_lang.typesys import (
    AnyType,
    DictType,
    EnumType,
    FountainType,
    FunctionType,
    InterfaceType,
    PositionalTupleType,
    QuenchedType,
    RangeType,
    ReservoirType,
    ResultType,
    SetType,
    StringType,
    StructType,
    TaskType,
    TupleType,
    Type,
    UnfoldType,
    UnknownTypeName,
    is_portable_key_type,
    type_from_name,
)

if TYPE_CHECKING:
    from utf.thirsty_lang.release_channel import ReleaseChannel

_SET_CONTRACT = r"""    if (expected[0] === 'Set') {
      if (!(value instanceof __GuestSet)) {
        throw new TypeError(loc + ': typed value requires ' + __contractName(expected));
      }
      if (expected[1] !== 'Any') {
        for (const member of value) visit(member, expected[1], depth + 1);
      }
      return;
    }
"""

_TUPLE_CONTRACT = r"""    if (expected[0] === 'Tuple') {
      const tuple = __immutableSequences.get(value);
      if (tuple?.kind !== 'tuple') {
        throw new TypeError(loc + ': typed value requires ' + __contractName(expected));
      }
      if (expected[1] !== 'Any') {
        for (const member of tuple.items) visit(member, expected[1], depth + 1);
      }
      return;
    }
"""

_POSITIONAL_TUPLE_HOOKS = {
    "/*__POSITIONAL_TUPLE_ASSIGN__*/": r"""  if (!exact && Array.isArray(source) && Array.isArray(target) &&
      source[0] === 'TupleShape' && target[0] === 'Tuple') {
    return source.slice(1).every(member => __assignContract(member, target[1]));
  }
""",
    "/*__POSITIONAL_TUPLE_NAME__*/": r"""  if (kind === 'TupleShape') {
    return 'Tuple[' + contract.slice(1).map(__contractName).join(', ') + ']';
  }
""",
    "/*__POSITIONAL_TUPLE_REFINE__*/": r"""  if (Array.isArray(previous) && Array.isArray(required) &&
      previous[0] === 'TupleShape' && required[0] === 'TupleShape') {
    if (previous.length !== required.length) {
      throw new TypeError(loc + ': incompatible writable contracts ' + __contractName(previous) + ' and ' + __contractName(required));
    }
    return ['TupleShape', ...previous.slice(1).map((item, index) => __refine(item, required[index + 1], loc))];
  }
""",
    "/*__POSITIONAL_TUPLE_BIND__*/": r"""    if (expected[0] === 'TupleShape') {
      const tuple = __immutableSequences.get(value);
      if (tuple?.kind !== 'tuple' || tuple.items.length !== expected.length - 1) {
        throw new TypeError(loc + ': typed value requires ' + __contractName(expected));
      }
      for (let index = 0; index < tuple.items.length; ++index) {
        visit(tuple.items[index], expected[index + 1], depth + 1);
      }
      return;
    }
""",
}

_CALLABLE_HOOKS = {
    "/*__CALLABLE_RUNTIME__*/": r"""const __callableSignatures = new WeakMap();
function __assignContract(source, target, exact = false) {
  if (source === target) return true;
  if (!exact && (target === 'Any' || (source === 'Int' && target === 'Float'))) return true;
/*__TASK_JOIN_ASSIGN__*//*__POSITIONAL_TUPLE_ASSIGN__*/  if (!Array.isArray(source) || !Array.isArray(target) ||
      source[0] !== target[0] || source.length !== target.length) return false;
  const kind = source[0];
  if (kind === 'Callable') {
    if (!__assignContract(source[1], target[1], exact)) return false;
    for (let index = 2; index < source.length; ++index) {
      if (!__assignContract(target[index], source[index], exact)) return false;
    }
    return true;
  }
  const invariant = exact || kind === 'Reservoir' || kind === 'Dict' ||
    kind === 'Quenched' || kind === 'Unfold' || kind === 'Nominal';
  for (let index = 1; index < source.length; ++index) {
    if (!__assignContract(source[index], target[index], invariant)) return false;
  }
  return true;
}
""",
    "/*__CALLABLE_NAME__*/": r"""  if (kind === 'Callable') {
    return 'Callable[' + [...contract.slice(2), member].map(__contractName).join(', ') + ']';
  }
""",
    "/*__CALLABLE_REFINEMENT__*/": r"""  if (previous?.[0] === 'Callable' && required?.[0] === 'Callable') {
    if (__assignContract(previous, required, true)) return previous;
    throw new TypeError(loc + ': incompatible writable contracts ' + __contractName(previous) + ' and ' + __contractName(required));
  }
""",
    "/*__CALLABLE_BIND__*/": r"""    if (expected[0] === 'Callable') {
      const declared = __callableSignatures.get(value);
      if (!declared || !__assignContract(declared, expected)) {
        throw new TypeError(loc + ': typed value requires ' + __contractName(expected));
      }
      return;
    }
""",
    "/*__CALLABLE_ENUM__*/": (
        "  __callableSignatures.set(constructor, ['Callable', ['Nominal', tag], 'String']);\n"
    ),
    "/*__CALLABLE_STRUCT__*/": (
        "  __callableSignatures.set(construct, ['Callable', ['Nominal', tag], ...fields.map(([, type]) => type)]);\n"
    ),
}
_INTERFACE_RUNTIME = r"""
function __defineInterface(name, tag, methods, loc) {
  const parameters = methods.map(([method]) => method);
  const contracts = methods.map(([, , contract]) => contract);
  const construct = __stdlibFunction((...implementations) => {
    __bindValues(implementations.map((value, index) => [value, contracts[index]]), loc);
    const record = new Map();
    for (const [index, [method, names, contract]] of methods.entries()) {
      __step(loc);
      const dispatch = __stdlibFunction((...args) => {
        __bindValues(args.map((argument, slot) => [argument, contract[slot + 2]]), loc);
        const value = __call(implementations[index], args, loc);
        return __bindCollection(value, contract[1], loc);
      }, names.length);
      __callParameters.set(dispatch, [names, names.length]);
      __callableSignatures.set(dispatch, contract);
      record.set(method, dispatch);
    }
    const value = Object.freeze(Object.create(null));
    __nominalValues.set(value, {kind: 'interface', name, tag, record});
    return value;
  }, parameters.length);
  __callParameters.set(construct, [parameters, parameters.length]);
  __callableSignatures.set(construct, ['Callable', ['Nominal', tag], ...contracts]);
  return construct;
}
"""
_INTERFACE_HOOKS = {
    "/*__INTERFACE_READONLY__*/": (
        "  if (nominal?.kind === 'interface') throw new TypeError(loc + ': Interface methods are read-only');\n"
    ),
    "/*__INTERFACE_DISPLAY__*/": (
        "  if (nominal.kind === 'interface') return '<' + nominal.name + ' interface>';\n"
    ),
    "/*__INTERFACE_EQUALITY__*/": "  if (left.kind === 'interface') return false;\n",
}

_ENUM_MATCH_RUNTIME = r"""
function __matchEnum(value, constructor, labels, loc) {
  const declared = __enumMembers.get(constructor);
  if (!declared) throw new TypeError(loc + ": match requires an enum constructor after 'as'");
  const member = __nominalValues.get(value);
  if (member?.kind !== 'enum' || declared.variants.get(member.variant) !== value) {
    throw new TypeError(loc + ': match subject must be a value of the selected enum');
  }
  if (labels.length !== declared.variants.size) {
    throw new Error(loc + ': match cases must cover every enum variant');
  }
  const seen = new Set();
  for (const label of labels) {
    __step(loc);
    if (!declared.variants.has(label) || seen.has(label)) {
      throw new Error(loc + ': match cases must cover every enum variant exactly once');
    }
    seen.add(label);
  }
  return member.variant;
}
"""

_PAYLOAD_ENUM_RUNTIME = r"""
function __definePayloadEnum(name, tag, entries, loc) {
  const fields = new Map(entries);
  const variants = new Map();
  function create(variant, items) {
    const value = Object.freeze(Object.create(null));
    const fieldNames = fields.get(variant).map(([field]) => field);
    __nominalValues.set(value, {
      kind: 'enum_payload', name, tag, variant, fieldNames, items: Object.freeze(items)
    });
    return value;
  }
  const constructor = __stdlibFunction(value => {
    const member = __nominalValues.get(value);
    if (member?.kind === 'enum_payload' && member.tag === tag) return value;
    const singleton = variants.get(value);
    if (typeof singleton === 'object') return singleton;
    throw new TypeError(loc + ": '" + name + "' requires a named payload variant constructor");
  }, 1);
  for (const [variant, schema] of entries) {
    __step(loc);
    if (schema.length === 0) {
      variants.set(variant, create(variant, []));
      continue;
    }
    const factory = __stdlibFunction((...args) => {
      __bindValues(schema.map(([, contract], slot) => [args[slot], contract]), loc);
      return create(variant, args);
    }, schema.length);
    __callParameters.set(factory, [schema.map(([field]) => field), schema.length]);
    __callableSignatures.set(factory, ['Callable', ['Nominal', tag], ...schema.map(([, type]) => type)]);
    variants.set(variant, factory);
  }
  __callableSignatures.set(constructor, ['Callable', ['Nominal', tag], 'String']);
  __enumMembers.set(constructor, {name, tag, variants, fields});
  return constructor;
}
function __matchPayloadEnum(value, constructor, patterns, loc) {
  const declared = __enumMembers.get(constructor);
  if (!declared) throw new TypeError(loc + ": match requires an enum constructor after 'as'");
  const member = __nominalValues.get(value);
  const matches = declared.fields
    ? member?.kind === 'enum_payload' && member.tag === declared.tag
    : member?.kind === 'enum' && declared.variants.get(member.variant) === value;
  if (!matches) throw new TypeError(loc + ': match subject must be a value of the selected enum');
  if (patterns.length !== declared.variants.size) {
    throw new Error(loc + ': match cases must cover every enum variant');
  }
  const seen = new Set();
  for (const [label, arity] of patterns) {
    __step(loc);
    if (!declared.variants.has(label) || seen.has(label)) {
      throw new Error(loc + ': match cases must cover every enum variant exactly once');
    }
    if (arity !== null && arity !== (declared.fields?.get(label)?.length ?? 0)) {
      throw new Error(loc + ": Invalid payload bindings for case '" + label + "'");
    }
    seen.add(label);
  }
  return [member.variant, member.items ?? []];
}
"""
_PAYLOAD_ENUM_EQUALITY = "  if (left.kind === 'enum_payload' || right.kind === 'enum_payload') return false;\n"

_TASK_CONTRACT = f"""    if (expected[0] === 'Task') {{
      const tag = __nominalValues.get(value)?.tag;
      if ((tag !== '{dns_tasks.TASK_TAG}' && tag !== '{https_tasks.TASK_TAG}') ||
          (expected[1] !== 'Any' && tag !== expected[1])) {{
        throw new TypeError(loc + ': typed value requires ' + __contractName(expected));
      }}
      return;
    }}
"""
_TASK_NAME = f"""  if (kind === 'Task') {{
    if (member === '{dns_tasks.TASK_TAG}') return 'Task[Tuple[String]]';
    if (member === '{https_tasks.TASK_TAG}') return 'Task[Dict[String, Any]]';
  }}
"""


_SCALARS = {"Any", "Int", "Float", "Decimal", "Bool", "String", "Bytes", "Void"}
_CollectionContract = (
    tuple[str, "str | _CollectionContract"]
    | tuple[str, "str | _CollectionContract", "str | _CollectionContract"]
    | tuple[Literal["Callable", "TupleShape"], *tuple["str | _CollectionContract", ...]]
)


def collection_contract(
    annotation: str | None,
    *,
    leaves: dict[str, Type] | None = None,
    expanded_alias: Type | None = None,
    checked_type: Type | None = None,
    nominal_tags: dict[int, str] | None = None,
    field: bool = False,
) -> _CollectionContract | str | None:
    """Encode a writable type or a checked struct field for governed Node."""
    if annotation is None:
        return "Any" if field else None
    unsupported = f"Governed JS does not support annotation {annotation!r}"

    def require_known_leaf(name: str) -> Type | None:
        descriptor = (leaves or {}).get(name)
        if descriptor is not None:
            return descriptor
        canonical = name.capitalize()
        if name.islower() and canonical in _SCALARS:
            return type_from_name(canonical)
        return None

    def encode(descriptor: Type) -> _CollectionContract | str:
        if isinstance(descriptor, FunctionType):
            return cast(
                _CollectionContract,
                (
                    "Callable",
                    encode(descriptor.return_type),
                    *map(encode, descriptor.param_types),
                ),
            )
        if isinstance(descriptor, RangeType):
            return ("Nominal", RANGE_TAG)
        if isinstance(descriptor, TaskType):
            if isinstance(descriptor.type_args[0], AnyType):
                return ("Task", "Any")
            if dns_tasks.supports_task_type(descriptor):
                return ("Task", dns_tasks.TASK_TAG)
            if https_tasks.supports_task_type(descriptor):
                return ("Task", https_tasks.TASK_TAG)
            raise ValueError(unsupported)
        if isinstance(descriptor, UnfoldType):
            if not isinstance(descriptor.item_type, AnyType):
                return ("Unfold", encode(descriptor.item_type))
            return ("Nominal", UNFOLD_TAG)
        if isinstance(descriptor, (EnumType, StructType, InterfaceType, FountainType)):
            tag = (nominal_tags or {}).get(id(descriptor.declaration_id))
            if tag is None:
                raise ValueError(unsupported)
            return ("Nominal", tag)
        if isinstance(descriptor, PositionalTupleType):
            return cast(
                _CollectionContract, ("TupleShape", *map(encode, descriptor.type_args))
            )
        if isinstance(descriptor, SetType):
            if not is_portable_key_type(descriptor.item_type):
                raise ValueError(unsupported)
            return ("Set", encode(descriptor.item_type))
        if isinstance(descriptor, TupleType):
            return ("Tuple", encode(descriptor.item_type))
        if isinstance(descriptor, ReservoirType):
            return ("Reservoir", encode(descriptor.inner_type))
        if isinstance(descriptor, QuenchedType):
            return ("Quenched", encode(descriptor.inner_type))
        if isinstance(descriptor, ResultType):
            return ("Result", encode(descriptor.ok_type), encode(descriptor.err_type))
        if isinstance(descriptor, DictType):
            value = encode(descriptor.value_type)
            if isinstance(descriptor.key_type, StringType):
                return ("Dict", value)
            if not is_portable_key_type(descriptor.key_type):
                raise ValueError(unsupported)
            return ("Dict", value, encode(descriptor.key_type))
        name = str(descriptor)
        if name in _SCALARS:
            return name
        raise ValueError(unsupported)

    if annotation.count("[") > 64:
        raise ValueError("Governed JS collection annotation nesting limit exceeded")
    descriptor = checked_type if checked_type is not None else expanded_alias
    if descriptor is None:
        try:
            descriptor = type_from_name(
                annotation, require_known_leaf, require_known=True
            )
        except UnknownTypeName as exc:
            raise ValueError(unsupported) from exc
    contract = encode(descriptor)
    if (
        field
        or isinstance(descriptor, (InterfaceType, FountainType))
        or (isinstance(descriptor, EnumType) and descriptor.payloads)
        or contract
        in (
            "Bytes",
            "Decimal",
            ("Nominal", RANGE_TAG),
            ("Nominal", UNFOLD_TAG),
        )
    ):
        return contract
    # The reference runtime checks collection and Decimal bindings. Other
    # scalar field checks are performed at construction and mutation.
    return (
        contract if isinstance(contract, tuple) and contract[0] != "Nominal" else None
    )


def bind_expression(
    value: str, contract: _CollectionContract | str | None, span: tuple
) -> str:
    if contract is None:
        return value
    return f"__bindCollection({value}, {json.dumps(contract)}, '{span[0]}:{span[1]}')"


# Local module bindings have their own identity and never enter the ordinary Map
# mutation or collection-contract paths. Imported data values keep their identity.
_SOURCE_NAMESPACES = """\
const __sourceExports = new WeakMap();
function __sourceNamespace(entries) {
  const namespace = Object.freeze({
    __proto__: null,
    [Symbol.toPrimitive](hint) {
      if (hint !== 'string') throw new TypeError('Cannot coerce a source module');
      return '<module>';
    },
  });
  __sourceExports.set(namespace, new Map(entries));
  return namespace;
}
"""


_COLLECTION_FLOW_RUNTIME = """\
function __flood(target) {
  return Array.isArray(target) ? target : [target];
}
function __drip(target) {
  return Array.isArray(target) && target.length ? target.pop() : null;
}
function __evaporate(target, loc) {
  if (Array.isArray(target)) {
    target.length = 0;
  } else if (target instanceof Map) {
    if (__contracts.get(target)?.[0] === 'Quenched') {
      throw new TypeError(loc + ': cannot remove required Quenched fields');
    }
    target.clear();
  }
  return null;
}
"""


_COMBINE_RUNTIME = """\
function __combine(operator, left, right, loc) {
  if (typeof left === 'boolean' && typeof right === 'boolean') {
    return operator === '^' ? left && right : left || right;
  }
  if (left instanceof Map && right instanceof Map) {
    const merged = new __GuestDictionary();
    for (const operand of [left, right]) {
      for (const [key, value] of operand) {
        __step(loc);
        __checkDictionaryEntry(merged, key);
        merged.set(key, value);
      }
    }
    return merged;
  }
  if (Array.isArray(left) && Array.isArray(right)) {
    __checkSequenceConcatenation(left.length, right.length);
    const concatenated = [];
    for (const operand of [left, right]) {
      for (const value of operand) {
        __step(loc);
        concatenated.push(value);
      }
    }
    return concatenated;
  }
  throw new TypeError(loc + ": operator '" + operator + "' cannot combine operand types");
}
"""


_TYPE_TEST_RUNTIME = (
    """
const __typeTestNominals = new Set();
function __typeTest(value, expected, loc) {
  if (!Array.isArray(expected)) return __matches(value, expected);
  const tag = expected[1];
  if (tag !== """
    + json.dumps(RANGE_TAG)
    + """ && !__typeTestNominals.has(tag)) {
    throw new TypeError(loc + ': nominal type has not been initialized');
  }
  return __nominalValues.get(value)?.tag === tag;
}
"""
)


_FOUNTAIN_TYPE_TEST_RUNTIME = """
function __fountainTypeTest(value, expected, loc, readReadiness) {
  try {
    readReadiness();
  } catch (error) {
    if (!(error instanceof ReferenceError)) throw error;
    throw new TypeError(loc + ': nominal type has not been initialized');
  }
  return __typeTest(value, expected, loc);
}
"""


def host_prelude(
    policy: str,
    *,
    pure: bool = False,
    strict: bool = False,
    csv: bool = False,
    toml: bool = False,
    yaml: bool = False,
    logging: bool = False,
    testing: bool = False,
    crypto: bool = False,
    graphemes: bool = False,
    casing: bool = False,
    timezones: bool = False,
    urls: bool = False,
    dns: bool = False,
    async_dns: bool = False,
    async_https: bool = False,
    task_contracts: bool = False,
    task_operations: bool = False,
    https: bool = False,
    https_stream: bool = False,
    statistics: bool = False,
    callables: bool = False,
    interfaces: bool = False,
    bytes_contracts: bool = False,
    file_chunks: bool = False,
    file_lines: bool = False,
    set_contracts: bool = False,
    tuple_contracts: bool = False,
    positional_tuple_contracts: bool = False,
    sqlite_snapshot: bool = False,
    ranges: bool = False,
    reservoirs: bool = False,
    tscgb: bool = False,
    binary: bool = False,
    enum_matches: bool = False,
    type_tests: bool = False,
    fountain_type_tests: bool = False,
    payload_enums: bool = False,
    unfolds: bool = False,
    typed_unfolds: bool = False,
    stream_operators: bool = False,
    generators: bool = False,
    fountains: bool = False,
    fountain_iterables: bool = False,
    combines: bool = False,
    collection_flows: bool = False,
    local_sources: bool = False,
    governed_calls: frozenset[str] | None = None,
    context_schema: ContextSchema | None = None,
) -> str:
    from utf.thirsty_lang.js_fountains import (
        FOUNTAIN_DISPLAY,
        FOUNTAIN_EQUALITY,
        FOUNTAIN_ITERATION,
        FOUNTAIN_MEMBER,
        ITERABLE_FOUNTAIN_RUNTIME,
        fountain_runtime,
    )
    from utf.thirsty_lang.js_governed import governed_runtime
    from utf.thirsty_lang.js_policy import validate_js_policy

    validate_js_policy(
        policy, call_fields=governed_calls or frozenset(), context_schema=context_schema
    )
    host = (
        _NODE_HOST.replace(
            "/*__SOURCE_IMPORT_ARG__*/", "source_integrity, " if local_sources else ""
        )
        .replace(
            "/*__SOURCE_IMPORT_FIELD__*/", ", source_integrity" if local_sources else ""
        )
        .replace(
            "/*__CONTEXT_SCHEMA_REQUEST__*/",
            (
                "  request.context_schema = __contextSchema;\n"
                if context_schema is not None
                else ""
            ),
        )
        .replace(
            "/*__TYPE_TEST_RUNTIME__*/",
            (_TYPE_TEST_RUNTIME if type_tests or fountain_type_tests else "")
            + (_FOUNTAIN_TYPE_TEST_RUNTIME if fountain_type_tests else ""),
        )
        .replace(
            "/*__LOG_INITIAL__*/",
            ("fields.log === undefined && " if logging else "")
            + ("fields.report === undefined && " if testing else ""),
        )
        .replace("/*__YAML_REPLY__*/", js_yaml.REPLY_OPS if yaml else "")
        .replace("/*__YAML_TYPES__*/", js_yaml.REPLY_TYPES if yaml else "")
        .replace("/*__TOML_DISPLAY__*/", js_toml.DISPLAY if toml else "")
        .replace("/*__TOML_NESTED__*/", js_toml.NESTED if toml else "")
        .replace("/*__TOML_EQUALITY__*/", js_toml.EQUALITY if toml else "")
        .replace("/*__TOML_REPLY__*/", js_toml.REPLY_OPS if toml else "")
        .replace("/*__TOML_TYPES__*/", js_toml.REPLY_TYPES if toml else "")
        .replace("/*__FOUNTAIN_DISPLAY__*/", FOUNTAIN_DISPLAY if fountains else "")
        .replace("/*__FOUNTAIN_EQUALITY__*/", FOUNTAIN_EQUALITY if fountains else "")
        .replace(
            "/*__FOUNTAIN_ITERATION__*/",
            FOUNTAIN_ITERATION if fountain_iterables else "",
        )
        .replace(
            "/*__CHUNK_REPLY__*/", "op === 'read-file-chunk' || " if file_chunks else ""
        )
        .replace(
            "/*__CHUNK_HEX__*/", " || op === 'read-file-chunk'" if file_chunks else ""
        )
        .replace(
            "/*__LINE_REPLY__*/",
            "op === 'read-file-line-chunk' || op === 'check-file-lines' || " if file_lines else "",
        )
        .replace("/*__LINE_HEX__*/", " || op === 'read-file-line-chunk'" if file_lines else "")
        .replace("/*__LINE_CHECK__*/", " || op === 'check-file-lines'" if file_lines else "")
        .replace("/*__GRAPHEME_REPLY__*/", REPLY_OPS if graphemes else "")
        .replace("/*__GRAPHEME_TYPES__*/", REPLY_TYPES if graphemes else "")
        .replace("/*__CASING_REPLY__*/", js_casing.REPLY_OPS if casing else "")
        .replace("/*__CASING_TYPES__*/", js_casing.REPLY_TYPES if casing else "")
        .replace("/*__TIMEZONE_REPLY__*/", js_timezone.REPLY_OPS if timezones else "")
        .replace("/*__TIMEZONE_TYPES__*/", js_timezone.REPLY_TYPES if timezones else "")
        .replace("/*__URL_REPLY__*/", js_url.REPLY_OPS if urls else "")
        .replace("/*__URL_TYPES__*/", js_url.REPLY_TYPES if urls else "")
        .replace("/*__DNS_REPLY__*/", js_dns.REPLY_OPS if dns else "")
        .replace("/*__DNS_TYPES__*/", js_dns.REPLY_TYPES if dns else "")
        .replace("/*__ASYNC_DNS_REPLY__*/", js_async_dns.REPLY_OPS if async_dns else "")
        .replace("/*__ASYNC_DNS_TYPES__*/", js_async_dns.REPLY_TYPES if async_dns else "")
        .replace("/*__ASYNC_HTTPS_REPLY__*/", js_async_https.REPLY_OPS if async_https else "")
        .replace("/*__ASYNC_HTTPS_TYPES__*/", js_async_https.REPLY_TYPES if async_https else "")
        .replace(
            "/*__TASK_DISPLAY__*/",
            f"  if (nominal.tag === '{dns_tasks.TASK_TAG}' || nominal.tag === '{https_tasks.TASK_TAG}') return 'Task()';\n"
            if async_dns or async_https else "",
        )
        .replace("/*__TASK_CONTRACT__*/", _TASK_CONTRACT if task_contracts else "")
        .replace("/*__TASK_NAME__*/", _TASK_NAME if task_contracts else "")
        .replace("/*__TASK_READY_REPLY__*/", js_tasks.REPLY_OPS if task_operations else "")
        .replace("/*__TASK_READY_TYPES__*/", js_tasks.REPLY_TYPES if task_operations else "")
        .replace("/*__HTTPS_REPLY__*/", js_https.REPLY_OPS if https else "")
        .replace("/*__HTTPS_TYPES__*/", js_https.REPLY_TYPES if https else "")
        .replace("/*__HTTPS_STREAM_REPLY__*/", js_https_stream.REPLY_OPS if https_stream else "")
        .replace("/*__HTTPS_STREAM_TYPES__*/", js_https_stream.REPLY_TYPES if https_stream else "")
        .replace(
            "/*__CSV_REPLY__*/",
            "op === 'csv-parse' || op === 'csv-stringify' || " if csv else "",
        )
        .replace(
            "/*__CSV_PARSE_REPLY__*/",
            (
                "      if (op === 'csv-parse') return __csvRows(value, false);\n"
                "      if (op === 'csv-stringify') __csvTextBytes(value, false);\n"
                if csv
                else ""
            ),
        )
        .replace(
            "/*__BYTES_CONTRACT__*/",
            (
                "    case 'Bytes': return __immutableSequences.get(value)?.kind === 'bytes';\n"
                if bytes_contracts
                else ""
            ),
        )
        .replace(
            "/*__CRYPTO_REPLY__*/",
            (
                "".join(
                    f"op === {json.dumps(op)} || " for op in (COMPUTE, *ENTROPY_OPS)
                )
                if crypto
                else ""
            ),
        )
        .replace(
            "/*__CRYPTO_COMPUTE_REPLY__*/",
            (
                f"      if (op === {json.dumps(COMPUTE)} && typeof value === 'boolean') return value;\n"
                if crypto
                else ""
            ),
        )
        .replace(
            "/*__SQLITE_REPLY__*/",
            "op === 'sqlite-query-snapshot' || " if sqlite_snapshot else "",
        )
        .replace(
            "/*__SQLITE_ROWS_REPLY__*/",
            (
                "      if (op === 'sqlite-query-snapshot') return __sqlDecodeRows(value);\n"
                if sqlite_snapshot
                else ""
            ),
        )
    )
    for marker, hook in GENERATOR_TERMINAL_HOOKS.items():
        host = host.replace(marker, hook if generators else "")
    for marker, hook in _CALLABLE_HOOKS.items():
        host = host.replace(marker, hook if callables else "")
    host = host.replace("/*__TASK_JOIN_ASSIGN__*/", js_tasks.JOIN_ASSIGN if task_operations else "")
    for marker, hook in _POSITIONAL_TUPLE_HOOKS.items():
        host = host.replace(marker, hook if positional_tuple_contracts else "")
    for marker, hook in _INTERFACE_HOOKS.items():
        host = host.replace(marker, hook if interfaces else "")
    host = host.replace(
        "/*__PAYLOAD_ENUM_EQUALITY__*/", _PAYLOAD_ENUM_EQUALITY if payload_enums else ""
    )
    return (
        f"const __policy = {json.dumps(policy)};\n"
        + (
            f"const __contextSchema = {json.dumps(context_schema.to_dict(), sort_keys=True)};\n"
            if context_schema is not None
            else ""
        )
        + f"const __inputLimit = {INPUT_LIMIT};\n"
        f"const __directoryEntryLimit = {DIRECTORY_ENTRY_LIMIT};\n"
        f"const __jsonTextLimit = {JSON_TEXT_LIMIT}, __jsonWireLimit = {JSON_WIRE_LIMIT};\n"
        f"const __jsonIntegerDigits = {JSON_INTEGER_DIGITS};\n"
        f"const __jsonIntegerLimit = 10n ** {JSON_INTEGER_DIGITS}n;\n"
        + (_SOURCE_NAMESPACES if local_sources else "")
        + (_COMBINE_RUNTIME if combines else "")
        + (_COLLECTION_FLOW_RUNTIME if collection_flows else "")
        + host.replace(
            "/*__SOURCE_GET__*/",
            (
                "  sequence = __sourceExports.get(sequence) ?? sequence;\n"
                if local_sources
                else ""
            ),
        )
        .replace(
            "/*__SOURCE_WRITE__*/",
            (
                "  if (__sourceExports.has(target)) throw new TypeError(loc + ': Module exports are read-only');\n"
                if local_sources
                else ""
            ),
        )
        .replace("/*__RANGE_ITERATION__*/", RANGE_ITERATION if ranges else "")
        .replace("/*__UNFOLD_ITERATION__*/", UNFOLD_ITERATION if unfolds else "")
        .replace("/*__UNFOLD_DISPLAY__*/", UNFOLD_DISPLAY if unfolds else "")
        .replace(
            "/*__GENERATOR_ITERATION__*/", GENERATOR_ITERATION if generators else ""
        )
        .replace(
            "/*__GENERATOR_ITEM_CHECK__*/",
            GENERATOR_ITEM_CHECK if typed_unfolds else "",
        )
        .replace("/*__SET_CONTRACT__*/", _SET_CONTRACT if set_contracts else "")
        .replace("/*__TUPLE_CONTRACT__*/", _TUPLE_CONTRACT if tuple_contracts else "")
        .replace("/*__UNFOLD_CONTRACT__*/", UNFOLD_CONTRACT if typed_unfolds else "")
        .replace(
            "/*__UNFOLD_ITEM_CHECK__*/", UNFOLD_ITEM_CHECK if typed_unfolds else ""
        )
        .replace(
            "/*__UNFOLD_REFINEMENT__*/", UNFOLD_REFINEMENT if typed_unfolds else ""
        )
        + f"\n__pure = {json.dumps(pure)}; __strict = {json.dumps(strict)};\n"
        + NODE_STDLIB.replace("/*__YAML_ARG__*/", ", yaml = false" if yaml else "")
        .replace("/*__YAML_TUPLE__*/", js_yaml.TUPLE_CHECK if yaml else "")
        .replace("/*__FOUNTAIN_MEMBER__*/", FOUNTAIN_MEMBER if fountains else "")
        .replace(
            "/*__SOURCE_MEMBER_READ__*/",
            (
                "  const exports = __sourceExports.get(value);\n"
                "  if (exports) return exports.get(name) ?? null;\n"
                if local_sources
                else ""
            ),
        )
        + (FILE_CHUNK_RUNTIME if file_chunks else "")
        + (FILE_LINES_RUNTIME if file_lines else "")
        + (CSV_RUNTIME if csv else "")
        + (js_toml.RUNTIME if toml else "")
        + (js_log.RUNTIME if logging else "")
        + (js_log.TEST_RUNTIME if testing else "")
        + (js_yaml.RUNTIME if yaml else "")
        + (GRAPHEME_RUNTIME if graphemes else "")
        + (js_casing.RUNTIME if casing else "")
        + (js_timezone.RUNTIME if timezones else "")
        + (js_url.RUNTIME if urls else "")
        + (js_dns.RUNTIME if dns else "")
        + (
            js_tasks.task_runtime(task_operations)
            if async_dns or async_https or task_operations
            else ""
        )
        + (js_tasks.operations_runtime(callables) if task_operations else "")
        + (js_async_dns.RUNTIME if async_dns else "")
        + (js_async_https.RUNTIME if async_https else "")
        + (js_https.RUNTIME if https else "")
        + (js_https_stream.RUNTIME if https_stream else "")
        + (STATISTICS_RUNTIME if statistics else "")
        + (CRYPTO_RUNTIME if crypto else "")
        + (SQLITE_SNAPSHOT_RUNTIME if sqlite_snapshot else "")
        + (RANGE_RUNTIME if ranges else "")
        + (RESERVOIR_RUNTIME if reservoirs else "")
        + (TSCGB_RUNTIME if tscgb else "")
        + (BINARY_RUNTIME if binary else "")
        + (_ENUM_MATCH_RUNTIME if enum_matches else "")
        + (_PAYLOAD_ENUM_RUNTIME if payload_enums else "")
        + (_INTERFACE_RUNTIME if interfaces else "")
        + (
            UNFOLD_RUNTIME.replace(
                "/*__STREAM_OPERATORS__*/",
                STREAM_OPERATOR_EXPORTS if stream_operators else "",
            )
            if unfolds
            else ""
        )
        + (STREAM_OPERATOR_RUNTIME if stream_operators else "")
        + (GENERATOR_RUNTIME if generators else "")
        + (fountain_runtime(callables=callables) if fountains else "")
        + (ITERABLE_FOUNTAIN_RUNTIME if fountain_iterables else "")
        + (
            governed_runtime(
                governed_calls, payload_enums=payload_enums, fountains=fountains
            )
            if governed_calls is not None
            else ""
        )
    )


def launch_verified(
    artifact: Path,
    expected: str,
    authority: str,
    *,
    limits: ExecutionLimits | None = None,
    source_root: Path | None = None,
    audit_db: Path | None = None,
    require_audit: bool = False,
    entry_source: str | None = None,
    lock_integrity: str | None = None,
    context_schema: ContextSchema | None = None,
    artifact_key_file: Path | None = None,
    release: "ReleaseChannel | None" = None,
    debug_sites: list[DebugSite] | None = None,
    debug_commands: Path | None = None,
) -> int:
    """Execute the compared bytes. Node never reopens a replaceable script path."""
    if not authority.strip():
        raise ValueError("Governance denied: a nonempty host authority is required")
    if require_audit and audit_db is None:
        raise ValueError("--require-audit requires --audit-db")
    node, code, env = _verified_node(
        artifact,
        expected,
        previous_projection=debug_sites is None,
        artifact_key_file=artifact_key_file,
        release=release,
    )
    if audit_db is not None:
        # The guest filesystem adapters can access names under the launch directory.
        path = audit_db.resolve()
        if path.is_relative_to(Path.cwd().resolve()):
            raise ValueError(
                "The Node audit archive must be outside the launch directory"
            )
        try:
            TarlAuditArchive(str(path)).close()
        except (OSError, sqlite3.Error) as exc:
            raise ValueError("Node audit archive unavailable") from exc
        launch_binding = LaunchBinding.new(
            "node",
            runtime_integrity(),
            entry=(
                content_integrity(entry_source.encode("utf-8"))
                if entry_source is not None
                else None
            ),
            artifact=content_integrity(code),
            lock=lock_integrity,
        )
        env["THIRSTY_JS_LAUNCH_BINDING"] = json.dumps(launch_binding.to_dict())
        env["THIRSTY_JS_AUDIT_DB"] = str(path)
        if require_audit:
            env["THIRSTY_JS_REQUIRE_AUDIT"] = "1"
    limits = limits if limits is not None else ExecutionLimits()
    env.update(
        THIRSTY_JS_PYTHON=sys.executable,
        THIRSTY_JS_AUTHORITY=authority,
        THIRSTY_JS_ENTRY_NAME=json.dumps(artifact.with_suffix(".thirsty").name),
        THIRSTY_JS_MAX_STEPS=str(limits.max_steps),
        THIRSTY_JS_MAX_CALL_DEPTH=str(limits.max_call_depth),
        THIRSTY_JS_MAX_STDOUT_BYTES=str(limits.max_stdout_bytes),
        THIRSTY_JS_MAX_COMPREHENSION_ENTRIES=str(limits.max_comprehension_entries),
    )
    env["THIRSTY_JS_MAX_TOTAL_COMPREHENSION_ENTRIES"] = str(
        limits.max_total_comprehension_entries
    )
    env["THIRSTY_JS_MAX_TOTAL_SEQUENCE_UNITS"] = str(limits.max_total_sequence_units)
    env[NETWORK_OPERATIONS_ENV] = str(limits.max_network_operations)
    env[NETWORK_INPUT_ENV] = str(limits.max_network_input_bytes)
    env[INTEGER_BITS_ENV] = str(limits.max_integer_bits)
    if source_root is not None:
        env["THIRSTY_JS_SOURCE_ROOT"] = str(source_root)
    if context_schema is not None:
        env["THIRSTY_JS_CONTEXT_SCHEMA_HASH"] = context_schema.fingerprint()
    try:
        with file_output_budget(
            limits.max_file_output_bytes, input_limit=limits.max_file_input_bytes
        ) as budget:
            env[BUDGET_ENV] = str(budget)
            if debug_sites is not None:
                from utf.thirsty_lang.node_debugger import launch_debugged_node

                return launch_debugged_node(
                    node,
                    code,
                    env,
                    limits.timeout_seconds,
                    max_stdin_bytes=limits.max_stdin_bytes,
                    sites=debug_sites,
                    commands=debug_commands,
                )
            return launch_with_stdin(
                node,
                code,
                env,
                limits.timeout_seconds,
                max_stdin_bytes=limits.max_stdin_bytes,
            )
    except sqlite3.Error as error:
        raise ValueError("Node file output budget unavailable") from error


def _verified_node(
    artifact: Path,
    expected: str,
    *,
    previous_projection: bool = False,
    artifact_key_file: Path | None = None,
    release: "ReleaseChannel | None" = None,
) -> tuple[str, bytes, dict[str, str]]:
    if release is not None:
        if artifact_key_file is not None:
            raise ValueError("Select the release channel or a standalone artifact key")
        if release.path.resolve().is_relative_to(Path.cwd().resolve()):
            raise ValueError(
                "The Node release store must be outside the launch directory"
            )
    code = expected.encode("utf-8")
    if artifact_key_file is None and release is None:
        with artifact.open("rb") as stream:
            actual = stream.read(len(code) + 1)
    else:
        from utf.thirsty_lang.artifact_signature import read_signed_artifact

        actual = read_signed_artifact(artifact)
    if actual != code:
        from utf.thirsty_lang.js_governed import previous_governed_projections
        from utf.thirsty_lang.source_diagnostics import previous_location_projection

        before_input_budget = expected.replace(_FILE_INPUT_STOP_BRANCH, "", 1)
        before_both_budgets = before_input_budget.replace(_FILE_OUTPUT_STOP_BRANCH, "", 1)
        projections: list[str] = []
        for rendered in (expected, before_input_budget, before_both_budgets):
            untraced = previous_location_projection(rendered)
            projections.extend(
                (rendered, untraced, *previous_governed_projections(untraced))
            )
        if not previous_projection or not any(
            actual == previous.encode("utf-8") for previous in projections
        ):
            raise ValueError(
                "JS artifact does not match its source, host-selected policy, context schema, or lock selection"
            )
    if release is not None:
        release.verify(artifact, captured_code=actual)
    elif artifact_key_file is not None:
        from utf.thirsty_lang.artifact_signature import verify_signature

        verify_signature(artifact, artifact_key_file, captured_code=actual)
    # Resolve the host tool only in absolute PATH entries, excluding the guest directory.
    executable = "node.exe" if os.name == "nt" else "node"
    node = None
    guest_directories = {Path.cwd(), artifact.resolve().parent}
    for entry in os.get_exec_path():
        directory = Path(entry)
        if directory.is_absolute() and directory.resolve() not in guest_directories:
            node = shutil.which(str(directory / executable))
            if node is not None:
                break
    if node is None:
        raise ValueError("Node.js is required to execute a governed JavaScript build")
    # A project-local JS preload must not run ahead of the verified program.
    selected = {
        "NODE_OPTIONS",
        "THIRSTY_JS_SOURCE_ROOT",
        "THIRSTY_JS_CONTEXT_SCHEMA_HASH",
        "THIRSTY_JS_AUDIT_DB",
        "THIRSTY_JS_REQUIRE_AUDIT",
        "THIRSTY_JS_MAX_STDOUT_BYTES",
        "THIRSTY_JS_MAX_COMPREHENSION_ENTRIES",
        INTEGER_BITS_ENV,
        "THIRSTY_JS_LAUNCH_BINDING",
        BUDGET_ENV,
        NETWORK_INPUT_ENV,
        NETWORK_OPERATIONS_ENV,
    }
    env = {
        key: value for key, value in os.environ.items() if key.upper() not in selected
    }
    return node, actual, env


def run_shield(
    artifact: Path,
    policy_text: str,
    run,
    *,
    locked: bool = False,
    context_schema: ContextSchema | None = None,
    artifact_key_file: Path | None = None,
    release: "ReleaseChannel | None" = None,
) -> int:
    """Verify an installed Node artifact and use the embedding host's live grant."""
    from utf.thirsty_lang.cli import (
        _check_source,
        _compile_governed_js,
        _lex_parse_check,
        _node_project_lock,
    )
    from utf.thirsty_lang.js_modules import read_locked_source
    from utf.thirsty_lang.shield_node import ShieldTransportError
    from utf.thirsty_lang.shield_profile import module_shield

    if artifact.suffix != ".js":
        raise ValueError("expected a compiled .js artifact")
    entry = artifact.with_suffix(".thirsty")
    lock = _node_project_lock(locked)
    if lock is None:
        ast, errors, source = _lex_parse_check(str(entry))
    else:
        entry = (lock.root / entry).resolve()
        ast, errors, source = _check_source(read_locked_source(entry, lock))
    block = module_shield(ast)
    if errors or block is None:
        raise ValueError("expected a checked governed shield module")
    if context_schema is not None:
        context_schema = ContextSchema.from_dict(context_schema.to_dict())
    expected = _compile_governed_js(
        ast,
        source,
        policy_text,
        lock_identity=lock.fingerprint if lock is not None else None,
        context_schema=context_schema,
    )
    try:
        return _launch_shield(
            artifact,
            expected,
            source,
            block.span[:2],
            policy_text,
            run,
            context_schema=context_schema,
            artifact_key_file=artifact_key_file,
            release=release,
        )
    except ShieldTransportError:
        return 1


def _launch_shield(
    artifact: Path,
    expected: str,
    source: str,
    site: tuple[int, int],
    policy: str,
    run,
    *,
    context_schema: ContextSchema | None = None,
    artifact_key_file: Path | None = None,
    release: "ReleaseChannel | None" = None,
) -> int:
    from utf.tarl.broker import CapabilityBroker, CapabilityDenied
    from utf.tarl.runtime import TarlRuntime
    from utf.thirsty_lang.js_policy import parse_js_policy
    from utf.thirsty_lang.shield import ShieldDenied
    from utf.thirsty_lang.shield_node import invoke_node

    if not run.matches(source, site):
        raise ShieldDenied("shield source or site does not match the run")
    node, code, env = _verified_node(
        artifact, expected, artifact_key_file=artifact_key_file, release=release
    )
    runtime = TarlRuntime(parse_js_policy(policy, context_schema=context_schema))
    try:
        if context_schema is not None:
            runtime.set_context_schema(context_schema)
        if not runtime.ensure_context_schema():
            raise ValueError("invalid shield policy schema")
        broker = CapabilityBroker(
            runtime, authority=run.authority, require_authenticated=True
        )

        def authorize(action="write", target="stdout"):
            try:
                broker.require(action, target)
            except CapabilityDenied as denial:
                raise ShieldDenied(
                    f"{action} {target} ({denial.decision.verdict.value})"
                ) from denial

        return invoke_node(
            node,
            code,
            run,
            authorize,
            env,
            authorize_release=lambda target: authorize("release", target),
            authorize_report=lambda target: authorize("report", target),
            authorize_file=lambda target, path: authorize("read", target),
        )
    finally:
        runtime.shutdown()


# Share an existing generated line so preceding source-location maps still match.
_FILE_OUTPUT_STOP_BRANCH = (
    f" if (result.status === {FILE_OUTPUT_STOP_STATUS}) "
    f"__stop({json.dumps(FILE_OUTPUT_LIMIT_ERROR)});"
)
_FILE_INPUT_STOP_BRANCH = (
    f" if (result.status === {FILE_INPUT_STOP_STATUS}) "
    f"__stop({json.dumps(FILE_INPUT_LIMIT_ERROR)});"
)


_NODE_HOST = r"""
const {spawnSync: __invoke} = require('node:child_process');
const __python = process.env.THIRSTY_JS_PYTHON;
const __authority = process.env.THIRSTY_JS_AUTHORITY;
const __terminalErrors = new WeakSet();
const __thrownValues = new WeakMap();
function __failTerminal(message, status = 1, executionStop = false) {
  const error = Object.assign(new Error(message), {status, executionStop});
  __terminalErrors.add(error);
/*__GENERATOR_RECORD_TERMINAL__*/  throw error;
}
function __isTerminal(error) {
/*__GENERATOR_IS_TERMINAL__*/  return __terminalErrors.has(error);
}
function __raiseGuest(value) {
  const error = new Error(__display(value));
  __thrownValues.set(error, value);
  throw error;
}
function __caughtValue(error) {
  return __thrownValues.has(error) ? __thrownValues.get(error) : error;
}
let __pure = false, __strict = false, __effectBound = null;
const __moduleModes = new WeakMap();
function __intersectEffects(first, second) {
  if (first === null) return second;
  if (second === null || first === second) return first;
  return new Set(Array.from(first).filter(effect => second.has(effect)));
}
function __captureMode(fn, declared = null) {
  const explicit = declared === null ? null : new Set(declared.map(effect => JSON.stringify(effect)));
  const bound = __intersectEffects(__effectBound, explicit);
  if (__pure || __strict || bound !== null) __moduleModes.set(fn, [__pure, __strict, bound]);
  return fn;
}
function __inMode(pure, strict, evaluate, bound = null) {
  const previousPure = __pure, previousStrict = __strict, previousBound = __effectBound;
  __pure ||= pure;
  __strict ||= strict;
  __effectBound = __intersectEffects(__effectBound, bound);
  try {
    return evaluate();
  } finally {
    __pure = previousPure;
    __strict = previousStrict;
    __effectBound = previousBound;
  }
}
function __importSource(module, /*__SOURCE_IMPORT_ARG__*/evaluate) {
  __broker('source-import', {module/*__SOURCE_IMPORT_FIELD__*/});
  return evaluate();
}
function __broker(op, fields = {}) {
/*__GENERATOR_REQUIRE_LIVE__*/  if (!__python || !__authority || !__authority.trim()) {
    __failTerminal('Governance denied: launch with thirsty run-js and a host authority', 2);
  }
  if (op === 'check-write' && /*__LOG_INITIAL__*/__stdoutBytesLeft === 0n) __stop('stdout byte limit exceeded');
  if (op === 'write') {
    const size = BigInt(Buffer.byteLength(fields.text, 'utf8')) + 1n;
    if (size > __stdoutBytesLeft) __stop('stdout byte limit exceeded');
    __stdoutBytesLeft -= size;
  }
  const request = {op, authority: __authority, policy: __policy, ...fields};
  if (typeof __callPolicyFields !== 'undefined') request.call_fields = __callPolicyFields;
/*__CONTEXT_SCHEMA_REQUEST__*/  if (__effectBound !== null) {
    request.effects = Array.from(__effectBound, effect => JSON.parse(effect));
  }
  const input = Buffer.from(JSON.stringify(request), 'utf8');
  const reply = /*__YAML_REPLY__*//*__TOML_REPLY__*//*__CSV_REPLY__*//*__CRYPTO_REPLY__*//*__SQLITE_REPLY__*//*__GRAPHEME_REPLY__*//*__CASING_REPLY__*//*__TIMEZONE_REPLY__*//*__URL_REPLY__*//*__DNS_REPLY__*//*__ASYNC_DNS_REPLY__*//*__ASYNC_HTTPS_REPLY__*//*__TASK_READY_REPLY__*//*__HTTPS_REPLY__*//*__HTTPS_STREAM_REPLY__*/op === 'json-parse' || op === 'json-parse-checked' ||
    op === 'json-stringify' || op === 'read-file' || op === 'read-bytes' ||
    /*__CHUNK_REPLY__*//*__LINE_REPLY__*/op === 'read-env' || op === 'file-exists' || op === 'list-directory' ||
    op === 'write-file' || op === 'write-bytes' || op === 'make-directory' ||
    op === 'remove-entry' || op === 'governed-call' || op === 'validate-governed-context' ||
    op === 'clock-now' || op === 'clock-epoch-ms' ||
    op === 'normalize-text' || op.startsWith('path-');
  if (reply && input.length > __jsonWireLimit) throw new RangeError('Input exceeds the private transport limit');
  const args = ['-I', '-B', '-m', 'utf.thirsty_lang.js_policy'];
  if (reply) args.push('--private-json');
  let result;
  try {
    result = __invoke(__python, args, {
      input,
      stdio: ['pipe', op === 'write' ? 'inherit' : 'pipe', 'pipe'],
      maxBuffer: __jsonWireLimit,
      windowsHide: true,
    });
  } catch {
    __failTerminal('Governance broker unavailable');
  }
  return __brokerResult(op, reply, result);
}
function __brokerResult(op, reply, result) {
  if (result.error) __failTerminal('Governance broker unavailable');
  if (result.status === __sequenceStopStatus) __stop(__sequenceStopReason);
  if (result.status === 124) __stop('Node deadline exceeded');/*__FILE_OUTPUT_STOP__*/
  const message = result.stderr?.toString('utf8').trim();
  if (result.status === 2) __failTerminal(message || 'Governance denied', 2);
  if (result.status === __guestOperationFailed && reply && result.stdout?.length === 0) {
    throw new Error(message || 'Data operation failed');
  }
  if (result.status !== 0) __failTerminal(message || 'Governance broker unavailable');
  if (reply) {
    try {
      // The private broker always serializes ASCII JSON with escaped text.
      if (!Buffer.isBuffer(result.stdout) || result.stdout.some(byte => byte > 127)) {
        throw new Error('Invalid JSON transport');
      }
      const value = JSON.parse(result.stdout.toString('ascii'));
      if (op === 'governed-call' || op === 'validate-governed-context') {
        if (value !== true) throw new Error('Invalid governed call reply');
        return value;
      }
/*__YAML_TYPES__*//*__TOML_TYPES__*//*__CSV_PARSE_REPLY__*//*__CRYPTO_COMPUTE_REPLY__*//*__SQLITE_ROWS_REPLY__*//*__GRAPHEME_TYPES__*//*__CASING_TYPES__*//*__TIMEZONE_TYPES__*//*__URL_TYPES__*//*__DNS_TYPES__*//*__ASYNC_DNS_TYPES__*//*__ASYNC_HTTPS_TYPES__*//*__TASK_READY_TYPES__*//*__HTTPS_TYPES__*//*__HTTPS_STREAM_TYPES__*/      if (op === 'json-parse' || op === 'json-parse-checked') return __decodeJson(value);
      if (op === 'file-exists' || op === 'make-directory' || op === 'remove-entry'/*__LINE_CHECK__*/) {
        if (typeof value !== 'boolean') throw new Error('Expected a boolean reply');
        return value;
      }
      if (op === 'list-directory') {
        if (!Array.isArray(value) || value.length > __directoryEntryLimit) {
          throw new Error('Invalid directory listing reply');
        }
        let bytes = 0;
        for (const name of value) {
          if (typeof name !== 'string') throw new Error('Expected a directory name');
          bytes += Buffer.byteLength(name, 'utf8');
          if (bytes > __inputLimit) throw new Error('Directory reply exceeds the byte limit');
        }
        return value;
      }
      if (op === 'read-bytes'/*__CHUNK_HEX__*//*__LINE_HEX__*/) {
        if (typeof value !== 'string' || value.length % 2 !== 0 ||
            value.length > 2 * __inputLimit || /[^0-9a-f]/.test(value)) {
          throw new Error('Invalid binary file reply');
        }
        return value;
      }
      if (op === 'write-file' || op === 'write-bytes') {
        if (!Number.isInteger(value) || value < 0 || value > __inputLimit) {
          throw new Error('Invalid file output count');
        }
        return BigInt(value);
      }
      if (typeof value !== 'string') throw new Error('Expected a text reply');
      if (op === 'clock-epoch-ms') {
        if (!/^-?(?:0|[1-9][0-9]{0,18})$/.test(value) || value.trim() !== value) {
          throw new Error('Invalid epoch milliseconds reply');
        }
        return BigInt(value);
      }
      return value;
    } catch {
      __failTerminal('Invalid private broker response');
    }
  }
  if (op !== 'write' && result.stdout?.length !== 0) {
    __failTerminal('Unexpected private broker response');
  }
}

const __contracts = new WeakMap();
function __makeResult(ok, payload) {
  const value = Object.freeze(Object.create(null));
  __resultValues.set(value, {ok, payload});
  return value;
}
function __matches(value, type) {
  switch (type) {
    case 'Any': return true;
    case 'Int': return typeof value === 'bigint';
    case 'Float': return typeof value === 'number' || typeof value === 'bigint';
    case 'Decimal': return __decimalValues.has(value);
    case 'String': return typeof value === 'string';
/*__BYTES_CONTRACT__*/    case 'Bool': return typeof value === 'boolean';
    case 'Void': return value === null;
    default: throw new TypeError('Unknown collection contract');
  }
}
/*__TYPE_TEST_RUNTIME__*//*__CALLABLE_RUNTIME__*/function __contractName(contract) {
  if (!Array.isArray(contract)) return contract;
  const [kind, member] = contract;
/*__CALLABLE_NAME__*//*__POSITIONAL_TUPLE_NAME__*//*__TASK_NAME__*/  if (kind === 'Nominal') return member.split('@', 1)[0];
  if (kind === 'Result') return 'Result[' + __contractName(member) + ', ' + __contractName(contract[2]) + ']';
  const prefix = kind === 'Dict' ? 'Dict[' + __contractName(contract[2] ?? 'String') + ', ' : kind + '[';
  return prefix + __contractName(member) + ']';
}
function __refine(previous, required, loc) {
  if (previous === 'Any') return required;
  if (required === 'Any' || previous === required) return previous;
/*__UNFOLD_REFINEMENT__*//*__CALLABLE_REFINEMENT__*//*__POSITIONAL_TUPLE_REFINE__*/  if (Array.isArray(previous) && Array.isArray(required) && previous[0] === required[0]) {
    const member = __refine(previous[1], required[1], loc);
    if (previous[0] === 'Dict') {
      const key = __refine(previous[2] ?? 'String', required[2] ?? 'String', loc);
      if (member === previous[1] && key === (previous[2] ?? 'String')) return previous;
      return key === 'String' ? ['Dict', member] : ['Dict', member, key];
    }
    if (previous[0] === 'Result') {
      const error = __refine(previous[2], required[2], loc);
      return member === previous[1] && error === previous[2] ? previous : ['Result', member, error];
    }
    return member === previous[1] ? previous : [previous[0], member];
  }
  throw new TypeError(loc + ': incompatible writable contracts ' + __contractName(previous) + ' and ' + __contractName(required));
}
function __bindValues(bindings, loc, mutate) {
  const pending = new Map();
  let visits = 0;
  function visit(value, expected, depth) {
    if (++visits > 100000 || depth > 64) throw new RangeError(loc + ': mutable contract validation limit exceeded');
    if (!Array.isArray(expected)) {
      if (!__matches(value, expected)) throw new TypeError(loc + ': typed value requires ' + expected);
      return;
    }
    if (expected[0] === 'Nominal') {
      if (__nominalValues.get(value)?.tag !== expected[1]) {
        throw new TypeError(loc + ': typed value requires ' + __contractName(expected));
      }
      return;
    }
    if (expected[0] === 'Result') {
      const result = __resultValues.get(value);
      if (!result) throw new TypeError(loc + ': typed value requires ' + __contractName(expected));
      visit(result.payload, expected[result.ok ? 1 : 2], depth + 1);
      return;
    }
/*__SET_CONTRACT__*//*__TUPLE_CONTRACT__*//*__POSITIONAL_TUPLE_BIND__*//*__UNFOLD_CONTRACT__*//*__CALLABLE_BIND__*//*__TASK_CONTRACT__*/    const list = expected[0] === 'Reservoir';
    if (list ? !Array.isArray(value) : !(value instanceof Map)) {
      throw new TypeError(loc + ': typed value requires ' + __contractName(expected));
    }
    if ((list ? value.length : value.size) >= 100000) {
      throw new RangeError(loc + ': mutable contract validation limit exceeded');
    }
    const staged = pending.get(value);
    const previous = staged || __contracts.get(value);
    if (previous) expected = __refine(previous, expected, loc);
    if (staged === expected) return;
    pending.set(value, expected);
    if (expected[0] === 'Quenched') {
      if (value.size !== 2 || typeof value.get('type') !== 'string' || !value.has('value')) {
        throw new TypeError(loc + ': typed value requires ' + __contractName(expected) + ' with type and value fields');
      }
      const payload = value.get('value');
      if (payload !== null) visit(payload, expected[1], depth + 1);
    } else if (expected[0] === 'Dict') {
      for (const [key, member] of value) {
        visit(key, expected[2] ?? 'String', depth + 1);
        visit(member, expected[1], depth + 1);
      }
    } else if (expected[1] !== 'Any') {
      for (const member of value.values()) visit(member, expected[1], depth + 1);
    }
  }
  for (const [value, expected] of bindings) visit(value, expected, 0);
  if (mutate) mutate();
  for (const [value, expected] of pending) __contracts.set(value, expected);
}
function __bindCollection(value, contract, loc) {
  __bindValues([[value, contract]], loc);
  return value;
}
const __enumMembers = new WeakMap();
function __defineEnum(name, tag, names, loc) {
  const variants = new Map();
  for (const variant of names) {
    __step(loc);
    const value = Object.freeze(Object.create(null));
    __nominalValues.set(value, {kind: 'enum', name, tag, variant});
    variants.set(variant, value);
  }
  const constructor = __stdlibFunction(value => {
    if (__nominalValues.get(value)?.tag === tag) return value;
    if (!variants.has(value)) throw new TypeError('Not a valid ' + name + ' value');
    return variants.get(value);
  }, 1);
/*__CALLABLE_ENUM__*/  __enumMembers.set(constructor, {name, variants});
  return constructor;
}
function __defineStruct(name, tag, fields, loc) {
  const schema = new Map(fields);
  const construct = __stdlibFunction((...args) => {
    const bindings = fields.map(([, type], index) => [args[index], type]);
    __bindValues(bindings, loc);
    const value = Object.freeze(Object.create(null));
    const record = new Map(fields.map(([field], index) => [field, args[index]]));
    __nominalValues.set(value, {kind: 'struct', name, tag, schema, record});
    return value;
  }, fields.length);
/*__CALLABLE_STRUCT__*/  __callParameters.set(construct, [fields.map(([name]) => name), fields.length]);
  return construct;
}
function __setMember(value, target, name, loc) {
/*__SOURCE_WRITE__*/  if (target instanceof Map) return __set(value, target, name, loc);
  const nominal = __nominalValues.get(target);
/*__INTERFACE_READONLY__*/  if (!nominal?.record) throw new TypeError(loc + ': member assignment requires a struct or dictionary');
  if (!nominal.schema.has(name)) throw new Error(loc + ': ' + nominal.name + ' has no field ' + name);
  __bindValues([[value, nominal.schema.get(name)]], loc, () => nominal.record.set(name, value));
  return value;
}
function __displayNominal(value, nominal, active) {
/*__TOML_DISPLAY__*//*__FOUNTAIN_DISPLAY__*//*__INTERFACE_DISPLAY__*//*__UNFOLD_DISPLAY__*//*__TASK_DISPLAY__*/  if (!nominal.record) return nominal.name + '.' + nominal.variant;
  if (active.has(value)) return nominal.name + '(...)';
  active.add(value);
  const parts = [];
  for (const [name, item] of nominal.record) {
    __step('struct display');
    const text = typeof item === 'string' ? __quotedSequence(item) : __display(item, active, true);
    parts.push(name + '=' + text);
  }
  active.delete(value);
  return nominal.name + '(' + parts.join(', ') + ')';
}
function __equalNominal(left, right) {
  if (!left || !right || left.tag !== right.tag) return false;
  if (left === right) return true;
/*__TOML_EQUALITY__*//*__FOUNTAIN_EQUALITY__*//*__INTERFACE_EQUALITY__*//*__PAYLOAD_ENUM_EQUALITY__*/  if (!left.record || !right.record) return false;
  for (const [name, value] of left.record) {
    __step('struct equality');
    const other = right.record.get(name);
    if (value !== other && !__equal(value, other)) return false;
  }
  return true;
}
function __stringKey(key, loc) {
  if (typeof key !== 'string') throw new TypeError(loc + ': dictionary key requires String');
  return key;
}
function __condense(value) {
  return value instanceof Map ? value.get('value') ?? null : null;
}
function __checkDictionaryEntry(target, key) {
  if (target.size >= __dictionaryEntryLimit && !target.has(key)) {
    throw new RangeError('Dictionary entry limit exceeded');
  }
}
function __keyLabel(key) {
  return typeof key === 'string' ? ': ' + JSON.stringify(key) : '';
}
function __dict(entries, loc) {
  const result = new __GuestDictionary();
  for (const [evaluateKey, evaluateValue] of entries) {
    const key = evaluateKey();
    if (result.has(key)) throw new Error(loc + ': duplicate dictionary key' + __keyLabel(key));
    __checkDictionaryEntry(result, key);
    result.set(key, evaluateValue());
  }
  return result;
}
const __sequenceLimit = __repeatSequenceLimit;
function __copySequence(values, loc, transform = value => value) {
  const result = [];
  for (const value of values) {
    __step(loc);
    if (result.length >= __sequenceLimit) throw new RangeError('JS sequence resource limit exceeded');
    result.push(transform(value));
  }
  return result;
}
function __immutable(kind, items) {
  // Backing arrays stay private. Freezing only the outer sequence preserves
  // references to mutable children and their existing writable contracts.
  const value = Object.freeze(Object.create(null));
  __immutableSequences.set(value, {kind, items: Object.freeze(items)});
  return value;
}
function __equalImmutable(left, right) {
  if (!left || !right || left.kind !== right.kind || left.items.length !== right.items.length) return false;
  if (left === right) return true;
  return left.items.every((value, index) => {
    __step('sequence equality');
    return value === right.items[index] || __equal(value, right.items[index]);
  });
}
function __immutableBinary(op, a, b, left, right) {
  if (op === '*') {
    const sequence = left || right;
    const count = left ? b : a;
    if (typeof count !== 'bigint') throw new TypeError('Sequence repeat count must be Int');
    if (count < -__sequenceIndexMax - 1n || count > __sequenceIndexMax) {
      throw new RangeError('Sequence repeat count exceeds the index-sized Int range');
    }
    if (!sequence.items.length || count <= 0n) return __immutable(sequence.kind, []);
    if (count > BigInt(__sequenceLimit) / BigInt(sequence.items.length)) {
      throw new RangeError('JS sequence resource limit exceeded');
    }
    __reserveSequenceUnits(count * BigInt(sequence.items.length));
    const repeated = function* () {
      for (let index = 0; index < Number(count); index++) yield* sequence.items;
    };
    return __immutable(sequence.kind, __copySequence(repeated(), 'sequence repeat'));
  }
  if (!left || !right || left.kind !== right.kind) throw new TypeError('Expected matching sequence kinds');
  if (op === '+') {
    __checkSequenceConcatenation(left.items.length, right.items.length);
    const joined = function* () { yield* left.items; yield* right.items; };
    return __immutable(left.kind, __copySequence(joined(), 'sequence concatenation'));
  }
  if (!['<', '<=', '>', '>='].includes(op)) throw new TypeError('Unsupported immutable sequence operator');
  for (let index = 0; index < Math.min(left.items.length, right.items.length); index++) {
    __step('sequence comparison');
    const a = left.items[index], b = right.items[index];
    if (a !== b && !__equal(a, b)) {
      return __binary(op, typeof a === 'boolean' ? BigInt(a) : a, typeof b === 'boolean' ? BigInt(b) : b);
    }
  }
  return __binary(op, BigInt(left.items.length), BigInt(right.items.length));
}
function __quotedSequence(value, bytes = false, emit = null) {
  let single = false, double = false;
  for (const point of value) {
    __step('sequence display');
    if (point === (bytes ? 39n : "'")) single = true;
    if (point === (bytes ? 34n : '"')) double = true;
  }
  const quote = single && !double ? '"' : "'";
  const parts = [quote];
  for (const point of value) {
    const ch = bytes ? String.fromCharCode(Number(point)) : point;
    const code = ch.codePointAt(0);
    if (ch === quote || ch === '\\') parts.push('\\' + ch);
    else if (code === 9) parts.push('\\t');
    else if (code === 10) parts.push('\\n');
    else if (code === 13) parts.push('\\r');
    else if (bytes ? code < 32 || code > 126 : ch !== ' ' && /[\p{C}\p{Z}]/u.test(ch)) {
      const [tag, width] = code < 256 ? ['x', 2] : code < 65536 ? ['u', 4] : ['U', 8];
      parts.push('\\' + tag + code.toString(16).padStart(width, '0'));
    } else parts.push(ch);
    if (emit && parts.length >= 512) {
      emit(parts.join(''));
      parts.length = 0;
    }
  }
  parts.push(quote);
  const tail = parts.join('');
  if (emit) emit(tail);
  else return tail;
}
// Match the reference host's shortest round-trip representation. Scientific
// notation changes the byte cost as well as the spelling of these magnitudes.
function __stdoutFloat(value) {
  if (Object.is(value, -0)) return '-0.0';
  if (Number.isNaN(value)) return 'nan';
  if (value === Infinity) return 'inf';
  if (value === -Infinity) return '-inf';
  const magnitude = Math.abs(value);
  if (magnitude >= 1e16 || (magnitude !== 0 && magnitude < 1e-4)) {
    const [digits, exponent] = value.toExponential().split('e');
    return digits + 'e' + exponent[0] + exponent.slice(1).padStart(2, '0');
  }
  return String(value) + (Number.isInteger(value) ? '.0' : '');
}
// Emit only complete records. A local check never spends the shared balance:
// the broker still charges the final UTF-8 record after argument evaluation.
function __stdoutText(root) {
  const active = new Set(), chunks = [];
  let pending = '', size = 1n; // final LF
  function check(extra) {
    if (size + BigInt(extra) > __stdoutBytesLeft) __stop('stdout byte limit exceeded');
  }
  function emit(text) {
    check(text.length);
    const bytes = Buffer.byteLength(text, 'utf8');
    check(bytes);
    size += BigInt(bytes);
    pending += text;
    if (pending.length >= 4096) { chunks.push(pending); pending = ''; }
  }
  function* visit(value, nested) {
    if (typeof value === 'string') {
      if (nested) {
        check(value.length + 2);
        __quotedSequence(value, false, emit);
      } else emit(value);
      return;
    }
    if (typeof value === 'number') { emit(__stdoutFloat(value)); return; }
    if (typeof value === 'function') { emit('<callable>'); return; }
    const nominal = __nominalValues.get(value);
    const immutable = __immutableSequences.get(value);
    const result = __resultValues.get(value);
/*__TOML_NESTED__*/    if (immutable?.kind === 'bytes') {
      check(immutable.items.length + 3);
      emit('b');
      __quotedSequence(immutable.items, true, emit);
      return;
    }
    if (nominal?.kind === 'struct') {
      if (active.has(value)) { emit(nominal.name + '(...)'); return; }
      active.add(value);
      emit(nominal.name + '(');
      let first = true;
      for (const [name, item] of nominal.record) {
        __step('struct display');
        if (!first) emit(', ');
        first = false;
        emit(name);
        emit('=');
        yield item;
      }
      emit(')');
    } else if (result) {
      if (active.has(value)) { emit('...'); return; }
      active.add(value);
      emit(result.ok ? 'result ok(' : 'result err(');
      yield result.payload;
      emit(')');
    } else if (value instanceof Map) {
      if (active.has(value)) { emit('{...}'); return; }
      active.add(value);
      emit('{');
      let first = true;
      for (const [key, item] of value) {
        if (!first) emit(', ');
        first = false;
        yield key;
        emit(': ');
        yield item;
      }
      emit('}');
    } else if (immutable || Array.isArray(value) || value instanceof __GuestSet) {
      const set = value instanceof __GuestSet;
      const left = immutable ? '(' : set ? 'set([' : '[';
      const right = immutable ? ')' : set ? '])' : ']';
      if (active.has(value)) { emit(left + '...' + right); return; }
      active.add(value);
      emit(left);
      let first = true;
      for (const item of immutable ? immutable.items : value) {
        if (immutable) __step('tuple display');
        if (!first) emit(', ');
        first = false;
        yield item;
      }
      if (immutable?.items.length === 1) emit(',');
      emit(right);
    } else {
      emit(__display(value));
      return;
    }
    active.delete(value);
  }
  const stack = [visit(root, false)];
  while (stack.length) {
    const next = stack[stack.length - 1].next();
    if (next.done) stack.pop();
    else stack.push(visit(next.value, true));
  }
  chunks.push(pending);
  return chunks.join('');
}
function __displayImmutable(value, record, active) {
  if (record.kind === 'bytes') return 'b' + __quotedSequence(record.items, true);
  if (active.has(value)) return '(...)';
  active.add(value);
  const rendered = record.items.map(item => {
    __step('tuple display');
    return typeof item === 'string' ? __quotedSequence(item) : __display(item, active, true);
  }).join(', ');
  active.delete(value);
  return '(' + rendered + (record.items.length === 1 ? ',' : '') + ')';
}
function __position(index, length, loc) {
  if (typeof index !== 'bigint') throw new TypeError(loc + ': sequence index must be an Int');
  const size = BigInt(length);
  if (index < 0n) index += size;
  if (index < 0n || index >= size) throw new RangeError(loc + ': index out of bounds');
  return index;
}
function __textAt(text, index, loc) {
  if (typeof index !== 'bigint') throw new TypeError(loc + ': sequence index must be an Int');
  const reverse = index < 0n;
  const target = reverse ? -index - 1n : index;
  // Every possible match is within the UTF-16 length and exactly representable.
  const position = target >= BigInt(text.length) ? text.length : Number(target);
  let offset = reverse ? text.length : 0;
  for (let n = 0; reverse ? offset > 0 : offset < text.length; ++n) {
    if (n % __keyBytesPerStep === 0) __step(loc);
    const boundary = offset;
    if (reverse) {
      const unit = text.charCodeAt(--offset);
      if (unit >= 0xdc00 && unit <= 0xdfff && offset > 0) {
        const prior = text.charCodeAt(offset - 1);
        if (prior >= 0xd800 && prior <= 0xdbff) --offset;
      }
    } else {
      offset += text.codePointAt(offset) > 0xffff ? 2 : 1;
    }
    if (n === position) return reverse ? text.slice(offset, boundary) : text.slice(boundary, offset);
  }
  throw new RangeError(loc + ': index out of bounds');
}
function __get(sequence, index, loc) {
/*__SOURCE_GET__*/  if (sequence instanceof Map) {
    const key = sequence instanceof __GuestDictionary ? index : __stringKey(index, loc);
    if (!sequence.has(key)) throw new Error(loc + ': dictionary key not found' + __keyLabel(key));
    return sequence.get(key);
  }
  const nominal = __nominalValues.get(sequence);
  if (nominal?.kind === 'range') {
    const position = __position(index, nominal.length, loc);
    return nominal.record.get('start') + position * nominal.record.get('step');
  }
  if (typeof sequence === 'string') return __textAt(sequence, index, loc);
  sequence = __immutableSequences.get(sequence)?.items ?? sequence;
  if (!Array.isArray(sequence)) throw new TypeError(loc + ': expected an indexable sequence or dictionary');
  return sequence[Number(__position(index, sequence.length, loc))];
}
function __sliceBound(value, name, loc) {
  if (value !== null && typeof value !== 'bigint') {
    throw new TypeError(loc + ': slice ' + name + ' must be an Int or none');
  }
  return value;
}
function __slice(sequence, start, stop, step, loc) {
  const text = typeof sequence === 'string';
  const immutable = __immutableSequences.get(sequence);
  if (immutable) sequence = immutable.items;
  const nominal = __nominalValues.get(sequence);
  const lazy = nominal?.kind === 'range';
  if (!text && !lazy && !Array.isArray(sequence)) {
    throw new TypeError(loc + ': slicing requires a list, string, tuple, bytes, or Range');
  }
  start = __sliceBound(start, 'start', loc);
  stop = __sliceBound(stop, 'stop', loc);
  const stride = __sliceBound(step, 'step', loc) ?? 1n;
  if (stride === 0n) throw new RangeError(loc + ': slice step cannot be zero');

  // Count code points without retaining the entire input as a second sequence.
  let length = sequence.length;
  if (text) {
    length = 0;
    for (const point of sequence) {
      __step(loc);
      length++;
    }
  }

  const reverse = stride < 0n;
  const size = lazy ? nominal.length : BigInt(length);
  const lower = reverse ? -1n : 0n;
  const upper = size + lower;
  const clip = (bound, fallback) => {
    if (bound === null) return fallback;
    if (bound < 0n) bound += size;
    if (bound < lower) return lower;
    if (bound > upper) return upper;
    return bound;
  };
  const first = clip(start, reverse ? upper : lower);
  const last = clip(stop, reverse ? lower : upper);
  if (lazy) return nominal.slice(sequence, first, last, stride);

  const distance = reverse ? first - last : last - first;
  const increment = reverse ? -stride : stride;
  const count = distance <= 0n ? 0n : 1n + (distance - 1n) / increment;
  if (count > BigInt(__sequenceLimit)) {
    throw new RangeError('Sequence slice resource limit exceeded');
  }

  if (text) {
    if (count === 0n) return '';
    // Walk the selected code points in source order. A stride larger than
    // the source can only select one point and never needs Number conversion.
    const begin = Number(reverse ? first + (count - 1n) * stride : first);
    const skip = count > 1n ? Number(increment) : 1;
    const selected = function* () {
      let index = 0, next = begin, remaining = Number(count);
      for (const point of sequence) {
        if (index++ !== next) continue;
        yield point;
        if (--remaining === 0) return;
        next += skip;
      }
    };
    let units = Number(count);
    if (length !== sequence.length) {
      for (const point of selected()) {
        units += point.length - 1;
        if (units > __sequenceLimit) {
          throw new RangeError('Sequence slice resource limit exceeded');
        }
      }
    }
    __reserveSequenceUnits(units);
    const result = [];
    for (const point of selected()) {
      __step(loc);
      result.push(point);
    }
    if (reverse) result.reverse();
    return result.join('');
  }

  // The outer list is new. Its elements retain their identities and contracts.
  __reserveSequenceUnits(count);
  const result = [];
  for (let i = first; reverse ? i > last : i < last; i += stride) {
    __step(loc);
    result.push(sequence[Number(i)]);
  }
  return immutable ? __immutable(immutable.kind, result) : result;
}
function __set(value, target, index, loc) {
/*__SOURCE_WRITE__*/  const dictionary = target instanceof Map;
  if (!dictionary && !Array.isArray(target)) throw new TypeError(loc + ': indexed assignment requires a list or dictionary');
  const slot = dictionary ? (target instanceof __GuestDictionary ? index : __stringKey(index, loc))
    : Number(__position(index, target.length, loc));
  const assign = () => {
    if (dictionary) {
      __checkDictionaryEntry(target, slot);
      target.set(slot, value);
    } else target[slot] = value;
  };
  const contract = __contracts.get(target);
  if (contract?.[0] === 'Quenched') {
    if (slot !== 'type' && slot !== 'value') {
      throw new TypeError(loc + ': Quenched requires exactly type and value fields');
    }
    if (slot === 'value' && value === null) assign();
    else __bindValues([[value, slot === 'type' ? 'String' : contract[1]]], loc, assign);
  } else if (contract?.[0] === 'Dict') {
    __bindValues([[slot, contract[2] ?? 'String'], [value, contract[1]]], loc, assign);
  } else if (contract) __bindValues([[value, contract[1]]], loc, assign);
  else assign();
  return value;
}

const __maxSteps = BigInt(process.env.THIRSTY_JS_MAX_STEPS ?? __defaultMaxSteps);
const __maxCallDepth = BigInt(process.env.THIRSTY_JS_MAX_CALL_DEPTH ?? __defaultMaxCallDepth);
let __stdoutBytesLeft = BigInt(process.env.THIRSTY_JS_MAX_STDOUT_BYTES ?? __defaultMaxStdoutBytes);
let __sequenceUnitsLeft = BigInt(process.env.THIRSTY_JS_MAX_TOTAL_SEQUENCE_UNITS ?? __defaultSequenceUnits);
if (__sequenceUnitsLeft < 0n || __sequenceUnitsLeft > 9223372036854775807n) {
  throw new RangeError('Invalid total sequence limit');
}
function __reserveSequenceUnits(size) {
  const units = BigInt(size);
  if (units < 0n || units > __sequenceUnitsLeft) __stop(__sequenceStopReason);
  __sequenceUnitsLeft -= units;
}
let __steps = 0n, __callDepth = 0n;
function __stop(reason, loc) {
  __failTerminal('execution stopped: ' + reason + (loc ? ' at ' + loc : ''), 1, true);
}
function __step(loc) {
/*__GENERATOR_REQUIRE_LIVE__*/  if (++__steps > __maxSteps) __stop('step limit exceeded', loc);
}
function* __iterate(value, loc) {
/*__FOUNTAIN_ITERATION__*//*__RANGE_ITERATION__*//*__UNFOLD_ITERATION__*//*__GENERATOR_ITERATION__*/  value = __immutableSequences.get(value)?.items ?? value;
  if (Array.isArray(value) || typeof value === 'string' || value instanceof __GuestSet) {
    yield* value;
    return;
  }
  if (!(value instanceof Map)) throw new TypeError(loc + ': value is not iterable');
  const keys = value.keys();
  const size = value.size;
  while (true) {
    if (value.size !== size) throw new Error(loc + ': dictionary changed size during iteration');
    const next = keys.next();
    if (next.done) return;
    yield next.value;
  }
}
"""

_DEFAULT_LIMITS = ExecutionLimits()
_NODE_HOST = (
    f"const __defaultSequenceUnits = {_DEFAULT_LIMITS.max_total_sequence_units}n;\n"
    f"const __sequenceStopStatus = {SEQUENCE_STOP_STATUS};\n"
    f"const __sequenceStopReason = {json.dumps(TOTAL_SEQUENCE_LIMIT_ERROR)};\n"
    f"const __defaultMaxSteps = {_DEFAULT_LIMITS.max_steps}n;\n"
    f"const __defaultMaxCallDepth = {_DEFAULT_LIMITS.max_call_depth}n;\n"
    f"const __defaultMaxStdoutBytes = {_DEFAULT_LIMITS.max_stdout_bytes}n;\n"
    f"const __dictionaryEntryLimit = {MAX_DICTIONARY_ENTRIES};\n"
    f"const __sequenceIndexMax = {sys.maxsize}n;\n"
    f"const __guestOperationFailed = {GUEST_OPERATION_FAILED};\n"
    + _NODE_HOST.replace(
        "/*__FILE_OUTPUT_STOP__*/", _FILE_OUTPUT_STOP_BRANCH + _FILE_INPUT_STOP_BRANCH
    )
)
