"""Salary-cap rules from the 2023 CBA, with the league's 2026-27 figures.

Covers what a front office checks before a trade or signing: where a payroll sits
against the cap, tax line and aprons; the estimated tax bill; whether a trade's salaries
match; and which exception a free agent could be signed with.

Simplifications, stated so the numbers are not over-read:
  * Payroll counts live contracts plus dead money, as listed by Basketball-Reference.
    Cap holds, incentives and trade kickers are not included.
  * Trade matching treats each team's side as one package (aggregated salaries) and
    ignores traded-player exceptions and cash.
  * Exceptions are assumed unused this season; a team may already have spent its MLE.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

# Official 2026-27 figures (NBA release, June 30 2026).
SEASON = 2027
CAP = 164_961_000
TAX = 200_428_000
FIRST_APRON = 209_015_000
SECOND_APRON = 221_686_000
MIN_TEAM_SALARY = 148_465_000
NT_MLE = 15_044_000        # non-taxpayer mid-level
TAX_MLE = 6_064_000        # taxpayer mid-level
ROOM_MLE = 9_366_000       # mid-level for a team that used cap room
REGULAR_SEASON = (date(2026, 10, 20), date(2027, 4, 11))   # salaries and trades pro-rate over these days

# CBA base amounts (2023-24) that rise with the cap each season.
_BASE_CAP = 136_021_000
_GROWTH = CAP / _BASE_CAP
TIER_1 = round(7_500_000 * _GROWTH)    # up to here: 200% + $250K
TIER_2 = round(29_000_000 * _GROWTH)   # up to here: outgoing + TIER_1; above: 125% + $250K
TAX_BRACKET = round(5_000_000 * _GROWTH)
MATCH_CUSHION = 250_000
ROOM_CUSHION = 100_000
TAX_RATES = (1.50, 1.75, 2.50, 3.25)   # non-repeater, per $1 over the line, by bracket; +$0.50 each bracket after
ROSTER_MAX = 15
ROSTER_MIN = 14

LEVELS = [("Salary cap", CAP), ("Tax line", TAX), ("First apron", FIRST_APRON), ("Second apron", SECOND_APRON)]


def tier(payroll: float) -> str:
    """The highest threshold a payroll is at or above."""
    if payroll >= SECOND_APRON:
        return "above the second apron"
    if payroll >= FIRST_APRON:
        return "above the first apron"
    if payroll >= TAX:
        return "in the luxury tax"
    if payroll >= CAP:
        return "over the cap"
    return "under the cap"


def tax_bill(payroll: float) -> float:
    """Estimated luxury tax at non-repeater rates (repeat taxpayers pay $1 more per bracket)."""
    over, bill, k = payroll - TAX, 0.0, 0
    while over > 0:
        rate = TAX_RATES[k] if k < len(TAX_RATES) else TAX_RATES[-1] + 0.5 * (k - len(TAX_RATES) + 1)
        bill += min(over, TAX_BRACKET) * rate
        over -= TAX_BRACKET
        k += 1
    return bill


def max_incoming(outgoing: float, payroll_after: float) -> float:
    """Most salary a team over the cap may take back for ``outgoing`` (Article VII, Section 6)."""
    if payroll_after >= FIRST_APRON:
        return outgoing
    if outgoing <= TIER_1:
        return 2 * outgoing + MATCH_CUSHION
    if outgoing <= TIER_2:
        return outgoing + TIER_1
    return 1.25 * outgoing + MATCH_CUSHION


@dataclass
class Check:
    rule: str
    ok: bool
    detail: str

    def as_dict(self) -> dict:
        return {"rule": self.rule, "ok": self.ok, "detail": self.detail}


@dataclass
class TradeSide:
    """One team's view of a trade: what it sends, what it gets, and the result."""
    team: str
    payroll_before: float
    outgoing: list[float]
    incoming: list[float]
    roster_before: int
    checks: list[Check] = field(default_factory=list)

    @property
    def payroll_after(self) -> float:
        return self.payroll_before - sum(self.outgoing) + sum(self.incoming)

    @property
    def legal(self) -> bool:
        return all(c.ok for c in self.checks)

    def summary(self) -> dict:
        return {"team": self.team, "payroll_before": self.payroll_before, "payroll_after": self.payroll_after,
                "tier_before": tier(self.payroll_before), "tier_after": tier(self.payroll_after),
                "tax_before": tax_bill(self.payroll_before), "tax_after": tax_bill(self.payroll_after),
                "outgoing": sum(self.outgoing), "incoming": sum(self.incoming),
                "roster_after": self.roster_before - len(self.outgoing) + len(self.incoming),
                "legal": self.legal, "checks": [c.as_dict() for c in self.checks]}


def _m(x: float) -> str:
    return f"${x / 1e6:,.1f}M"


def check_side(side: TradeSide) -> TradeSide:
    out, inc, after = sum(side.outgoing), sum(side.incoming), side.payroll_after
    if inc <= out:
        side.checks.append(Check("Salary matching", True, f"Takes back {_m(inc)} for {_m(out)} sent out."))
    elif after <= CAP + ROOM_CUSHION:
        side.checks.append(Check("Salary matching", True,
                                 f"Stays under the cap ({_m(after)}), so the extra {_m(inc - out)} fits in cap room."))
    else:
        limit = max_incoming(out, after)
        rule = "100% (first apron or above after the trade)" if after >= FIRST_APRON else "the tiered matching rule"
        side.checks.append(Check("Salary matching", inc <= limit,
                                 f"Can take back up to {_m(limit)} for {_m(out)} under {rule}; "
                                 f"this trade brings in {_m(inc)}."))
    if after >= SECOND_APRON and len(side.outgoing) > 1 and inc > max(side.outgoing):
        side.checks.append(Check("Second apron", False,
                                 f"Above the second apron after the trade ({_m(after)}), salaries cannot be combined "
                                 "to bring back a bigger one."))
    roster = side.roster_before - len(side.outgoing) + len(side.incoming)
    if roster > ROSTER_MAX:
        side.checks.append(Check("Roster size", False,
                                 f"{roster} standard contracts after the trade; the limit is {ROSTER_MAX}, "
                                 f"so {roster - ROSTER_MAX} must be waived first."))
    elif roster < ROSTER_MIN:
        side.checks.append(Check("Roster size", True,
                                 f"{roster} standard contracts after the trade; a spot must be filled within two weeks."))
    return side


def signing_paths(payroll: float, salary: float) -> list[dict]:
    """How a team at ``payroll`` could sign a free agent asking ``salary``, best option first."""
    room = CAP - payroll
    paths = []
    if room > 0:
        paths.append({"path": "Cap room", "limit": room, "fits": salary <= room,
                      "detail": f"{_m(room)} of room under the cap."})
        paths.append({"path": "Room mid-level", "limit": ROOM_MLE, "fits": salary <= ROOM_MLE,
                      "detail": "Available after the room is used."})
    elif payroll + min(salary, NT_MLE) < FIRST_APRON:
        paths.append({"path": "Non-taxpayer mid-level", "limit": NT_MLE, "fits": salary <= NT_MLE,
                      "detail": "Using it hard-caps the team at the first apron."})
    elif payroll + min(salary, TAX_MLE) < SECOND_APRON:
        paths.append({"path": "Taxpayer mid-level", "limit": TAX_MLE, "fits": salary <= TAX_MLE,
                      "detail": "Using it hard-caps the team at the second apron."})
    paths.append({"path": "Minimum contract", "limit": None, "fits": True,
                  "detail": "Always available, at the minimum for his years of service."})
    return paths
