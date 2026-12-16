"""The planner's own plan from the ERP: the open production orders (planned, firm planned, released) and their routing
lines. Each order becomes one run { line, product, from, to, ordre } on the factory's hours, so the engine can compare
with what the planner has actually planned and suggest moves of those orders (flytteforslag.py).
  line:  the work center of the order's routing line that is one of the factory's lines (else the product's line)
  times: that routing line's start and end, else the order's; clipped to the planning horizon
The other operations of the order's routing stay where the ERP has them. They give the run its room (finite
scheduling, Vollmann et al. ch. 10: every operation on every work center it needs):
  tidligst  the run may not start before the operations ahead of it in the routing have ended
  senest    and must end before the operations after it start
  blokeret  the hours those other operations hold on the factory's lines, which no other order may move into
Where the ERP already overlaps the operations (send-ahead), the run's own hours count, so nothing planned that way is
refused; a move may just not make the overlap bigger.
The evaluator counts output at the line's rate, not the order's quantity; where the two differ by more than 20 % it is
noted, because then the run time in the ERP and the rate in the model do not agree.
"""
from __future__ import annotations

import math
import re

from ._js import jsround, num
from .tid import parse_iso

HOUR = 3600 * 1000


def _op_no(r):
    v = r.get("operationNumber")
    if v is None:
        return None
    s = str(v).strip()
    if s == "":
        return 0
    try:
        n = float(s)
    except ValueError:
        return None
    return n if math.isfinite(n) else None


def basisplan_fra_produktionsordrer(factory: dict, ext: dict, product_of=lambda x: x, line_of=lambda x: x) -> dict:
    """Returns { plan, blokeret: [{ line, from, to, ordre, operation }], noter, ordrer: { i_alt, i_planen, … } }."""
    ext = ext or {}
    orders = [o for o in ext.get("productionOrders") or [] if not o.get("sourceType") or re.search(r"item|vare", o["sourceType"], re.I)]
    routing = ext.get("prodOrderRoutingLines") or []
    hours, products, lines = factory["hours"], factory["products"], factory["lines"]
    t0, H = parse_iso(hours[0]["start"]), len(hours)
    t_end = t0 + H * HOUR
    product = {p["number"]: p for p in products}
    line_ids = [l["id"] for l in lines]
    noter: list = []
    blokeret: list = []

    def hour_of(ms):
        return (ms - t0) / HOUR

    count = {"i_alt": len(orders), "i_planen": 0, "uden_for_horisonten": 0, "ukendt_vare": 0}
    runs = []
    for o in orders:
        pn = product_of(o.get("sourceNumber"))
        p = product.get(pn) if pn is not None else None
        if not p:
            count["ukendt_vare"] += 1
            continue
        alle = []
        for r in routing:
            if r.get("prodOrderNumber") == o.get("number") and (not r.get("status") or not o.get("status") or r["status"] == o["status"]):
                alle.append({**r, "line": line_of(r.get("workCenterNumber")), "s": parse_iso(r.get("startingDateTime")), "e": parse_iso(r.get("endingDateTime"))})
        rls = [r for r in alle if r["line"] and r["line"] in line_ids]

        def dur(r):
            s, e = r["s"], r["e"]
            return (e - s) if s is not None and e is not None else -math.inf

        rl = sorted(rls, key=lambda r: -dur(r))[0] if rls else None
        line = rl["line"] if rl else p["line"]
        if line != p["line"]:
            noter.append(f"Ordre {o.get('number')}: ruten kører {p['name']} på {line}, men modellen har varen på {p['line']}. {p['line']} bruges.")
            line = p["line"]
        start = rl["s"] if rl and rl.get("startingDateTime") is not None else parse_iso(o.get("startingDateTime"))
        end = rl["e"] if rl and rl.get("endingDateTime") is not None else parse_iso(o.get("endingDateTime"))
        if start is None or end is None or end <= start:
            noter.append(f"Ordre {o.get('number')}: ingen gyldig start og slut i Business Central.")
            continue
        if end <= t0 or start >= t_end:
            count["uden_for_horisonten"] += 1
            continue
        frm, to = max(0, math.floor((start - t0) / HOUR)), min(H, math.ceil((end - t0) / HOUR))
        if to <= frm:
            continue
        run = {"line": line, "product": p["number"], "from": frm, "to": to, "ordre": o.get("number"), "status": o.get("status"), "antal_bc": o.get("quantity")}
        others = [r for r in alle if r is not rl and r["s"] is not None and r["e"] is not None and r["e"] > r["s"]] if rl else []
        main_no = _op_no(rl) if rl else None
        if main_no is not None and others:
            before = [r for r in others if _op_no(r) is not None and _op_no(r) < main_no]
            after = [r for r in others if _op_no(r) is not None and _op_no(r) > main_no]
            if before:
                run["tidligst"] = min(frm, math.ceil(hour_of(max(r["e"] for r in before)) - 1e-9))
            if after:
                run["senest"] = max(to, math.floor(hour_of(min(r["s"] for r in after)) + 1e-9))
            run["operation"] = rl.get("operationNumber")
        for r in others:
            if not r["line"] or r["line"] not in line_ids:
                continue
            bf, bt = max(0, math.floor(hour_of(r["s"]))), min(H, math.ceil(hour_of(r["e"])))
            if bt > bf:
                blokeret.append({"line": r["line"], "from": bf, "to": bt, "ordre": o.get("number"), "operation": r.get("operationNumber")})
        runs.append(run)
        model_qty = (to - frm - (p.get("setupHours") or 0)) * p["unitsPerHour"]
        q = o.get("quantity")
        if q and abs(model_qty - q) > 0.2 * q and len(noter) < 20:
            noter.append(f"Ordre {o.get('number')}: {num(q)} stk. i Business Central, men {to - frm} timer på {line} giver {jsround(model_qty)} stk. med modellens takt. "
                         "Tjek køretiden i ruten eller stk. pr. time.")
    # The ERP plans with infinite capacity by default, so orders on the same line can overlap. The evaluator allows one
    # run per line and hour: later orders are placed after the earlier ones, in the ERP's order, and noted.
    plan = []
    for lid in line_ids:
        end = 0
        for r in sorted((x for x in runs if x["line"] == lid), key=lambda x: (x["from"], str(x["ordre"]))):
            if r["from"] < end:
                d = r["to"] - r["from"]
                noter.append(f"Ordre {r['ordre']} overlapper en anden ordre på {lid} i Business Central. Den er lagt i forlængelse af den forrige.")
                if end + d > H:
                    noter.append(f"Ordre {r['ordre']} kan ikke nås inden for planen, når den lægges efter de andre på {lid}.")
                    continue
                r["from"], r["to"] = end, end + d
                if r.get("senest") is not None:
                    r["senest"] = max(r["senest"], r["to"])
            end = r["to"]
            plan.append(r)
    count["i_planen"] = len(plan)
    return {"plan": sorted(plan, key=lambda r: r["from"]), "blokeret": blokeret, "noter": noter, "ordrer": count}
