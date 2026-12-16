"""Which processes are heavy and which are mild, and how far each can be moved. A factory that runs all its staffed
hours anyway saves by placing the heavy processes in the green and cheap hours and the mild ones in the dirty and
expensive hours. This report gives the planner the figures for that:
  kw_i_drift        power while the process runs: units per hour × kWh per unit + the line's base load
  kategori          tung (≥ 50 % of the heaviest process), mellem (≥ 15 %) or mild
  værdi_pr_time     what one hour of running is worth moving from the worst to the best staffed hours of the horizon
                    (the 10 % dearest/dirtiest against the 10 % cheapest/cleanest): money and kg CO₂
  rykbar            how far it can be moved: days of stock above the safety stock
  andel_af_kwh      the process's share of the plan's electricity (with a plan)
"""
from __future__ import annotations

import math
import re

from ._js import jsround, roundn


def _quantile(xs, q):
    s = sorted(xs)
    return s[min(len(s) - 1, math.floor(q * len(s)))] if s else 0


def _og(xs):
    return f"{', '.join(xs[:-1])} og {xs[-1]}" if len(xs) > 1 else (xs[0] if xs else "")


def procesprofil(factory: dict, runs=None) -> dict:
    """The process profile of a factory (with real energy), optionally with a plan (runs) to show the shares."""
    hours, lines, products = factory["hours"], factory["lines"], factory["products"]
    line = {l["id"]: l for l in lines}
    staffed = [h for h in hours if h.get("staffed")]
    pool = staffed or hours

    def spread(k):
        return _quantile([h[k] for h in pool], 0.9) - _quantile([h[k] for h in pool], 0.1)

    d_price, d_co2 = spread("price"), spread("co2")
    days = max(h["day"] for h in hours) + 1
    groups: dict = {}
    for p in products:
        key = p.get("basisvare") if p.get("basisvare") is not None else p["number"]
        g = groups.get(key) or {"key": key, "name": re.sub(r"^\S+\s", "", p["name"], count=1) if p.get("basisvare") else p["name"], "line": p["line"], "p": p, "jobs": []}
        if p.get("basisvare"):
            g["jobs"].append(p)
        groups[key] = g
    kwh_of: dict = {}
    total = 0.0
    if runs is not None:
        prod = {p["number"]: p for p in products}
        for r in runs:
            p, l = prod[r["product"]], line[r["line"]]
            kwh = (r["to"] - r["from"]) * (p["unitsPerHour"] * p["kwhPerUnit"] + l["baseKw"])
            key = p.get("basisvare") if p.get("basisvare") is not None else p["number"]
            kwh_of[key] = kwh_of.get(key, 0) + kwh
            total += kwh
    rows = []
    for g in groups.values():
        p, l = g["p"], line[g["line"]]
        kw = p["unitsPerHour"] * p["kwhPerUnit"] + l["baseKw"]
        if g["jobs"]:
            rykbar = {"type": "ordreproduktion", "note": "Lavet til ordre: kan rykkes inden for ordrens frist og linjens øvrige jobs."}
        else:
            per_day = sum(p.get("demand") or []) / days
            cover = (p["stock"] - (p.get("safetyStock") or 0)) / per_day if per_day > 0 else None
            rykbar = {"type": "lagerproduktion", "lager_over_sikkerhed_dage": None if cover is None else roundn(cover, 1),
                      "vurdering": "ingen efterspørgsel i planen" if cover is None else "meget: flere dages lager" if cover >= 2
                      else "noget: kan rykkes inden for et døgn" if cover >= 0.5 else "lidt: skal køre tæt på leveringen"}
        row = {"proces": g["name"], "vare": g["key"], "linje": g["line"], "linje_navn": l["name"], "kw_i_drift": jsround(kw), "kwh_pr_stk": p["kwhPerUnit"],
               "operatører_pr_time": l["operators"], "værdi_pr_time": {"kr": jsround(kw * d_price), "co2_kg": roundn((kw * d_co2) / 1000, 1)}, "rykbar": rykbar}
        if runs is not None:
            row["driftstimer"] = None
            row["andel_af_kwh_pct"] = jsround((kwh_of.get(g["key"], 0) / total) * 100) if total else 0
        row["_kw"] = kw
        rows.append(row)
    max_kw = max(r["_kw"] for r in rows) if rows else 0
    prod_by = {p["number"]: p for p in products}
    for r in rows:
        r["kategori"] = "tung" if r["_kw"] >= 0.5 * max_kw else "mellem" if r["_kw"] >= 0.15 * max_kw else "mild"
        if runs is not None:
            r["driftstimer"] = sum(x["to"] - x["from"] for x in runs if ((prod_by.get(x["product"]) or {}).get("basisvare") or x["product"]) == r["vare"])
        del r["_kw"]
    rows.sort(key=lambda r: -r["kw_i_drift"])
    heavy = [r for r in rows if r["kategori"] == "tung"]
    milde = _og([r["proces"] for r in rows if r["kategori"] == "mild"])
    tunge = ["{} ({} kW)".format(r["proces"], r["kw_i_drift"]) for r in heavy]
    return {
        "processer": rows,
        "timespænd": {"pris_kr_pr_kwh": roundn(d_price, 3), "co2_g_pr_kwh": jsround(d_co2),
                      "forklaring": f"Forskellen mellem de 10 % dyreste/sorteste og de 10 % billigste/grønneste {'bemandede ' if staffed else ''}timer i horisonten. "
                                    "værdi_pr_time er, hvad én driftstime af processen er værd at flytte fra den ene ende til den anden."},
        "opsummering": (f"{_og(tunge)} {'er de tunge processer' if len(heavy) > 1 else 'er den tunge proces'}. "
                        f"Læg {'dem' if len(heavy) > 1 else 'den'} i de grønne timer, og brug de sorte timer til {milde or 'de lettere processer'}.") if heavy else None,
    }
