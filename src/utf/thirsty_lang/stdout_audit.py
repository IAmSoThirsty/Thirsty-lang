"""Record an ordinary governed stdout dispatch at its host boundary."""

import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import uuid4

from utf.tarl.archive import TarlAuditArchive
from utf.tarl.runtime import TarlRuntime
from utf.tarl.spec import TarlProof
from utf.thirsty_lang.execution import ExecutionError


class StdoutIntentDenied(ExecutionError):
    """A required intent could not be committed before dispatch."""


class StdoutOutcomeUnavailable(ExecutionError):
    """The host attempted stdout and could not confirm its effect in the archive."""


class StdoutDispatch:
    """One output attempt. Each distinct participating archive gets one intent."""

    def __init__(self) -> None:
        self.audited = False
        self._used = False
        self._expiry_checks: list[tuple[TarlRuntime, str]] = []
        self._pending: list[tuple[TarlAuditArchive, str, bool]] = []

    def __enter__(self) -> "StdoutDispatch":
        return self

    def prepare(self, runtime: object, proof: TarlProof) -> None:
        if self._used:
            raise ExecutionError("stdout dispatch was already used")
        if not isinstance(runtime, TarlRuntime):
            return
        if proof.expires_at is not None:
            self._expiry_checks.append((runtime, proof.expires_at))
        settings = runtime.stdout_audit()
        if settings is None:
            return
        archive, required = settings
        self.audited = True
        try:
            if archive is None:
                raise ValueError("Archive unavailable")
            for index, (prior, dispatch_id, prior_required) in enumerate(self._pending):
                if prior is archive:
                    self._pending[index] = (
                        archive,
                        dispatch_id,
                        required or prior_required,
                    )
                    return
            dispatch_id = uuid4().hex
            archive.prepare_stdout(proof, dispatch_id)
            self._pending.append((archive, dispatch_id, required))
        except (OSError, sqlite3.Error, ValueError) as exc:
            if required:
                raise StdoutIntentDenied(
                    "required stdout intent could not be stored"
                ) from exc

    def check_authorization_windows(self) -> None:
        """Validate time-bound authorizations after all intent writes."""
        for runtime, expiration in self._expiry_checks:
            try:
                now = runtime._now() or datetime.now(UTC)
                expired = now >= datetime.fromisoformat(expiration)
            except (TypeError, ValueError) as exc:
                raise StdoutIntentDenied(
                    "stdout authorization time unavailable"
                ) from exc
            if expired:
                raise StdoutIntentDenied(
                    "stdout authorization expired before publication"
                )

    def publish(self, write_and_flush: Callable[[], None]) -> None:
        if self._used:
            raise ExecutionError("stdout dispatch was already used")
        self._used = True
        try:
            write_and_flush()
        except BaseException as exc:
            recorded = self._finish("uncertain")
            if (
                self.audited
                and isinstance(exc, Exception)
                and (not recorded or isinstance(exc, (OSError, ValueError)))
            ):
                raise StdoutOutcomeUnavailable(
                    "stdout write or flush could not be confirmed"
                ) from exc
            raise
        if not self._finish("flushed"):
            raise StdoutOutcomeUnavailable(
                "stdout was flushed but its required receipt could not be stored"
            )

    def _finish(self, outcome: str) -> bool:
        succeeded = True
        for archive, dispatch_id, required in self._pending:
            try:
                archive.finish_stdout(dispatch_id, outcome)
            except (OSError, sqlite3.Error, ValueError):
                if required:
                    succeeded = False
        self._pending.clear()
        return succeeded

    def __exit__(self, *_exc) -> None:
        self._used = True
        # An exception or deadline before publish leaves the stream untouched.
        self._finish("not_dispatched")
