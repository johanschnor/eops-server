"""Concrete moves instead of a new plan. The planner already has a plan: the production orders in the ERP
(basisplanerp.py). This finds the few changes of that plan that save the most, each checked by the evaluator on the
whole factory. Three kinds:
  flyt  one order moves to another start on its line (within ± vindue hours, default 48)
  byt   two orders on the same line change places: the later one runs first, from the first one's start
  del   a long order is split: the first part stays, the rest runs at another time on the same line (with a new
        changeover, so the quantity is the same)
For every kind:
  - orders keep their line and quantity
  - no change may make the plan break a rule it kept: deliveries, safety stock, pallet places, crew, shelf life,
    minimum run and rest time
  - no change may add overtime: the orders it touches may not get more hours outside the staffed hours
  - each change must save without costing on the other side: prioritet "pris" saves money and adds no CO₂;
    "co2" saves CO₂ and costs no extra money
  - released orders (started in the ERP) are not moved; they keep their hours, and no other order may take them
  - nothing moves inside the frozen zone (frys: the first hours of the plan) or into it (Vollmann et al. ch. 6)
  - an order with several operations moves only between the operations before and after it in its routing
    (tidligst, senest), and not into hours other operations hold on a line (blokeret)
  - in hours that are a forecast, a saving must be at least sikkerhed (1.28) times its own standard deviation, from
    each hour's error spread (priceSigma, co2Sigma) and the kWh the change moves (Silver, Pyke & Thomas §3.5)
Changes are found greedily: the best one, then the best given that one, and so on. An order is changed at most once.
Each says whether it also holds on its own (gyldig_alene), so the planner can accept them one at a time.
"""
from __future__ import annotations

import math
import re

from ._js import jsround, roundn, to_fixed
from .factory import evaluate_plan
from .ordrer import med_ordrer
from .tid import iso, parse_iso

TYPER = ["flyt", "byt", "del"]


def _worse(b, b0) -> bool:
    return (b["mangler_stk"] > b0["mangler_stk"] + 1e-6 or b["timer_over_pallepladser"] > b0["timer_over_pallepladser"]
            or b["timer_over_mandskab"] > b0["timer_over_mandskab"] or b["udløbet_stk"] > b0["udløbet_stk"] + 1e-6
            or (b.get("korte_kørsler") or 0) > (b0.get("korte_kørsler") or 0) or (b.get("korte_pauser") or 0) > (b0.get("korte_pauser") or 0)
            or b["andre_fejl"] > b0["andre_fejl"])


def _strip(x: dict) -> dict:
    return {k: v for k, v in x.items() if k not in ("_i", "_moved")}


# "tor 03.12 kl. 22" in English: "Thu 3 Dec 22:00".
_DAG = {"man": "Mon", "tir": "Tue", "ons": "Wed", "tor": "Thu", "fre": "Fri", "lør": "Sat", "søn": "Sun"}
_MD = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def engelsk_tid(label: str) -> str:
    return re.sub(r"^(\S+) (\d\d)\.(\d\d) kl\. (\d\d)$",
                  lambda m: f"{_DAG.get(m[1], m[1])} {int(m[2])} {_MD[int(m[3]) - 1]} {m[4]}:00", label)


def _slut_label(hours, to):
    return f"kl. {hours[to]['label'].split('kl. ')[-1]}" if to < len(hours) else "planens slut"


def offentligt(x: dict) -> dict:
    """A suggestion without the internal keys (those starting with "_"), as it is shown or sent."""
    return {k: v for k, v in x.items() if not k.startswith("_")}


def flytteforslag(factory: dict, baseline: list, prioritet=None, maks=5, vindue=48, frys=0, min_kr=50, min_kg=5,
                  typer=None, sprog="da", blokeret=None, sikkerhed=1.28) -> dict:
    """factory: with real energy (and orders, if any). baseline: runs { line, product, from, to, ordre? }.
    Returns { forslag: [...], plan, før, efter, samlet }."""
    if prioritet is None:
        prioritet = "pris" if factory.get("prioritet") == "pris" else "co2"
    typer = typer or TYPER
    blokeret = blokeret or []
    f = med_ordrer(factory)
    hours = f["hours"]
    H = len(hours)
    product = {p["number"]: p for p in f["products"]}

    def ev(plan):
        return evaluate_plan(f, plan)

    staffed = [bool(h.get("staffed")) for h in hours]

    def unstaffed(a, b):
        return sum(1 for h in range(a, b) if not staffed[h])

    base = ev(baseline)
    plan = [{**r, "_i": i} for i, r in enumerate(baseline)]
    next_index = len(baseline)
    cur = base
    forslag = []

    def gain(e, ref):
        return {"kr": ref["samlet_kr"] - e["samlet_kr"], "kg": ref["co2_kg"] - e["co2_kg"]}

    def good(g):
        return g["kr"] >= min_kr and g["kg"] >= 0 if prioritet == "pris" else g["kg"] >= min_kg and g["kr"] >= 0

    usikker = any(h.get("priceSigma") or h.get("co2Sigma") for h in hours)

    def kwh_per_hour(p):
        return evaluate_plan(f, p, per_hour=True)["kwh_pr_time"]

    cur_kwh = kwh_per_hour(baseline) if usikker else None

    def spread(cand_kwh):
        kr = kg = 0.0
        for h in range(H):
            d = cand_kwh[h] - cur_kwh[h]
            if not d:
                continue
            kr += (d * (hours[h].get("priceSigma") or 0)) ** 2
            kg += ((d * (hours[h].get("co2Sigma") or 0)) / 1000) ** 2
        return {"kr": math.sqrt(kr), "kg": math.sqrt(kg)}

    def sure(g, u):
        return g["kr"] >= sikkerhed * u["kr"] if prioritet == "pris" else g["kg"] >= sikkerhed * u["kg"]

    def primary(g):
        return g["kr"] + g["kg"] * 1e-3 if prioritet == "pris" else g["kg"] + g["kr"] * 1e-3

    def avg(a, b, k):
        return sum(hours[h][k] for h in range(a, b)) / (b - a)

    en = sprog == "en"
    valuta = factory.get("valuta")
    per_kwh = "kr./kWh" if not en and (not valuta or valuta == "DKK") else f"{valuta or 'DKK'}/kWh"

    def kr_txt(x):
        return to_fixed(x, 2) if en else to_fixed(x, 2).replace(".", ",")

    def label(h):
        return engelsk_tid(hours[h]["label"]) if en else hours[h]["label"]

    def slut(to):
        if en:
            return engelsk_tid(hours[to]["label"]).split(" ")[-1] if to < H else "end of plan"
        return _slut_label(hours, to)

    lines_by_id = {l["id"]: l for l in f["lines"]}

    def kw(r):
        p, l = product.get(r["product"]), lines_by_id.get(r["line"])
        return jsround(p["unitsPerHour"] * p["kwhPerUnit"] + ((l or {}).get("baseKw") or 0))

    def free(line, a, b, skip, r):
        if not (a >= frys and a >= 0 and b <= H):
            return False
        if r is not None and r.get("tidligst") is not None and a < r["tidligst"]:
            return False
        if r is not None and r.get("senest") is not None and b > r["senest"]:
            return False
        for x in plan:
            if x["line"] == line and not any(x is s for s in skip) and x["from"] < b and a < x["to"]:
                return False
        for bl in blokeret:
            if bl["line"] == line and bl["from"] < b and a < bl["to"]:
                return False
        return True

    def locked(r):
        return bool(re.match(r"^released$", r.get("status") or "", re.I))

    def candidates():
        movable = [r for r in plan if r["from"] >= frys and not r.get("_moved") and not locked(r)]
        if "flyt" in typer:
            for r in movable:
                dur = r["to"] - r["from"]
                for s in range(r["from"] - vindue, r["from"] + vindue + 1):
                    if s != r["from"] and free(r["line"], s, s + dur, [r], r):
                        yield {"type": "flyt", "runs": [r], "changes": [{"r": r, "from": s, "to": s + dur}], "adds": []}
        if "byt" in typer:
            for a in movable:
                for b in movable:
                    if a["line"] != b["line"] or a["from"] >= b["from"] or a["product"] == b["product"] or b["to"] - a["from"] > vindue * 2:
                        continue
                    da, db = a["to"] - a["from"], b["to"] - b["from"]
                    b_from, a_from = a["from"], b["to"] - da
                    if b_from + db > a_from:
                        continue
                    if not free(a["line"], b_from, b_from + db, [a, b], b) or not free(a["line"], a_from, b["to"], [a, b], a):
                        continue
                    yield {"type": "byt", "runs": [a, b], "changes": [{"r": b, "from": b_from, "to": b_from + db}, {"r": a, "from": a_from, "to": b["to"]}], "adds": []}
        if "del" in typer:
            for r in movable:
                L = r["to"] - r["from"]
                if L < 4:
                    continue
                setup = (product.get(r["product"]) or {}).get("setupHours") or 0
                ks = []
                for k in (L // 3, L // 2, math.ceil((2 * L) / 3)):
                    if k not in ks:
                        ks.append(k)
                for k in ks:
                    if k < 2 or L - k < 2:
                        continue
                    rest = L - k + setup
                    for s in range(r["from"] - vindue, r["from"] + vindue + 1):
                        if s < r["from"] + k and s + rest > r["from"]:
                            continue
                        if not free(r["line"], s, s + rest, [r], r):
                            continue
                        yield {"type": "del", "runs": [r], "changes": [{"r": r, "from": r["from"], "to": r["from"] + k}], "adds": [{**r, "from": s, "to": s + rest}]}

    def apply(c, onto):
        out = []
        for x in onto:
            ch = next((y for y in c["changes"] if y["r"] is x), None)
            out.append({**x, "from": ch["from"], "to": ch["to"]} if ch else x)
        return out + c["adds"]

    def change(r, a, b, is_new):
        p = product.get(r["product"])
        out = {}
        if r.get("ordre"):
            out.update({"produktionsordre": r["ordre"], "ordre_status": r.get("status"), "oprindelig_start": hours[r["from"]]["start"]})
        if is_new:
            out["ny_ordre"] = True
        out.update({
            "vare": (p.get("basisvare") if p and p.get("basisvare") is not None else r["product"]),
            "varenavn": p["name"] if p else r["product"], "linje": r["line"],
            "fra": f"{label(r['from'])} – {slut(r['to'])}", "til": f"{label(a)} – {slut(b)}",
            "ny_start": hours[a]["start"], "ny_slut": hours[b]["start"] if b < H else iso(parse_iso(hours[-1]["start"]) + 3600000),
            "flyttet_timer": a - r["from"], "timer": b - a,
        })
        return out

    def reason(c):
        def p_(a, b):
            return f"{kr_txt(avg(a, b, 'price'))} {per_kwh}"

        def g_(a, b):
            return jsround(avg(a, b, "co2"))

        if c["type"] == "byt":
            b, a = c["changes"]
            nb, na = product.get(b["r"]["product"], {}).get("name"), product.get(a["r"]["product"], {}).get("name")
            if en:
                return (f"{nb} ({kw(b['r'])} kW) gets hours at {p_(b['from'], b['to'])} and {g_(b['from'], b['to'])} g/kWh, "
                        f"{na} ({kw(a['r'])} kW) hours at {p_(a['from'], a['to'])} and {g_(a['from'], a['to'])} g/kWh.")
            return (f"{nb} ({kw(b['r'])} kW) får timer med {p_(b['from'], b['to'])} og {g_(b['from'], b['to'])} g/kWh, "
                    f"{na} ({kw(a['r'])} kW) timer med {p_(a['from'], a['to'])} og {g_(a['from'], a['to'])} g/kWh.")
        r = c["runs"][0]
        to = c["adds"][0] if c["type"] == "del" else c["changes"][0]
        frm = {"from": r["from"] + (c["changes"][0]["to"] - c["changes"][0]["from"]), "to": r["to"]} if c["type"] == "del" else r
        if en:
            return (f"{'The rest moves from' if c['type'] == 'del' else 'From'} hours at {p_(frm['from'], frm['to'])} and "
                    f"{g_(frm['from'], frm['to'])} g CO₂/kWh to {p_(to['from'], to['to'])} and {g_(to['from'], to['to'])} g/kWh.")
        return (f"{'Resten flyttes fra' if c['type'] == 'del' else 'Fra'} timer med {p_(frm['from'], frm['to'])} og "
                f"{g_(frm['from'], frm['to'])} g CO₂/kWh til {p_(to['from'], to['to'])} og {g_(to['from'], to['to'])} g/kWh.")

    def describe(c, ae):
        if en:
            def who(x):
                return f"order {x['produktionsordre']} ({x['varenavn']})" if x.get("produktionsordre") else x["varenavn"]
            if c["type"] == "byt":
                return f"Swap {who(ae[1])} and {who(ae[0])} on {ae[0]['linje']}: {ae[0]['varenavn']} runs {ae[0]['til']}, {ae[1]['varenavn']} {ae[1]['til']}."
            if c["type"] == "del":
                return f"Split {who(ae[0])} on {ae[0]['linje']}: {ae[0]['timer']} hours from {ae[0]['til'].split(' – ')[0]}, the rest ({ae[1]['timer']} hours with a new changeover) {ae[1]['til']}."
            return f"Move {who(ae[0])} on {ae[0]['linje']} from {ae[0]['fra']} to {ae[0]['til']}."

        def who(x):
            return f"ordre {x['produktionsordre']} ({x['varenavn']})" if x.get("produktionsordre") else x["varenavn"]
        if c["type"] == "byt":
            return f"Byt {who(ae[1])} og {who(ae[0])} på {ae[0]['linje']}: {ae[0]['varenavn']} køres {ae[0]['til']}, {ae[1]['varenavn']} {ae[1]['til']}."
        if c["type"] == "del":
            return f"Del {who(ae[0])} på {ae[0]['linje']}: {ae[0]['timer']} timer {ae[0]['til'].split(' – ')[0]}, resten ({ae[1]['timer']} timer med ny omstilling) {ae[1]['til']}."
        return f"Ryk {who(ae[0])} på {ae[0]['linje']} fra {ae[0]['fra']} til {ae[0]['til']}."

    for n in range(maks):
        best = None
        for c in candidates():
            over0 = sum(unstaffed(r["from"], r["to"]) for r in c["runs"])
            over1 = sum(unstaffed(x["from"], x["to"]) for x in c["changes"]) + sum(unstaffed(x["from"], x["to"]) for x in c["adds"])
            if over1 > over0:
                continue
            cand = apply(c, plan)
            e = ev(cand)
            if _worse(e["brud"], cur["brud"]):
                continue
            g = gain(e, cur)
            if not good(g):
                continue
            if best and primary(g) <= primary(best["g"]):
                continue
            cand_kwh = kwh_per_hour(cand) if usikker else None
            u = spread(cand_kwh) if usikker else {"kr": 0, "kg": 0}
            if not sure(g, u):
                continue
            best = {"c": c, "e": e, "g": g, "cand": cand, "u": u, "cand_kwh": cand_kwh}
        if not best:
            break
        c, e, g = best["c"], best["e"], best["g"]
        # The same change alone on the planner's plan (changes by the original index; added parts appended).
        alone_plan = []
        for i, x in enumerate(baseline):
            ch = next((y for y in c["changes"] if y["r"]["_i"] == i), None)
            alone_plan.append({**x, "from": ch["from"], "to": ch["to"]} if ch else x)
        alone_e = ev(alone_plan + [_strip(x) for x in c["adds"]])
        alone_g = gain(alone_e, base)
        ae = [change(ch["r"], ch["from"], ch["to"], False) for ch in c["changes"]] + [change(x, x["from"], x["to"], True) for x in c["adds"]]
        if c["type"] == "del":
            r = c["runs"][0]
            setup = (product.get(r["product"]) or {}).get("setupHours") or 0
            rest = max(0, (c["adds"][0]["to"] - c["adds"][0]["from"]) - setup) / max(1, (r["to"] - r["from"]) - setup)
            ae[0]["andel_af_antal"] = roundn(1 - rest, 3)
            ae[1]["andel_af_antal"] = roundn(rest, 3)
        first = ae[0]
        item = {"nr": n + 1, "type": c["type"],
                "_ændringer": [{"i": ch["r"]["_i"], "from": ch["from"], "to": ch["to"]} for ch in c["changes"]],
                "_nye": [_strip(x) for x in c["adds"]]}
        if first.get("produktionsordre"):
            item.update({"produktionsordre": first["produktionsordre"], "ordre_status": first["ordre_status"], "oprindelig_start": first["oprindelig_start"]})
        item.update({k: first[k] for k in ("vare", "varenavn", "linje", "fra", "til", "ny_start", "ny_slut", "flyttet_timer")})
        item["ændringer"] = ae
        item["beskrivelse"] = describe(c, ae)
        item["sparer_kr"] = jsround(g["kr"])
        item["sparer_co2_kg"] = jsround(g["kg"])
        if best["u"]["kr"] or best["u"]["kg"]:
            item["usikkerhed_kr"] = jsround(best["u"]["kr"])
            item["usikkerhed_co2_kg"] = jsround(best["u"]["kg"])
        item["leveringer_holder"] = e["brud"]["mangler_stk"] <= base["brud"]["mangler_stk"]
        item["gyldig_alene"] = not _worse(alone_e["brud"], base["brud"]) and good(alone_g)
        if not _worse(alone_e["brud"], base["brud"]):
            item["alene_sparer_kr"] = jsround(alone_g["kr"])
            item["alene_sparer_co2_kg"] = jsround(alone_g["kg"])
        item["begrundelse"] = reason(c)
        forslag.append(item)
        touched = [ch["r"] for ch in c["changes"]]
        new_plan = []
        for idx, x in enumerate(best["cand"]):
            if idx >= len(plan):
                new_plan.append({**x, "_i": next_index, "_moved": True})
                next_index += 1
            elif any(plan[idx] is t for t in touched):
                new_plan.append({**x, "_moved": True})
            else:
                new_plan.append(x)
        plan = new_plan
        cur = e
        if usikker:
            cur_kwh = best["cand_kwh"]

    clean = [_strip(x) for x in plan]
    return {
        "prioritet": prioritet, "forslag": forslag, "plan": clean, "før": base, "efter": cur,
        "samlet": {"sparer_kr": jsround(base["samlet_kr"] - cur["samlet_kr"]), "sparer_co2_kg": jsround(base["co2_kg"] - cur["co2_kg"]),
                   "flytninger": len(forslag), "pr_type": {t: sum(1 for x in forslag if x["type"] == t) for t in TYPER},
                   "brud_før": base["brud"], "brud_efter": cur["brud"]},
    }


def anvend_flytninger(factory: dict, baseline: list, forslag: list, valgte: list) -> dict:
    """The planner's plan with the chosen changes (by nr) applied, checked as a whole: { plan, evaluering, ok, grund? }."""
    f = med_ordrer(factory)
    base = evaluate_plan(f, baseline)
    chosen = [x for x in forslag if x["nr"] in valgte]
    changes = [c for x in chosen for c in (x.get("_ændringer") or [])]
    plan = []
    for i, r in enumerate(baseline):
        ch = next((c for c in changes if c["i"] == i), None)
        plan.append({**r, "from": ch["from"], "to": ch["to"]} if ch else r)
    plan += [n for x in chosen for n in (x.get("_nye") or [])]
    e = evaluate_plan(f, plan)
    overlap = False
    for l in {r["line"] for r in plan}:
        rs = sorted((r for r in plan if r["line"] == l), key=lambda r: r["from"])
        if any(i > 0 and rs[i - 1]["to"] > r["from"] for i, r in enumerate(rs)):
            overlap = True
    bad = overlap or _worse(e["brud"], base["brud"])
    out = {"plan": plan, "evaluering": e, "ok": not bad and len(chosen) == len(valgte)}
    if bad:
        out["grund"] = ("De valgte flytninger lægger to ordrer oven i hinanden på samme linje." if overlap else
                        "De valgte flytninger holder ikke sammen: en levering, lagerplads, mandskab eller holdbarhed bliver brudt. Vælg dem i rækkefølge fra nr. 1, eller kun dem, der er gyldige alene.")
    if len(chosen) != len(valgte):
        out["grund"] = f"Ukendt forslag: {', '.join(str(n) for n in valgte if not any(x['nr'] == n for x in forslag))}."
    out["sparer_kr"] = jsround(base["samlet_kr"] - e["samlet_kr"])
    out["sparer_co2_kg"] = jsround(base["co2_kg"] - e["co2_kg"])
    return out
