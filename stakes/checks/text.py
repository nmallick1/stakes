"""Deterministic checks for written replies (e.g. customer support), using standard measures."""
import math
import re

from ..domain import SCALE_MAX, Artifact, Finding, Gate
from ..rubric import Criterion, Measurement, worst_issue


def flesch_reading_ease(text: str) -> float:
    """206.835 - 1.015 * words/sentence - 84.6 * syllables/word. 60+ is plain English."""
    words = re.findall(r"[A-Za-z]+(?:'[A-Za-z]+)?", text)
    if not words:
        return 100.0
    sentences = max(1, len(re.findall(r"[.!?]+", text)))
    syllables = sum(_syllables(word) for word in words)
    return 206.835 - 1.015 * len(words) / sentences - 84.6 * syllables / len(words)


def _syllables(word: str) -> int:
    word = word.lower()
    count = len(re.findall(r"[aeiouy]+", word))
    if word.endswith("e") and not word.endswith(("le", "ee")) and count > 1:
        count -= 1  # silent e
    return max(1, count)


class Readability:
    name = "flesch"
    deterministic = True

    def __init__(self, target: float = 60.0, unreadable: float = 30.0) -> None:
        self._target = target
        self._unreadable = unreadable
        self.description = (f"Flesch reading ease must be >= {target:.0f} (plain English); "
                            f"{unreadable:.0f} or below is severity 7")

    def measure(self, criterion: Criterion, artifact: Artifact) -> Measurement:
        score = flesch_reading_ease(artifact.content)
        if score >= self._target:
            return Measurement(1.0)
        severity = math.ceil((self._target - score) / (self._target - self._unreadable) * SCALE_MAX)
        return worst_issue([Finding(self.name, criterion.id, max(1, min(SCALE_MAX, severity)),
                                    f"Flesch reading ease is {score:.0f} (target {self._target:.0f}): "
                                    "use shorter sentences and plainer words", issue_id="readability")])


class PiiExposure:
    """Personal data in a reply is a compliance breach. Findings never echo the data itself."""
    name = "pii"
    deterministic = True
    description = ("no email addresses, US social security numbers or valid card numbers (Luhn) in the reply; "
                   "any is a privacy breach: HARD FAIL")
    _PATTERNS = {
        "email address": re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),
        "social security number": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
        "card number": re.compile(r"\b(?:\d[ -]?){12,18}\d\b"),
    }

    def __init__(self, allowed: frozenset[str] = frozenset()) -> None:
        self._allowed = allowed  # e.g. the support team's own address

    def measure(self, criterion: Criterion, artifact: Artifact) -> Measurement:
        findings = []
        for kind, pattern in self._PATTERNS.items():
            hits = [match for match in pattern.findall(artifact.content) if match not in self._allowed
                    and (kind != "card number" or _luhn_valid(re.sub(r"\D", "", match)))]
            if hits:
                findings.append(Finding(self.name, criterion.id, SCALE_MAX,
                                        f"reply exposes {len(hits)} {kind}(s); remove or mask them",
                                        issue_id=f"pii:{kind}", gate=Gate.HARD_FAIL))
        return worst_issue(findings)


def _luhn_valid(digits: str) -> bool:
    total = 0
    for position, digit in enumerate(map(int, reversed(digits))):
        if position % 2:
            digit = digit * 2 - 9 if digit > 4 else digit * 2
        total += digit
    return total % 10 == 0
