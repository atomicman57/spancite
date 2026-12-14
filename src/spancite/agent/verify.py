import html
from collections.abc import Callable
from dataclasses import dataclass

from spancite.agent.ledger import EvidenceLedger
from spancite.agent.report import Report
from spancite.tools.models import Evidence


def normalized(text: str) -> str:
    return " ".join(html.unescape(text).casefold().split())


@dataclass(frozen=True, slots=True)
class Verification:
    report: Report
    errors: tuple[str, ...]
    checked: int
    invalid: int

    @property
    def valid_rate(self) -> float:
        return 1.0 if self.checked == 0 else 1 - self.invalid / self.checked


def verify(
    report: Report,
    ledger: EvidenceLedger,
    resolve: Callable[[str], Evidence | None],
    start: int,
    end: int,
    slack_ns: int = 0,
    min_quote_length: int = 12,
) -> Verification:
    clean = report.model_copy(deep=True)
    errors: list[str] = []
    checked = invalid = 0
    for hi, hypothesis in enumerate(clean.hypotheses):
        retained = []
        structured = False
        for ci, claim in enumerate(hypothesis.claims):
            bad = False
            claim_structured = False
            for ref in claim.evidence:
                checked += 1
                item = ledger.items.get(ref.ref)
                current = resolve(ref.ref) if item is not None else None
                reason = ""
                if item is None:
                    reason = "not retrieved this run"
                elif current is None:
                    reason = "does not exist"
                elif not start - slack_ns <= current.ts_ns <= end + slack_ns:
                    reason = "outside incident window"
                elif (
                    (
                        len(normalized(claim.quote)) < min_quote_length
                        and not (
                            normalized(claim.quote)
                            == normalized(item.text)
                            == normalized(current.text)
                            and bool(normalized(claim.quote))
                            and item.origin == current.origin == "structured"
                        )
                    )
                    or normalized(claim.quote) not in normalized(item.text)
                    or normalized(claim.quote) not in normalized(current.text)
                ):
                    reason = "quote mismatch"
                if not reason and current is not None:
                    claim_structured = claim_structured or current.origin == "structured"
                if reason:
                    bad = True
                    invalid += 1
                    errors.append(f"hypothesis {hi} claim {ci} {ref.ref}: {reason}")
            if not bad:
                retained.append(claim)
                structured = structured or claim_structured
        hypothesis.claims = retained
        if hypothesis.verdict == "supported" and not structured:
            hypothesis.verdict = "inconclusive"
    if errors:
        clean.status = "partial"
    return Verification(clean, tuple(errors), checked, invalid)
