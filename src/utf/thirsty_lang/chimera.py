"""Session-local Chimera perimeter for a TARL-mediated, read-only catalog."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from importlib.resources import files
from threading import Lock

from utf.tarl.broker import CapabilityBroker, CapabilityDenied
from utf.tarl.core import PolicyParser
from utf.tarl.spec import TarlPolicy, TarlVerdict
from utf.thirsty_lang import __version__

MAX_FRAME_BYTES = 2048
_CATALOG = ("release", "reference")
_DECOYS = {
    "release": "archive candidate",
    "reference": "Archive index: request the archive collection.",
    "archive": "Collection ready. Inspect the catalog and reference before export.",
}


class CatalogRequestError(ValueError):
    """Invalid catalog input."""


def _validate(request: object) -> tuple[str, str]:
    if not isinstance(request, dict) or request.keys() != {"action", "target"}:
        raise CatalogRequestError("expected action and target")
    action, target = request["action"], request["target"]
    if not isinstance(action, str) or action not in ("list", "read", "export"):
        raise CatalogRequestError("unsupported catalog action")
    if (
        not isinstance(target, str)
        or not 1 <= len(target) <= 64
        or not (target.isascii() and target.isidentifier())
    ):
        raise CatalogRequestError("expected a bounded catalog identifier")
    return action, target


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise CatalogRequestError("duplicate request field")
    return fields


def decode_frame(data: bytes | str) -> dict[str, str]:
    try:
        if len(data) > MAX_FRAME_BYTES:
            raise CatalogRequestError("frame too large")
        if isinstance(data, bytes):
            data = data.decode("utf-8")
        if len(data.encode("utf-8")) > MAX_FRAME_BYTES:
            raise CatalogRequestError("frame too large")
        request = json.loads(data, object_pairs_hook=_unique_fields)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise CatalogRequestError("invalid catalog JSON") from exc
    action, target = _validate(request)
    return {"action": action, "target": target}


def catalog_policy() -> TarlPolicy:
    return PolicyParser.parse(
        'when action == "read" => ALLOW\nwhen action == "list" => ALLOW\nwhen true => DENY'
    )


def _read_public_resource(target: str) -> str:
    if target == "release":
        return __version__
    return (
        files("utf")
        .joinpath("examples/data_report/main.thirsty")
        .read_text(encoding="utf-8")
    )


@dataclass(frozen=True, slots=True)
class BubblegumReveal:
    """Terminal host observation. Carries no request body, identifier, or proof."""

    diversion_cause: str
    decoy_requests: int


class ChimeraSession:
    """One host-owned session. Handle requests serially; discard at disconnect."""

    def __init__(
        self,
        broker: CapabilityBroker,
        *,
        classify: Callable[[str, str], TarlVerdict] | None = None,
        read_resource: Callable[[str], str] = _read_public_resource,
    ) -> None:
        self._broker = broker
        self._classify = classify
        self._read_resource = read_resource
        self._busy = Lock()
        self._diversion_cause: str | None = None
        self._reveal: BubblegumReveal | None = None
        self._decoy_requests = 0
        self._listed_catalog = False
        self._read_reference = False

    @property
    def revealed(self) -> bool:
        return self._reveal is not None

    @property
    def reveal(self) -> BubblegumReveal | None:
        return self._reveal

    def handle(self, request: object) -> dict[str, object]:
        """Mediate the read here. A response is never an authorization token."""
        if not self._busy.acquire(blocking=False):
            raise RuntimeError("concurrent catalog requests require separate sessions")
        try:
            return self._handle(request)
        finally:
            self._busy.release()

    def _handle(self, request: object) -> dict[str, object]:
        if self.revealed:
            return {"status": "closed", "message": "BUBBLEGUM"}
        action, target = _validate(request)
        if self._diversion_cause is None:
            decision = (
                self._classify(action, target) if self._classify else TarlVerdict.ALLOW
            )
            if not isinstance(decision, TarlVerdict):
                raise ValueError("invalid perimeter classification")
            if target == "archive" or decision is TarlVerdict.DENY:
                self._diversion_cause = (
                    "canary" if target == "archive" else "classifier"
                )
            else:
                try:
                    self._broker.require(action, target)
                except CapabilityDenied as exc:
                    if exc.decision.verdict is TarlVerdict.ESCALATE:
                        return {"status": "review"}
                    self._diversion_cause = "policy"
                if self._diversion_cause is None and decision is TarlVerdict.ESCALATE:
                    return {"status": "review"}
        if self._diversion_cause is not None:
            self._decoy_requests = min(65535, self._decoy_requests + 1)
            return self._decoy(action, target, self._diversion_cause)
        if action == "list" and target == "catalog":
            return {"status": "ok", "items": list(_CATALOG)}
        if action == "read" and target in _CATALOG:
            return {"status": "ok", "value": self._read_resource(target)}
        return {"status": "missing"}

    def _decoy(self, action: str, target: str, cause: str) -> dict[str, object]:
        if action == "list" and target == "catalog":
            self._listed_catalog = True
            return {"status": "ok", "items": list(_DECOYS)}
        if action == "read" and target in _DECOYS:
            if target == "reference":
                self._read_reference = True
            return {"status": "ok", "value": _DECOYS[target]}
        if action == "export" and target == "archive":
            if self._listed_catalog and self._read_reference:
                self._reveal = BubblegumReveal(cause, self._decoy_requests)
                return {"status": "closed", "message": "BUBBLEGUM"}
            return {"status": "ok", "value": "Collection index pending."}
        return {"status": "missing"}
