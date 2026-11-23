"""Wall-clock budgets for checks: every finding ends as counterexample, valid, or timeout.

    with budget(30):          # seconds for this finding
        ...                   # path exploration and solver calls consult the deadline

`check()` raises `Timeout` once the budget is spent; `ms_left()` caps each z3 query so a
single hard query cannot overrun the budget either.
"""
from __future__ import annotations

import time
from contextlib import contextmanager

NO_LIMIT_MS = 4294967295   # z3's "no timeout"

_deadline: float | None = None


class Timeout(Exception):
    """The current budget is exhausted (or the solver could not decide in time)."""


@contextmanager
def budget(seconds: float | None):
    global _deadline
    saved = _deadline
    _deadline = None if seconds is None else time.monotonic() + seconds
    if saved is not None and (_deadline is None or saved < _deadline):
        _deadline = saved   # an enclosing budget is never extended
    try:
        yield
    finally:
        _deadline = saved


@contextmanager
def fresh(seconds: float):
    """A separate budget that ignores any enclosing one (restored afterwards): for work whose
    result is cached and must not depend on how much of the caller's budget is left."""
    global _deadline
    saved = _deadline
    _deadline = time.monotonic() + seconds
    try:
        yield
    finally:
        _deadline = saved


def check():
    if _deadline is not None and time.monotonic() > _deadline:
        raise Timeout()


def ms_left(cap_ms: int | None = None) -> int:
    if _deadline is None:
        return cap_ms if cap_ms is not None else NO_LIMIT_MS
    left = max(1, int((_deadline - time.monotonic()) * 1000))
    return left if cap_ms is None else min(left, cap_ms)


def expired() -> bool:
    return _deadline is not None and time.monotonic() > _deadline
