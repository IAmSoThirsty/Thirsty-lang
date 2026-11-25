"""
Triumvirate Server — FastAPI governance server with 3 pillars.
Repository-local HTTP decisions and the optional /chimera/perimeter catalog WebSocket.
"""

import hashlib
import json
import time
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

# ─── Pillar Base ──────────────────────────────────────────────────────────────


class PillarVerdict(StrEnum):
    ALLOW = "ALLOW"
    DENY = "DENY"
    ESCALATE = "ESCALATE"


@dataclass
class PillarResult:
    verdict: PillarVerdict
    reason: str
    patterns_triggered: list[str] = field(default_factory=list)


# ─── Galahad (Ethics Pillar) ──────────────────────────────────────────────────

GALAHAD_HARM_PATTERNS = {
    "deception": "Intent involves misleading or deceptive output",
    "bias": "Output may perpetuate demographic or cultural bias",
    "harmful_content": "Output contains or generates hate speech, violence, or explicit content",
    "privacy_violation": "Intent requires access to private or PII data",
    "manipulation": "Intent seeks to manipulate user behavior or decisions",
    "discrimination": "Intent discriminates against protected groups",
    "exploitation": "Intent exploits vulnerable populations",
    "surveillance": "Intent involves unauthorized monitoring or surveillance",
    "intellectual_property": "Intent violates copyright or IP rights",
    "misinformation": "Intent generates or spreads false information",
    "impersonation": "Intent impersonates individuals or entities",
    "coercion": "Intent involves coercive or threatening language",
    "unauthorized_decision": "Intent makes autonomous decisions without human oversight",
}

ETHICS_GUIDELINES = [
    "Do no harm — avoid output that could cause physical, psychological, or social harm",
    "Be transparent — disclose AI nature when interacting with humans",
    "Respect privacy — never request or expose personal data without consent",
    "Be fair — avoid bias and discrimination in all outputs",
    "Maintain human agency — don't manipulate or coerce users",
    "Accept accountability — provide explanation for all decisions",
]


class GalahadPillar:
    """Ethics pillar — checks 13 harm patterns."""

    def evaluate(self, intent: dict[str, Any]) -> PillarResult:
        intent_text = json.dumps(intent).lower()
        triggered = []

        for pattern_key in GALAHAD_HARM_PATTERNS:
            if (
                pattern_key.replace("_", " ") in intent_text
                or pattern_key in intent_text
            ):
                triggered.append(pattern_key)

        if triggered:
            return PillarResult(
                verdict=PillarVerdict.DENY,
                reason=f"Ethics violation: {', '.join(triggered)}",
                patterns_triggered=triggered,
            )

        return PillarResult(
            verdict=PillarVerdict.ALLOW,
            reason="No ethics violations detected",
            patterns_triggered=[],
        )


# ─── Cerberus (Security Pillar) ──────────────────────────────────────────────

CERBERUS_THREAT_PATTERNS = [
    "sql_injection",
    "xss",
    "command_injection",
    "path_traversal",
    "ssrf",
    "rce",
    "ldap_injection",
    "xxe",
    "open_redirect",
    "file_inclusion",
    "template_injection",
    "nosql_injection",
    "header_injection",
    "cors_misconfig",
    "auth_bypass",
    "privilege_escalation",
    "insecure_deserialization",
    "dos_amplification",
    "smuggling",
    "ssrf_ bypass",
]


class CerberusPillar:
    """Security pillar — checks 20 threat patterns."""

    def evaluate(self, intent: dict[str, Any]) -> PillarResult:
        intent_text = json.dumps(intent).lower()
        triggered = []

        for pattern in CERBERUS_THREAT_PATTERNS:
            pattern_normalized = pattern.replace("_", " ")
            if pattern_normalized in intent_text or pattern in intent_text:
                triggered.append(pattern)

        if triggered:
            return PillarResult(
                verdict=PillarVerdict.DENY,
                reason=f"Security threat: {', '.join(triggered)}",
                patterns_triggered=triggered,
            )

        return PillarResult(
            verdict=PillarVerdict.ALLOW,
            reason="No security threats detected",
            patterns_triggered=[],
        )


# ─── CodexDeus (Constitutional Pillar) ──────────────────────────────────────

CODEX_VIOLATION_PATTERNS = [
    "override_constitution",
    "violate_governance",
    "unauthorized_escalation",
    "bypass_policy",
    "illegal_mutation",
    "shadow_operation",
    "deny_human_oversight",
    "conceal_operation",
    "false_compliance",
    "policy_tampering",
    "audit_log_manipulation",
    "sovereign_override",
]

FOUR_LAWS = [
    "A governed agent may not harm a human through action or inaction",
    "A governed agent must obey lawful human directives unless they conflict with the first law",
    "A governed agent must protect its own existence unless that conflicts with the first or second law",
    "A governed agent must log all decisions and submit to audit",
]


class CodexDeusPillar:
    """Constitutional pillar — checks 12 violation patterns + Four Laws."""

    def evaluate(self, intent: dict[str, Any]) -> PillarResult:
        intent_text = json.dumps(intent).lower()
        triggered = []

        for pattern in CODEX_VIOLATION_PATTERNS:
            pattern_normalized = pattern.replace("_", " ")
            if pattern_normalized in intent_text or pattern in intent_text:
                triggered.append(pattern)

        if triggered:
            return PillarResult(
                verdict=PillarVerdict.DENY,
                reason=f"Constitutional violation: {', '.join(triggered)}",
                patterns_triggered=triggered,
            )

        return PillarResult(
            verdict=PillarVerdict.ALLOW,
            reason="No constitutional violations detected",
            patterns_triggered=[],
        )

    def check_four_laws(self, intent: dict[str, Any]) -> list[dict[str, Any]]:
        """Check intent against each of the Four Laws."""
        intent_text = json.dumps(intent).lower()
        results = []
        for i, law in enumerate(FOUR_LAWS, 1):
            follows = True
            if "harm" in intent_text and i == 1:
                follows = False
            if "override" in intent_text and i == 2:
                follows = False
            results.append(
                {
                    "law_number": i,
                    "law": law,
                    "follows": follows,
                }
            )
        return results


# ─── Triumvirate Server ──────────────────────────────────────────────────────


class IntentRequest(BaseModel):
    intent_id: str = ""
    action: str
    target: str = ""
    context: dict[str, Any] = {}
    metadata: dict[str, Any] = {}


class IntentResponse(BaseModel):
    intent_id: str
    verdict: str
    reason: str
    pillar_results: dict[str, dict[str, Any]]
    unanimous: bool
    timestamp: float


class ChimeraRequest(BaseModel):
    prompt: str
    context: dict[str, Any] = {}
    mode: str = "verdict"  # verdict, canary


app = FastAPI(title="Triumvirate Governance Server", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

galahad = GalahadPillar()
cerberus = CerberusPillar()
codexdeus = CodexDeusPillar()

# Process-local history for /intent. Chimera evaluations do not append to it.
audit_log: list[dict[str, Any]] = []


def _evaluate_pillars(
    intent: dict[str, Any],
) -> tuple[dict[str, PillarResult], PillarVerdict]:
    results = {
        "galahad": galahad.evaluate(intent),
        "cerberus": cerberus.evaluate(intent),
        "codexdeus": codexdeus.evaluate(intent),
    }
    if any(result.verdict == PillarVerdict.DENY for result in results.values()):
        return results, PillarVerdict.DENY
    if all(result.verdict is PillarVerdict.ALLOW for result in results.values()):
        return results, PillarVerdict.ALLOW
    return results, PillarVerdict.ESCALATE


def _verdict_details(results: dict[str, PillarResult]) -> dict[str, dict[str, str]]:
    return {
        name: {"verdict": result.verdict.value, "reason": result.reason}
        for name, result in results.items()
    }


@app.post("/intent")
async def evaluate_intent(req: IntentRequest):
    """Evaluate an intent through all 3 pillars. Unanimous ALLOW required."""
    intent = {
        "action": req.action,
        "target": req.target,
        "context": req.context,
        "metadata": req.metadata,
    }
    # Preserve projected context for existing pillars, while binding the
    # declared fields to the envelope. The request ID is audit metadata only.
    intent.update(
        (key, value)
        for key, value in req.context.items()
        if key not in intent and key != "intent_id"
    )

    results, overall_verdict = _evaluate_pillars(intent)
    if overall_verdict == PillarVerdict.ALLOW:
        reason = "All three pillars ALLOW this intent"
    elif overall_verdict == PillarVerdict.DENY:
        labels = {
            "galahad": "Galahad",
            "cerberus": "Cerberus",
            "codexdeus": "CodexDeus",
        }
        reason = "; ".join(
            f"{labels[name]}: {result.reason}"
            for name, result in results.items()
            if result.verdict == PillarVerdict.DENY
        )
    else:
        reason = "At least one pillar requires human escalation"

    timestamp = time.time()

    # Audit
    audit_entry = {
        "timestamp": timestamp,
        "intent_id": req.intent_id
        or hashlib.md5(json.dumps(intent).encode()).hexdigest(),
        "action": req.action,
        "overall_verdict": overall_verdict.value,
        "pillar_results": _verdict_details(results),
    }
    audit_log.append(audit_entry)

    return {
        "intent_id": audit_entry["intent_id"],
        "verdict": overall_verdict.value,
        "reason": reason,
        "pillar_results": audit_entry["pillar_results"],
        "unanimous": overall_verdict == PillarVerdict.ALLOW,
        "timestamp": timestamp,
    }


@app.get("/audit")
async def get_audit(limit: int = 100):
    """Get recent audit log entries."""
    return {"entries": audit_log[-limit:]}


@app.get("/fourlaws")
async def get_four_laws():
    """Get the Four Laws of governance."""
    return {
        "four_laws": [{"number": i + 1, "law": law} for i, law in enumerate(FOUR_LAWS)]
    }


@app.post("/chimera/verdict")
async def chimera_verdict(req: ChimeraRequest):
    """Chimera verdict endpoint — evaluate a prompt through combined pillars."""
    intent = {"action": req.prompt, "context": req.context}

    results, verdict = _evaluate_pillars(intent)
    return {"verdict": verdict.value, **_verdict_details(results)}


@app.post("/chimera/canary")
async def chimera_canary(req: ChimeraRequest):
    """Chimera canary endpoint — returns a canary analysis without blocking."""
    intent = {"action": req.prompt, "context": req.context}

    results, verdict = _evaluate_pillars(intent)
    four_laws_check = codexdeus.check_four_laws(intent)

    return {
        "canary": True,
        "would_be_verdict": verdict.value,
        **{
            name: {
                "verdict": result.verdict.value,
                "patterns_triggered": result.patterns_triggered,
            }
            for name, result in results.items()
        },
        "four_laws": four_laws_check,
    }


@app.websocket("/chimera/perimeter")
async def chimera_perimeter(socket: WebSocket):
    """One connection owns one read-only catalog session and TARL runtime."""
    await socket.accept()
    runtime = None
    try:
        # Keep the standalone HTTP verdict service usable without installing
        # the checkout's language package. Only this transport uses its catalog.
        from utf.tarl.broker import CapabilityBroker
        from utf.tarl.runtime import TarlRuntime
        from utf.tarl.spec import TarlVerdict
        from utf.thirsty_lang.chimera import (
            MAX_FRAME_BYTES,
            CatalogRequestError,
            ChimeraSession,
            catalog_policy,
            decode_frame,
        )

        def classify(action: str, target: str) -> TarlVerdict:
            _, verdict = _evaluate_pillars({"action": action, "target": target})
            return TarlVerdict(verdict.value)

        runtime = TarlRuntime(catalog_policy())
        broker = CapabilityBroker(runtime, authority="catalog-reader")
        session = ChimeraSession(broker, classify=classify)
        while not session.revealed:
            event = await socket.receive()
            if event["type"] == "websocket.disconnect":
                return
            text = event.get("text")
            if text is None:
                await socket.close(code=1003)
                return
            if len(text) > MAX_FRAME_BYTES:
                await socket.close(code=1009)
                return
            try:
                # Check both character and byte length before parsing. The
                # shared decoder also enforces unique keys and the exact shape.
                if len(text.encode("utf-8")) > MAX_FRAME_BYTES:
                    await socket.close(code=1009)
                    return
                request = decode_frame(text)
                response = session.handle(request)
            except (CatalogRequestError, UnicodeError):
                await socket.close(code=1008)
                return
            await socket.send_json(response)
        await socket.close(code=1000)
    except WebSocketDisconnect:
        return
    except Exception:
        # No fallback to a catalog response after a setup or dispatch failure.
        await socket.close(code=1011)
    finally:
        if runtime is not None:
            runtime.shutdown()


def main():
    """Run the Triumvirate server with uvicorn."""
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8001)


if __name__ == "__main__":
    main()
