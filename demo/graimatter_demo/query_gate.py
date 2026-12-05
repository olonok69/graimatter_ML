"""Model query control (TECH 16).

The model stays behind an interface that counts submitted rows and stops once a
budget is spent. Attribute inference needs one query per candidate value, so a
small budget blocks that sweep while still allowing a normal single-patient query.
This is an in-process sketch of the idea, not a secured web service.

Used in Demo guide §1.8 (blocks the attribute sweep) and §3.2 (only slows extraction),
in docs/guide/Demo_Guide_EN.md.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


# The error raised when a request would go over the budget; its message says how many rows were asked for.
class QueryBudgetExceeded(Exception):
    def __init__(self, used: int, requested: int, budget: int):
        self.used = used
        self.requested = requested
        self.budget = budget
        super().__init__(
            f"Query refused: request has {requested} rows, {used} already used, budget is {budget}."
        )


@dataclass
# A wrapper around a model: same predict_proba() call, but it counts rows and keeps a log.
# model: the model behind the gate; budget: total rows allowed; user: who is asking;
# used: rows answered so far; log: one entry per request, allowed or not.
class QueryGate:
    model: object
    budget: int
    user: str
    used: int = 0
    log: list[dict] = field(default_factory=list)

    def predict_proba(self, features: np.ndarray, purpose: str = "unspecified") -> np.ndarray:
        # Make sure a single row is treated as a table of 1 row, then count how many rows this request carries.
        features = np.atleast_2d(features)
        requested = int(len(features))
        # Count rows, not calls: one call can carry the whole 20-row sweep.
        allowed = self.used + requested <= self.budget
        # Log every request before deciding, so refused requests are on record too.
        self.log.append(
            {
                "user": self.user,
                "purpose": purpose,
                "rows": requested,
                "allowed": allowed,
            }
        )
        # Over budget: refuse the whole request (nothing is answered and nothing is added to "used").
        if not allowed:
            raise QueryBudgetExceeded(self.used, requested, self.budget)
        # Within budget: add the rows to the total and pass the request to the real model.
        self.used += requested
        return self.model.predict_proba(features)
