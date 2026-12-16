"""Evaluates a production plan hour by hour: electricity cost, extra wages, holding cost, CO₂, stock, pallet places and
shortages. Deterministic and without assumptions beyond the data.

A plan is a list of runs { line, product, from, to } (hour indices, to exclusive). When a line switches product, the
first setupHours of the new run produce nothing and use setupKwh. Idle hours use no power. A start (a line going from
idle to running or changing over, also in the first hour) costs the line's startKwh at that hour's price plus startKr.
"""
from __future__ import annotations

import math
import re

from ._js import jsround
from .driftstid import driftstid_brud
from .omstilling import omstilling_timer


def _day_demand(p, day):
    d = p.get("demand") or []
    return d[day] if 0 <= day < len(d) else 0


def evaluate_plan(factory: dict, runs: list, until: int | None = None, per_hour: bool = False) -> dict:
    """until: stop after this many hours (hour index, exclusive). per_hour: also return kWh and units per hour."""
    hours, lines, products = factory["hours"], factory["lines"], factory["products"]
    wages, storage, ship_hour = factory["wages"], factory["storage"], factory.get("shipHour")
    H = len(hours)
    errors: list[str] = []
    product = {p["number"]: p for p in products}
    line = {l["id"]: l for l in lines}

    # What each line does in each hour.
    activity = {l["id"]: [None] * H for l in lines}
    last_product: dict = {}
    for run in sorted(runs, key=lambda r: r["from"]):
        p, l = product.get(run["product"]), line.get(run["line"])
        if not p or not l:
            errors.append(f"Ukendt linje eller vare: {run['line']}/{run['product']}")
            continue
        if p["line"] != l["id"]:
            errors.append(f"{p['name']} kan ikke køres på {l['id']}")
            continue
        if run["from"] < 0 or run["to"] > H or run["from"] >= run["to"]:
            errors.append(f"Kørsel uden for planperioden: {run['line']} {run['from']}–{run['to']}")
            continue
        setup_left = omstilling_timer(last_product.get(l["id"]), p)
        for h in range(run["from"], run["to"]):
            if activity[l["id"]][h]:
                errors.append(f"{l['id']} har to kørsler i samme time ({hours[h]['label']})")
                break
            activity[l["id"]][h] = {"product": p["number"], "setup": setup_left > 0}
            if setup_left > 0:
                setup_left -= 1
        last_product[l["id"]] = p

    premium = wages["timeløn"] * (1 + wages["tillæg_aften_nat_weekend"])
    stock = {p["number"]: p["stock"] for p in products}
    produced = {p["number"]: 0 for p in products}
    min_stock = {p["number"]: p["stock"] for p in products}
    below_safety = {p["number"]: 0 for p in products}
    shortages = []
    job_total = {p["number"]: sum(p.get("demand") or []) for p in products if p.get("basisvare")}
    lots = {p["number"]: ([{"q": p["stock"], "day": 0}] if p["stock"] > 0 else []) for p in products if p.get("holdbarhedDage") is not None}
    expired: dict = {}
    pressed_kwh = 0.0
    kwh = energy_kr = wage_kr = holding_kr = start_kr = co2_kg = 0.0
    extra_hours = peak_pallets = peak_hour = 0
    per_line = {l["id"]: {"kwh": 0, "el_kr": 0, "løn_kr": 0, "opstart_kr": 0, "starter": 0, "timer_i_drift": 0, "ekstra_timer": 0} for l in lines}
    pallets = []
    kwh_by_hour = [0.0] * H if per_hour else None
    kwh_by_line_hour = {l["id"]: [0.0] * H for l in lines} if per_hour else None
    produced_by_hour = {p["number"]: [0] * H for p in products} if per_hour else None

    crew_over = crew_peak = 0
    stop = min(H, until if until is not None else H)
    for h in range(stop):
        hr = hours[h]
        if hr.get("mandskab") is not None:
            need = 0
            for l in lines:
                a = activity[l["id"]][h]
                if a:
                    need += max(l["operators"], 1) if a["setup"] else l["operators"]
            if need > hr["mandskab"] + 1e-9:
                crew_over += 1
            crew_peak = max(crew_peak, need)
        for l in lines:
            a = activity[l["id"]][h]
            if not a:
                continue
            p = product[a["product"]]
            start = h == 0 or not activity[l["id"]][h - 1]
            e = (p["setupKwh"] + l["baseKw"] if a["setup"] else p["unitsPerHour"] * p["kwhPerUnit"] + l["baseKw"]) + ((l.get("startKwh") or 0) if start else 0)
            if start:
                start_kr += l.get("startKr") or 0
                per_line[l["id"]]["starter"] += 1
                per_line[l["id"]]["opstart_kr"] += l.get("startKr") or 0
            if not a["setup"]:
                made = max(0, min(p["unitsPerHour"], job_total.get(p["number"], math.inf) - produced[p["number"]])) if p.get("basisvare") else p["unitsPerHour"]
                stock[p["number"]] += made
                produced[p["number"]] += made
                if per_hour:
                    produced_by_hour[p["number"]][h] += made
                ls = lots.get(p["number"])
                if ls is not None and made > 0:
                    if ls and ls[-1]["day"] == hr["day"]:
                        ls[-1]["q"] += made
                    else:
                        ls.append({"q": made, "day": hr["day"]})
            if per_hour:
                kwh_by_hour[h] += e
                kwh_by_line_hour[l["id"]][h] += e
            w = 0 if hr.get("staffed") else max(l["operators"], 1 if a["setup"] else 0) * premium
            kwh += e
            energy_kr += e * hr["price"]
            co2_kg += (e * hr["co2"]) / 1000
            wage_kr += w
            if hr.get("presset"):
                pressed_kwh += e
            pl = per_line[l["id"]]
            pl["kwh"] += e
            pl["el_kr"] += e * hr["price"]
            pl["løn_kr"] += w
            pl["timer_i_drift"] += 1
            pl["ekstra_timer"] += 0 if hr.get("staffed") else 1
            if not hr.get("staffed"):
                extra_hours += 1
        if hr.get("hour") == ship_hour:
            for p in products:
                want = _day_demand(p, hr["day"])
                if not want:
                    continue
                sent = min(want, max(0, stock[p["number"]]))
                if sent < want:
                    shortages.append({"vare": p["name"], "tidspunkt": hr["label"], "mangler": want - sent})
                stock[p["number"]] -= sent
                ls = lots.get(p["number"])
                left = sent
                while ls is not None and left > 0 and ls:
                    take = min(left, ls[0]["q"])
                    ls[0]["q"] -= take
                    left -= take
                    if ls[0]["q"] <= 1e-9:
                        ls.pop(0)
            for p in products:
                ls = lots.get(p["number"])
                while ls and ls[0]["day"] + p["holdbarhedDage"] <= hr["day"]:
                    expired[p["name"]] = expired.get(p["name"], 0) + ls[0]["q"]
                    ls.pop(0)
        used = 0
        by_item: dict = {}
        for p in products:
            k = p.get("basisvare") if p.get("basisvare") is not None else p["number"]
            by_item[k] = by_item.get(k, 0) + stock[p["number"]] / p["unitsPerPallet"]
        for x in by_item.values():
            used += math.ceil(x - 1e-9)
        for p in products:
            holding_kr += (stock[p["number"]] * p["costPrice"] * storage["lagerrente_pr_år"]) / (365 * 24)
            min_stock[p["number"]] = min(min_stock[p["number"]], stock[p["number"]])
            if stock[p["number"]] < p["safetyStock"]:
                below_safety[p["number"]] += 1
        pallets.append(used)
        if used > peak_pallets:
            peak_pallets, peak_hour = used, h

    over_capacity = sum(1 for x in pallets if x > storage["pallepladser"])
    if over_capacity:
        errors.append(f"Lageret er fyldt over {storage['pallepladser']} pallepladser i {over_capacity} timer (højst {peak_pallets} {hours[peak_hour]['label']})")
    if shortages:
        errors.append(f"{len(shortages)} leverancer kan ikke sendes fuldt ud")
    short_runs = short_rests = 0
    for l in lines:
        if not ((l.get("minDrift") or 0) > 1 or (l.get("minHvile") or 0) > 1):
            continue
        b = driftstid_brud([bool(a) for a in activity[l["id"]]], l.get("minDrift"), l.get("minHvile"))
        short_runs += len(b["korte_kørsler"])
        short_rests += len(b["korte_pauser"])
        for x in b["korte_kørsler"]:
            errors.append(f"{l['id']} kører kun {x['timer']} timer fra {hours[x['fra']]['label']}, mindst {l['minDrift']}")
        for x in b["korte_pauser"]:
            errors.append(f"{l['id']} holder kun {x['timer']} timers pause fra {hours[x['fra']]['label']}, mindst {l['minHvile']}")
    if crew_over:
        errors.append(f"Linjerne kræver flere operatører end mandskabet i {crew_over} timer (højst {crew_peak})")
    for name, q in expired.items():
        errors.append(f"{jsround(q)} stk. {name} når ikke at blive sendt inden for holdbarheden")

    r0 = jsround
    total = energy_kr + wage_kr + holding_kr + start_kr
    out = {
        "gyldig": not errors,
        "fejl": errors,
        "samlet_kr": r0(total),
        "el_kr": r0(energy_kr), "ekstra_løn_kr": r0(wage_kr), "lagerrente_kr": r0(holding_kr), "opstart_kr": r0(start_kr),
        "starter": sum(x["starter"] for x in per_line.values()),
        "kwh": r0(kwh), "co2_kg": r0(co2_kg),
    }
    if any(x.get("presset") is not None for x in hours):
        out["kwh_i_pressede_timer"] = r0(pressed_kwh)
        out["pressede_timer"] = sum(1 for x in hours if x.get("presset"))
    co2_pris = factory.get("co2PrisKrPrTon")
    if co2_pris:
        out["intern_co2_pris_kr_pr_ton"] = co2_pris
        out["intern_co2_kr"] = r0((co2_kg * co2_pris) / 1000)
        out["samlet_inkl_intern_co2_kr"] = r0(total + (co2_kg * co2_pris) / 1000)
    out["gennemsnitlig_elpris_kr_pr_kwh"] = jsround((energy_kr / kwh) * 1000) / 1000 if kwh else None
    out["gennemsnitlig_co2_g_pr_kwh"] = r0((co2_kg * 1000) / kwh) if kwh else None
    out["ekstra_timer"] = extra_hours
    out["pr_linje"] = {k: {**v, "kwh": r0(v["kwh"]), "el_kr": r0(v["el_kr"]), "løn_kr": r0(v["løn_kr"])} for k, v in per_line.items()}
    out["produceret"] = produced
    out["lager_slut"] = stock
    out["laveste_lager"] = min_stock
    out["timer_under_sikkerhedslager"] = below_safety
    out["mangler"] = shortages
    out["brud"] = {
        "mangler_stk": sum(x["mangler"] for x in shortages), "timer_over_pallepladser": over_capacity, "timer_over_mandskab": crew_over,
        "udløbet_stk": sum(expired.values()), "korte_kørsler": short_runs, "korte_pauser": short_rests,
        "andre_fejl": sum(1 for e in errors if not re.search(r"leverancer|pallepladser|mandskab|holdbarhed|kører kun|timers pause", e)),
    }
    if lots:
        out["udløbet_holdbarhed"] = {k: r0(q) for k, q in expired.items()}
    if any(x.get("mandskab") is not None for x in hours):
        out["operatører_højst"] = crew_peak
    out["pallepladser_højst"] = peak_pallets
    out["pallepladser_kapacitet"] = storage["pallepladser"]
    if per_hour:
        out["kwh_pr_time"] = kwh_by_hour
        out["kwh_pr_linje_pr_time"] = kwh_by_line_hour
        out["produceret_pr_time"] = produced_by_hour
    return out


def compare(plan: dict, baseline: dict) -> dict:
    """Difference between two evaluations (plan minus baseline). Negative = the plan is cheaper or cleaner."""
    keys = ["samlet_kr", "el_kr", "ekstra_løn_kr", "lagerrente_kr", "opstart_kr", "starter", "kwh", "co2_kg", "ekstra_timer"]
    return {k: plan[k] - baseline[k] for k in keys}
