import difflib
import re
from dataclasses import dataclass

_ENTITY_WORDS = ["株式会社", "有限会社", "合同会社", "（株）", "(株)", "（有）", "(有)"]
_WHITESPACE = re.compile(r"\s+")


def _normalize_name(name: str) -> str:
    normalized = name
    for word in _ENTITY_WORDS:
        normalized = normalized.replace(word, "")
    normalized = _WHITESPACE.sub("", normalized)
    return normalized.strip()


def _name_score(candidate: str, target: str) -> float:
    c, t = _normalize_name(candidate), _normalize_name(target)
    if not c or not t:
        return 0.0
    if c == t:
        return 1.0
    if c in t or t in c:
        return 0.9
    return difflib.SequenceMatcher(None, c, t).ratio()


@dataclass
class MatchResult:
    partner_code: str | None
    partner_name: str | None
    score: float
    method: str
    conflict_note: str | None = None


def match_partner(
    printed_name: str, registration_no: str | None, partners: list[dict]
) -> MatchResult:
    reg_match = None
    if registration_no:
        reg_match = next((p for p in partners if p["registration_no"] == registration_no), None)

    best_name_match = None
    best_name_score = 0.0
    for p in partners:
        candidates = [p["name"], *p.get("aliases", [])]
        score = max(_name_score(printed_name, c) for c in candidates)
        if score > best_name_score:
            best_name_score = score
            best_name_match = p

    if reg_match is not None:
        conflict = None
        if best_name_match is not None and best_name_match["partner_code"] != reg_match["partner_code"] and best_name_score >= 0.6:
            conflict = (
                f"printed tax registration number matches {reg_match['name']} "
                f"({reg_match['partner_code']}), but printed name best matches "
                f"{best_name_match['name']} ({best_name_match['partner_code']}) - "
                f"trusting the registration number as the stronger key"
            )
        return MatchResult(
            partner_code=reg_match["partner_code"],
            partner_name=reg_match["name"],
            score=1.0,
            method="registration_no",
            conflict_note=conflict,
        )

    if best_name_match is not None:
        return MatchResult(
            partner_code=best_name_match["partner_code"],
            partner_name=best_name_match["name"],
            score=best_name_score,
            method="name",
        )

    return MatchResult(partner_code=None, partner_name=None, score=0.0, method="none")
