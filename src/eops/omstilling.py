"""Changeover time that depends on the order: going from black to white plastic takes longer than from white to black,
and two orders of the same item one after the other need none. fabrik.json:
  "omstilling_timer": { "A": { "D": 3, "B": 1 }, "D": { "A": 1 } }    from A to D takes 3 hours, from D to A 1 hour
A pair not listed takes the item's own changeover time (setupHours)."""
from __future__ import annotations


def vare_af(p):
    if p is None:
        return None
    return p.get("basisvare") if p.get("basisvare") is not None else p.get("number")


def omstilling_timer(fra, til) -> float:
    """Hours of changeover when the line goes from product `fra` (None: nothing before) to `til`."""
    if not fra or not til:
        return 0
    if vare_af(fra) == vare_af(til):
        return 0
    x = (til.get("omstillingFra") or {}).get(vare_af(fra))
    return x if x is not None else (til.get("setupHours") or 0)


def anvend_omstilling(real: dict, tabel) -> dict:
    """Sets product["omstillingFra"] from the fabrik.json table (mutates and returns the factory)."""
    if not tabel or not isinstance(tabel, dict):
        return real
    out = []
    for p in real["products"]:
        fra = {frm: float(to[vare_af(p)]) for frm, to in tabel.items() if frm != vare_af(p) and to and to.get(vare_af(p)) is not None}
        out.append({**p, "omstillingFra": fra} if fra else p)
    real["products"] = out
    return real
