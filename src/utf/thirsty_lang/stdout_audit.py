"""Record ordinary governed output at its host publication boundary."""

import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from hashlib import sha256
from uuid import uuid4

from utf.tarl.archive import TarlAuditArchive
from utf.tarl.runtime import TarlRuntime
from utf.tarl.spec import TarlProof
from utf.thirsty_lang.execution import ExecutionError


class PublicationIntentDenied(ExecutionError):
    """A required intent could not be committed before dispatch."""


class PublicationOutcomeUnavailable(ExecutionError):
    """The host attempted an effect without a confirmed outcome receipt."""


def require_unprotected_audit_destination(
    archive: TarlAuditArchive | None, destination: str, *, denial: str
) -> None:
    """Refuse a filesystem change to the operator archive or its sidecars."""
    if archive is None:
        return
    try:
        protected = archive.protects_destination(destination)
    except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
        raise PublicationIntentDenied(
            "could not verify the audit archive location"
        ) from error
    if protected:
        raise PublicationIntentDenied(denial)


class PublicationDispatch:
    """One output attempt. Each distinct participating archive gets one intent."""

    def __init__(self, *, destination: str | None = None) -> None:
        self.audited = False
        self._destination = destination
        self._label = "stdout" if destination is None else "file publication"
        self._success = "flushed" if destination is None else "published"
        self._used = False
        self._expiry_checks: list[tuple[TarlRuntime, str]] = []
        self._pending: list[tuple[TarlAuditArchive, str, bool]] = []

    def __enter__(self) -> "PublicationDispatch":
        return self

    def prepare(self, runtime: object, proof: TarlProof) -> None:
        if self._used:
            raise ExecutionError(f"{self._label} dispatch was already used")
        if not isinstance(runtime, TarlRuntime):
            return
        if proof.expires_at is not None:
            self._expiry_checks.append((runtime, proof.expires_at))
        settings = runtime.publication_audit()
        if settings is None:
            return
        archive, required = settings
        if isinstance(archive, TarlAuditArchive) and self._destination is not None:
            require_unprotected_audit_destination(
                archive,
                self._destination,
                denial="file publication would replace audit storage",
            )
        if proof.launch_binding is None:
            return
        self.audited = True
        try:
            if not isinstance(archive, TarlAuditArchive):
                raise ValueError("Publication archive unavailable")
            for index, (prior, dispatch_id, prior_required) in enumerate(self._pending):
                if prior is archive:
                    self._pending[index] = (
                        archive,
                        dispatch_id,
                        required or prior_required,
                    )
                    return
            dispatch_id = uuid4().hex
            if self._destination is None:
                archive.prepare_stdout(proof, dispatch_id)
            else:
                integrity = (
                    "sha256-" + sha256(self._destination.encode("utf-8")).hexdigest()
                )
                archive.prepare_file_publication(proof, dispatch_id, integrity)
            self._pending.append((archive, dispatch_id, required))
        except (OSError, sqlite3.Error, ValueError) as exc:
            if required:
                raise PublicationIntentDenied(
                    f"required {self._label} intent could not be stored"
                ) from exc

    def check_authorization_windows(self) -> None:
        """Validate time-bound authorizations after all intent writes."""
        for runtime, expiration in self._expiry_checks:
            try:
                now = runtime._now() or datetime.now(UTC)
                expired = now >= datetime.fromisoformat(expiration)
            except (TypeError, ValueError) as exc:
                raise PublicationIntentDenied(
                    f"{self._label} authorization time unavailable"
                ) from exc
            if expired:
                raise PublicationIntentDenied(
                    f"{self._label} authorization expired before publication"
                )

    def publish(self, apply: Callable[[], None]) -> None:
        if self._used:
            raise ExecutionError(f"{self._label} dispatch was already used")
        self._used = True
        try:
            apply()
        except BaseException as exc:
            recorded = self._finish("uncertain")
            if (
                self.audited
                and isinstance(exc, Exception)
                and (
                    not recorded
                    or (
                        self._destination is None
                        and isinstance(exc, (OSError, ValueError))
                    )
                )
            ):
                raise PublicationOutcomeUnavailable(
                    f"{self._label} result could not be confirmed"
                ) from exc
            raise
        if not self._finish(self._success):
            raise PublicationOutcomeUnavailable(
                f"{self._label} succeeded but its required receipt could not be stored"
            )

    def _finish(self, outcome: str) -> bool:
        succeeded = True
        for archive, dispatch_id, required in self._pending:
            try:
                if self._destination is None:
                    archive.finish_stdout(dispatch_id, outcome)
                else:
                    archive.finish_file_publication(dispatch_id, outcome)
            except (OSError, sqlite3.Error, ValueError):
                if required:
                    succeeded = False
        self._pending.clear()
        return succeeded

    def __exit__(self, *_exc) -> None:
        self._used = True
        # An exception or deadline before dispatch leaves publication untouched.
        self._finish("not_dispatched")


StdoutDispatch = PublicationDispatch
StdoutIntentDenied = PublicationIntentDenied
StdoutOutcomeUnavailable = PublicationOutcomeUnavailable
