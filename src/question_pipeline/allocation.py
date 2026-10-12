"""The target allocation of the question set, and how far a set is from it.

The capstone guide's matrix (tab Question taxonomy, "Which domains get which types") gives each
domain x type cell as a share of all questions: types 50% judgmental, 35% quant, 15% QA; cells
marked 0% get no questions. ``TARGETS`` is that matrix as counts of a set of ``TOTAL`` questions.
QA questions are on hold, so ``allocation_gaps`` compares judgmental and quant only unless asked.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

from worldreset.questions import Question

TOTAL = 1000
# Share of all questions, in percent, per domain: (judgmental, quant, QA). Rows sum to the
# domain's share; columns to 50 / 35 / 15. Society, culture & sports splits into sports 4% and
# culture 2%.
SHARES = {
    "Macro & monetary": (4, 5, 3),
    "Finance & crypto": (4, 4, 0),
    "Companies": (6, 1, 1),
    "Energy & commodities": (1, 2.5, 0.5),
    "Politics & elections": (9, 5, 4),
    "Law & regulation": (3.5, 0, 0.5),
    "Geopolitics & conflict": (7, 5, 2),
    "Health": (3.5, 3.5, 1),
    "Weather & climate": (2, 6, 0),
    "Science, tech & AI": (4, 3, 3),
    "Society, culture & sports": (6, 0, 0),
}
TYPES = ("judgmental", "quant", "qa")
TARGETS = {(domain, kind): round(share * TOTAL / 100)
           for domain, shares in SHARES.items() for kind, share in zip(TYPES, shares, strict=True)}


def allocation_gaps(questions: Iterable[Question], *, types: tuple[str, ...] = ("judgmental", "quant"),
                    total: int = TOTAL) -> dict[tuple[str, str], int]:
    """Per (domain, type) cell of ``types``: the questions still missing (positive) or over the
    target (negative) for a set of ``total`` questions. Cells at target are left out."""
    have = Counter((question.domain, question.type) for question in questions)
    gaps = {}
    for (domain, kind), target in TARGETS.items():
        if kind not in types:
            continue
        wanted = round(target * total / TOTAL)
        if have[(domain, kind)] != wanted:
            gaps[(domain, kind)] = wanted - have[(domain, kind)]
    return gaps
