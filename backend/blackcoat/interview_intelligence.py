"""Deterministic adaptive interview questions.

Papa's staff do not read a fixed questionnaire aloud. They first understand the
notice, then ask about its allegations, the gaps in the record and the answers
the client has already given.

This module turns those signals into additional questions with a written rule
and a written reason. Every rule is data, every rule is tested, and no rule
concludes anything: a question is a request for information. The external-model
provider stays disabled, so no client information leaves the machine.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

RULES_PATH = (
    Path(__file__).resolve().parents[2] / "data" / "professional" / "interview_adaptive_rules.json"
)
ALLOWED_CONDITIONS = {
    "regime",
    "min_allegations",
    "max_allegations",
    "provision_contains",
    "min_amount",
    "min_missing_documents",
    "min_contradictions",
    "kind_absent",
    "max_documents",
    "checklist_not_done",
}
ALLOWED_ORIGINS = {"baseline", "adaptive_rule", "advocate"}


class RuleError(ValueError):
    """An adaptive rule is incomplete or unsafe."""


@dataclass(frozen=True)
class Suggestion:
    rule_id: str
    code: str
    category: str
    prompt: str
    rationale: str
    origin: str = "adaptive_rule"
    statutory_pointer: str | None = None


@dataclass(frozen=True)
class InterviewContext:
    regime: str
    allegation_count: int
    provisions: tuple[str, ...]
    max_amount: float
    missing_documents: int
    contradictions: int
    statement_kinds: frozenset[str]
    document_count: int
    checklist_done: frozenset[str]
    asked_codes: frozenset[str]


def _matches(when: dict[str, Any], context: InterviewContext) -> list[str]:
    """Return the signals that fired. An empty list means the rule does not apply."""
    fired: list[str] = []
    for key, value in when.items():
        if key == "regime":
            if context.regime != value:
                return []
            fired.append(f"regime={value}")
        elif key == "min_allegations":
            if context.allegation_count < int(value):
                return []
            fired.append(f"{context.allegation_count} allegations")
        elif key == "max_allegations":
            if context.allegation_count > int(value):
                return []
            fired.append(f"only {context.allegation_count} allegations recorded")
        elif key == "provision_contains":
            needle = str(value).lower()
            if not any(needle in provision.lower() for provision in context.provisions):
                return []
            fired.append(f"provision mentions {value}")
        elif key == "min_amount":
            if context.max_amount < float(value):
                return []
            fired.append(f"amount at least {value}")
        elif key == "min_missing_documents":
            if context.missing_documents < int(value):
                return []
            fired.append(f"{context.missing_documents} missing documents recorded")
        elif key == "min_contradictions":
            if context.contradictions < int(value):
                return []
            fired.append(f"{context.contradictions} contradictions recorded")
        elif key == "kind_absent":
            if str(value) in context.statement_kinds:
                return []
            fired.append(f"no {value} recorded")
        elif key == "max_documents":
            if context.document_count > int(value):
                return []
            fired.append(f"only {context.document_count} documents on file")
        elif key == "checklist_not_done":
            if str(value) in context.checklist_done:
                return []
            fired.append(f"investigation step {value} is not done")
        else:
            raise RuleError(f"unknown condition {key!r}")
    return fired


@lru_cache(maxsize=2)
def _load_rules(_mtime_ns: int, _size: int) -> tuple[str, tuple[dict[str, Any], ...]]:
    payload = json.loads(RULES_PATH.read_text(encoding="utf-8"))
    if payload.get("authority") != "professional_experience":
        raise RuleError("adaptive questions must declare professional_experience authority")
    if not payload.get("version"):
        raise RuleError("adaptive question rules are missing a version")
    rules: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in payload.get("rules") or []:
        for field in ("id", "code", "category", "prompt", "rationale"):
            if not raw.get(field):
                raise RuleError(f"adaptive rule is missing {field}")
        if raw["id"] in seen:
            raise RuleError(f"adaptive rule {raw['id']!r} is duplicated")
        seen.add(raw["id"])
        when = raw.get("when") or {}
        if not when:
            raise RuleError(f"adaptive rule {raw['id']!r} has no condition")
        unknown = set(when) - ALLOWED_CONDITIONS
        if unknown:
            raise RuleError(
                f"adaptive rule {raw['id']!r} uses unknown conditions {sorted(unknown)}"
            )
        rules.append(raw)
    if not rules:
        raise RuleError("adaptive question rules are empty")
    return str(payload["version"]), tuple(rules)


def rules_version() -> str:
    """The version written in the rules file, never a constant in code."""
    stat = RULES_PATH.stat()
    version, _ = _load_rules(stat.st_mtime_ns, stat.st_size)
    return version


def rule_snapshot() -> tuple[str, tuple[dict[str, Any], ...]]:
    stat = RULES_PATH.stat()
    return _load_rules(stat.st_mtime_ns, stat.st_size)


def known_rule_codes() -> set[str]:
    _, rules = rule_snapshot()
    return {rule["code"] for rule in rules}


def suggest_questions(context: InterviewContext) -> list[Suggestion]:
    """Select additional questions for this session, in file order."""
    _, rules = rule_snapshot()
    suggestions: list[Suggestion] = []
    for rule in rules:
        if rule["code"] in context.asked_codes:
            continue
        fired = _matches(rule["when"], context)
        if not fired:
            continue
        suggestions.append(
            Suggestion(
                rule_id=rule["id"],
                code=rule["code"],
                category=rule.get("category", "follow_up"),
                prompt=rule["prompt"],
                rationale=f"{rule['rationale']} Signal: {', '.join(fired)}.",
                origin="adaptive_rule",
                statutory_pointer=rule.get("statutory_pointer"),
            )
        )
    return suggestions


def external_provider_status() -> dict[str, str | bool]:
    """The future NVIDIA NIM provider stays closed until it is enabled deliberately."""
    return {
        "provider": "nim_assisted",
        "enabled": False,
        "reason": (
            "External inference is not active. Client information is not transmitted. "
            "A deterministic rule set answers the same questions today."
        ),
    }
