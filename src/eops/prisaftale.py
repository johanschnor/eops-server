"""The company's electricity contract. Not every factory pays the hourly spot price:
  { type: "spot", tillaeg_kr_pr_kwh }        spot price plus the supplier's markup (default, markup 0)
  { type: "fast", kr_pr_kwh, andel_fast? }   a fixed price; andel_fast (0–1, default 1) is the share of the consumption
                                             on the fixed price, the rest at spot (a part-hedged contract)
The grid tariff is paid on top in every case and still varies by hour, so a plan on a fixed price still moves load out
of the expensive peak hours. The CO₂ per hour does not depend on the contract; only the money changes."""
from __future__ import annotations

from ._js import jsround


def _r3(x):
    return jsround(x * 1000) / 1000


class PrisaftaleFejl(ValueError):
    code = "ugyldig_prisaftale"


def anvend_prisaftale(real: dict, aftale) -> dict:
    """The factory with each hour's price from the contract (mutates and returns it; real["energi"]["prisaftale"])."""
    if not aftale:
        return real
    typ = "fast" if aftale.get("type") == "fast" else "spot"
    try:
        markup = float(aftale.get("tillaeg_kr_pr_kwh") or 0)
    except (TypeError, ValueError):
        markup = 0
    if typ == "fast":
        try:
            kr = float(aftale.get("kr_pr_kwh"))
        except (TypeError, ValueError):
            kr = float("nan")
        if not kr >= 0:
            raise PrisaftaleFejl("En fastprisaftale skal have kr_pr_kwh (kr. pr. kWh uden nettarif).")
        andel = min(1, max(0, aftale.get("andel_fast", 1) if aftale.get("andel_fast") is not None else 1))
        for h in real["hours"]:
            spot = h["spot"] if h.get("spot") is not None else h["price"] - (h.get("tariff") or 0)
            h["price"] = _r3(andel * kr + (1 - andel) * (spot + markup) + (h.get("tariff") or 0))
        pct = jsround(andel * 100)
        info = {"type": typ, "kr_pr_kwh": kr, "andel_fast_pct": pct,
                "note": "Fast elpris: at flytte produktionen ændrer ikke elregningen ud over nettariffen. Gevinsten er nettarif (spidslast kl. 17–21) og CO₂ (Scope 2)."
                if andel == 1 else f"{pct} % af forbruget er på fast pris, resten på spotpris. Kun den del og nettariffen giver kroner ved at flytte."}
    else:
        if markup:
            for h in real["hours"]:
                h["price"] = _r3(h["price"] + markup)
        info = {"type": typ, "tillaeg_kr_pr_kwh": markup, "note": "Spotpris time for time plus leverandørens tillæg og nettarif."}
    real["energi"] = {**(real.get("energi") or {}), "prisaftale": info}
    return real
