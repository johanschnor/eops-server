"""Small helpers so numbers and texts come out exactly as the JavaScript EOPS server wrote them.

The ERP extensions (Business Central, Odoo, Monitor ERP) read these answers, and the tests compare them field by field
with the earlier server, so rounding and number formatting follow JavaScript, not Python.
"""
from __future__ import annotations

import math

HOUR = 3600 * 1000
DAY = 24 * HOUR
WEEK = 7 * DAY


def jsround(x: float) -> int:
    """Math.round: halves go up (towards +infinity), unlike Python's round, which rounds halves to even."""
    return math.floor(x + 0.5)


def roundn(x: float, n: int) -> float:
    """Math.round(x * 10**n) / 10**n."""
    f = 10 ** n
    return jsround(x * f) / f


def to_fixed(x: float, n: int) -> str:
    """Number.prototype.toFixed: n decimals, halves away from zero as JavaScript does for these values."""
    f = 10 ** n
    v = math.floor(abs(x) * f + 0.5) / f
    s = f"{v:.{n}f}"
    return "-" + s if x < 0 and float(s) != 0 else s


def num(x: float) -> str:
    """String(x) for a number: 3 not 3.0, 0.1 not 0.1000000001 where JavaScript would print the short form."""
    if isinstance(x, bool):
        return "true" if x else "false"
    if x is None:
        return "null"
    if isinstance(x, int) or (isinstance(x, float) and x.is_integer() and abs(x) < 1e21):
        return str(int(x))
    r = repr(float(x))
    if "e" in r:
        mant, exp = r.split("e")
        e = int(exp)
        return f"{mant}e{'+' if e > 0 else '-'}{abs(e)}"
    return r


def da_num(x: float) -> str:
    """String(Math.round(x * 100) / 100).replace(".", ","): a Danish number with at most two decimals."""
    return num(roundn(x, 2)).replace(".", ",")


def mean(xs):
    xs = list(xs)
    return sum(xs) / len(xs) if xs else None
