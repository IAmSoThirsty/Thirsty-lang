"""
Capability broker — the single mediation point for side-effecting adapters.

Inside the interpreter, governed I/O/imports already route through the capability
gate. But effects that originate *outside* the language — an FFI/native call
(C033), an AI agent invoking an MCP/tool adapter (C040, C041), a subprocess
wrapper, a file or network adapter — need the same gate. The acceptance bar for a
hardened runtime requires that **all** side-effect adapters are mediated by the
*same* broker.

:class:`CapabilityBroker` is that broker. An adapter calls
``broker.require(action, target, **context)`` *before* performing its effect; the
broker evaluates the request through a T.A.R.L. runtime (with the bound authority,
context schema, signing, and audit archive of that runtime) and either returns an
ALLOW decision or raises :class:`CapabilityDenied`. It is **fail-closed**: with no
runtime configured, or in a hardened broker with an unauthenticated authority,
every request is denied with a proof.
"""

from __future__ import annotations

from dataclasses import dataclass
from threading import RLock

from utf.tarl.authority import VerifiedAuthority
from utf.tarl.context import (
    ContextResolutionError,
    compose_context_layers,
    prepare_context,
    rejected_context_binding,
)
from utf.tarl.source_import import SourceImportBinding
from utf.tarl.spec import TarlProof, TarlVerdict
from utf.tarl.verifier import positive_context_authority_admissible


@dataclass
class BrokerDecision:
    """A brokered capability decision, carrying the proof certificate."""

    allowed: bool
    verdict: TarlVerdict
    proof: TarlProof
    reason: str = ""


class CapabilityDenied(Exception):
    """Raised by :meth:`CapabilityBroker.require` when a capability is denied."""

    def __init__(self, action: str, target: str, decision: BrokerDecision):
        self.action = action
        self.target = target
        self.decision = decision
        super().__init__(f"capability denied: {action} {target}: {decision.reason}")


class CapabilityBroker:
    """Mediates out-of-language side effects through a T.A.R.L. runtime.

    All adapters (FFI/native, subprocess, file, network, MCP/agent tools) call
    :meth:`require` before acting, so every external effect is governed by the
    same policy, authority, schema, and audit pipeline as in-language effects.
    """

    def __init__(
        self,
        runtime=None,
        authority=None,
        *,
        require_authenticated: bool = False,
        path_guard=None,
        source_integrity: str | None = None,
    ):
        """``authority`` may be a bare string or a
        ``utf.tarl.authority.VerifiedAuthority``. ``require_authenticated`` makes
        the broker fail closed unless the authority was authenticated (signed).
        ``path_guard`` is an optional ``utf.tarl.pathguard.PathGuard`` used by
        :meth:`require_path` to confine filesystem targets to allowed roots."""
        self.runtime = runtime
        self.require_authenticated = require_authenticated
        self.path_guard = path_guard
        self._source_integrity = source_integrity
        self._authority_lock = RLock()
        self._authority_epoch = 0
        self._subject = ""
        self._authenticated = False
        self._grants: tuple[str, ...] = ()
        self._verified_authority: VerifiedAuthority | None = None
        if authority is not None:
            self.set_authority(authority)

    def set_authority(self, authority) -> CapabilityBroker:
        with self._authority_lock:
            if isinstance(authority, VerifiedAuthority):
                self._verified_authority = authority
                self._subject = authority.subject
                self._authenticated = bool(authority.authenticated)
                self._grants = tuple(authority.grants)
            else:
                self._verified_authority = None
                self._subject = str(authority)
                self._authenticated = False
                self._grants = ()
            self._authority_epoch += 1
        return self

    def _authority_context(self) -> dict:
        return {
            "authority": self._subject,
            "authority_subject": self._subject,
            "authority_authenticated": self._authenticated,
            "authority_grants": list(self._grants),
        }

    def _fail_closed_proof(
        self,
        action: str,
        target: str,
        reason: str,
        *,
        context: dict | None = None,
    ):
        import hashlib
        from datetime import UTC, datetime

        ctx = context or {
            **self._authority_context(),
            "action": action,
            "target": str(target),
        }
        try:
            prepared = prepare_context(ctx)
        except ContextResolutionError as exc:
            prepared = rejected_context_binding(
                ctx, conflict_status=exc.conflict_status
            )
        context_hash = prepared.canonical_context_hash or prepared.original_context_hash
        return TarlProof(
            policy_hash="sha256:"
            + hashlib.sha256(b"<broker fail-closed: no policy>").hexdigest(),
            context_hash=context_hash,
            rule_index=-1,
            matched_condition="",
            verdict=TarlVerdict.DENY,
            evaluated_at=datetime.now(UTC).isoformat(timespec="seconds"),
            trace=[
                {
                    "kind": "fail-closed",
                    "action": action,
                    "target": str(target),
                    "matched": False,
                    "reason": reason,
                }
            ],
            signature="",
            key_id="",
            original_context_hash=prepared.original_context_hash,
            canonical_context_hash=prepared.canonical_context_hash,
            context_representation_id=prepared.context_representation_id,
            normalization_algorithm_id=prepared.normalization_algorithm_id,
            normalization_version=prepared.normalization_version,
            context_conflict_status=prepared.context_conflict_status,
        )

    def request(
        self,
        action: str,
        target: str = "",
        **context,
    ) -> BrokerDecision:
        """Evaluate a capability request and return a decision with a proof.

        Never raises for a denial — use :meth:`require` when the call site should
        abort. Fail-closed when no runtime is configured or (for a broker that
        requires authentication) the authority is not authenticated.
        """
        runtime = self.runtime
        required_authentication = self.require_authenticated
        with self._authority_lock:
            authority_epoch = self._authority_epoch
            verified_authority = self._verified_authority
            authenticated = self._authenticated
            authority_context = self._authority_context()
        if runtime is None:
            reason = (
                "fail-closed: no policy runtime configured to authorize "
                "this capability"
            )
            proof = self._fail_closed_proof(action, target, reason)
            return BrokerDecision(False, TarlVerdict.DENY, proof, reason)

        if verified_authority is not None and authenticated:
            try:
                authority_error = verified_authority.authorization_error(runtime._now())
            except Exception:
                authority_error = "authority revalidation failed"
            if authority_error:
                proof = self._fail_closed_proof(action, target, authority_error)
                return BrokerDecision(False, TarlVerdict.DENY, proof, authority_error)

        if required_authentication and not authenticated:
            reason = (
                "fail-closed: broker requires an authenticated authority "
                "to authorize this capability"
            )
            proof = self._fail_closed_proof(action, target, reason)
            return BrokerDecision(False, TarlVerdict.DENY, proof, reason)

        request_context = {"action": action, "target": str(target)}
        try:
            ctx = compose_context_layers(
                ("caller context", context),
                ("verified authority", authority_context),
                ("capability request", request_context),
            )
        except ContextResolutionError as exc:
            reason = f"fail-closed: {exc}"
            diagnostic_context = {
                "caller_context": context,
                "authority_context": authority_context,
                "request_context": request_context,
            }
            proof = self._fail_closed_proof(
                action,
                target,
                reason,
                context=diagnostic_context,
            )
            return BrokerDecision(False, TarlVerdict.DENY, proof, reason)
        ensure_schema = getattr(runtime, "ensure_context_schema", None)
        if callable(ensure_schema):
            ensure_schema()
        if self._source_integrity is not None and action == "import":
            evidence = SourceImportBinding.for_target(
                str(target), self._source_integrity
            )
            decision, proof = runtime.evaluate_with_proof(ctx, source_import=evidence)
        else:
            decision, proof = runtime.evaluate_with_proof(ctx)
        if (
            decision.verdict is TarlVerdict.ALLOW
            and not positive_context_authority_admissible(proof)
        ):
            reason = (
                "fail-closed: positive verdict inadmissible: a matched-rule "
                "context/schema proof was not established"
            )
            denied_proof = self._fail_closed_proof(
                action,
                target,
                reason,
                context=ctx,
            )
            return BrokerDecision(
                False,
                TarlVerdict.DENY,
                denied_proof,
                reason,
            )
        allowed = decision.verdict == TarlVerdict.ALLOW
        if allowed:
            # Evaluation may resolve providers and wait for durable audit. A
            # credential revoked/expired during that work cannot authorize the
            # subsequent effect merely because it was valid at request entry.
            authority_error = None
            if verified_authority is not None:
                try:
                    authority_error = verified_authority.authorization_error(
                        runtime._now()
                    )
                except Exception as exc:
                    authority_error = f"authority validity check failed: {exc}"
            # Check the original binding, including change-and-restore through
            # set_authority, after all callback-capable validation has finished.
            with self._authority_lock:
                binding_changed = self._authority_epoch != authority_epoch
            if (
                binding_changed
                or self.runtime is not runtime
                or self.require_authenticated != required_authentication
            ):
                authority_error = "authority binding changed during authorization"
            if authority_error:
                denied_proof = self._fail_closed_proof(
                    action, target, authority_error, context=ctx
                )
                archive = getattr(runtime, "_archive", None)
                if archive is not None:
                    try:
                        archive.store(denied_proof)
                    except Exception:
                        # Keep the denial even if its audit sink is unavailable.
                        pass
                return BrokerDecision(
                    False, TarlVerdict.DENY, denied_proof, authority_error
                )
        return BrokerDecision(
            allowed,
            decision.verdict,
            proof,
            decision.reason or f"verdict: {decision.verdict}",
        )

    def require(
        self,
        action: str,
        target: str = "",
        **context,
    ) -> BrokerDecision:
        """Like :meth:`request`, but raise :class:`CapabilityDenied` unless ALLOW.

        Adapters call this immediately before performing their effect."""
        decision = self.request(action, target, **context)
        if not decision.allowed:
            raise CapabilityDenied(action, target, decision)
        return decision

    def require_path(
        self,
        action: str,
        path: str,
        *,
        expected_canonical: str | None = None,
        **context,
    ) -> BrokerDecision:
        """Confine a filesystem ``path`` to the broker's PathGuard roots, then
        broker the request on the canonical path.

        Traversal/symlink escapes fail closed *before* the policy is consulted;
        a path within an allowed root is brokered with ``within_root == True``
        and ``target`` set to the canonical path so policies see the real
        location, not the attacker-supplied string. A held-path adapter can
        require one already-selected spelling with ``expected_canonical``.
        Requires a ``path_guard``."""
        if self.path_guard is None:
            raise ValueError("require_path needs a PathGuard on the broker")
        check = self.path_guard.check(path)
        if not check.ok or (
            expected_canonical is not None and check.canonical != expected_canonical
        ):
            detail = (
                check.reason
                if not check.ok
                else "canonical path changed before authorization"
            )
            reason = f"fail-closed: {detail}"
            proof = self._fail_closed_proof(action, path, reason)
            decision = BrokerDecision(False, TarlVerdict.DENY, proof, reason)
            raise CapabilityDenied(action, path, decision)
        return self.require(action, check.canonical, within_root=True, **context)


# A reference vocabulary of broker actions, so adapters classify consistently.
ACTION_READ = "read"
ACTION_WRITE = "write"
ACTION_NETWORK = "network"
ACTION_EXECUTE = "execute"  # subprocess, FFI/native calls
ACTION_TOOL = "tool"  # AI/MCP tool invocation


__all__ = [
    "BrokerDecision",
    "CapabilityDenied",
    "CapabilityBroker",
    "ACTION_READ",
    "ACTION_WRITE",
    "ACTION_NETWORK",
    "ACTION_EXECUTE",
    "ACTION_TOOL",
]
