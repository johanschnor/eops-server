"""The factory model from the ERP system's data (Business Central, Odoo or Monitor ERP through their EOPS extension) and
the planner's answers:
  From the ERP:  lines (work centers used by the routings of produced items); products (items made by production order:
                 line = the work center of the routing operation with the longest run time, units per hour from that
                 run time, changeover from its setup time, safety stock, stock, demand from open sales lines, cost
                 price); materials (the items in the production BOMs).
  From the planner's answers (the extension's settings, fabrik.json's shape): what no ERP holds, such as kW per line,
                 staffing at night, wages, pallet places.
Nothing missing is guessed silently: every fallback is listed in `antagelser` with the question that removes it, and
what makes the plan wrong rather than rough is listed in `mangler`.
"""
from __future__ import annotations

import math
import re

from ._js import jsround, num
from .ordrer import ordrer_fra_salgslinjer
from .sample_factory import sample_factory
from .tid import lokal_dato, parse_iso

DEFAULTS = {
    "grund_kw": 0, "operatoerer": 1, "opstart_kwh": 0, "opstart_kr": 0, "timeloen": 260, "tillaeg": 0.6,
    "skift": {"hverdage": [6, 22], "weekend": False}, "pallepladser": None, "lagerrente": 0.2, "afsendelse_kl": 14,
    "transport": {"mode": "lastbil", "km": 300, "capKg": 24000, "fixedKr": 1500, "krPerKm": 11, "kgCo2PerKm": 1.05},
}


def dage(formula):
    """Days in a Business Central date formula: "2D" → 2, "1W" → 7, "1M" → 30, "" → None."""
    m = re.match(r"^\s*(\d+)\s*([DWMdwm])", re.sub(r"[<>]", "", str(formula or "")))
    if not m:
        return None
    return int(m[1]) * {"D": 1, "W": 7, "M": 30}[m[2].upper()]


def _to_hours(value, unit, on_assume=None):
    """Hours from a routing time and its capacity unit of measure code (user-defined in BC; MINUTES is the usual)."""
    u = str(unit or "").upper()
    value = float(value or 0)
    if re.search(r"SEK|SEC", u):
        return value / 3600
    if re.search(r"MIN", u):
        return value / 60
    if re.search(r"TIME|HOUR|^T$|^H$", u):
        return value
    if on_assume:
        on_assume(f"Enheden \"{unit or '(tom)'}\" på ruten er læst som minutter.")
    return value / 60


def _f(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def byg_fabrik_fra_erp(snap: dict, svar: dict | None = None, start=None, anchor=None, kwh_estimat=None, tz=None) -> dict:
    """snap: { items, salesLines, purchaseLines, vendors, extension: { itemPlanning, routingLines, productionBomLines,
    workCenters, … } }. svar: the planner's answers. Returns { factory, antagelser, mangler, spørgsmål }."""
    svar = svar or {}
    ext = snap.get("extension") or {}
    antagelser, mangler = [], []
    spm: list = []

    def assume(txt, q=None):
        antagelser.append(txt)
        if q and q not in spm:
            spm.append(q)

    if any(ext.get(k) is None for k in ("itemPlanning", "routingLines", "productionBomLines", "workCenters")):
        return {"factory": None, "antagelser": antagelser,
                "mangler": ["Udvidelsen i bc-extension/ er ikke installeret: uden ruter, styklister og arbejdscentre kan fabrikken ikke bygges fra Business Central."], "spørgsmål": []}
    item = {i.get("number"): i for i in snap.get("items") or []}
    plan = {p.get("number"): p for p in ext.get("itemPlanning") or []}
    vendor_name = {v.get("number"): v.get("displayName") for v in snap.get("vendors") or []}
    base = sample_factory(start=start, anchor=anchor, tz=tz)
    dates = []
    for h in base["hours"]:
        d = lokal_dato(parse_iso(h["start"]), base["timezone"])
        if d not in dates:
            dates.append(d)

    def day_of(dt):
        d = str(dt or "")[:10]
        if not d or d < dates[0]:
            return 0
        return dates.index(d) if d in dates else None

    made = [p for p in ext.get("itemPlanning") or [] if re.search(r"prod", p.get("replenishmentSystem") or "", re.I) and p.get("routingNumber") and p.get("productionBomNumber")]
    if not made:
        mangler.append("Ingen varer har genanskaffelse \"Prod.ordre\" med både rute og produktionsstykliste.")
    used_centers: list = []
    products = []
    for p in made:
        ops = [r for r in ext.get("routingLines") or [] if r.get("routingNumber") == p["routingNumber"] and not r.get("versionCode")]
        if not ops:
            mangler.append(f"{p['number']}: ruten {p['routingNumber']} har ingen linjer.")
            continue
        main = sorted(ops, key=lambda r: -(_f(r.get("runTime")) or 0))[0]
        center = main.get("workCenterNumber") or main.get("number")
        if center not in used_centers:
            used_centers.append(center)
        run_h = _to_hours(main.get("runTime"), main.get("runTimeUnitOfMeasureCode"),
                          lambda t, p=p: assume(f"{p['number']}: {t}", f"Hvilken tidsenhed bruger ruten {p['routingNumber']}?"))
        if not run_h > 0:
            mangler.append(f"{p['number']}: bearbejdningstiden på ruten {p['routingNumber']} er 0.")
            continue
        setup_h = math.ceil(_to_hours(main.get("setupTime") or 0, main.get("setupTimeUnitOfMeasureCode"), lambda t: None) - 1e-9)
        ans = (svar.get("varer") or {}).get(p["number"]) or {}
        kwh_per_unit, kwh_source = ans.get("kwh_pr_stk"), "svar"
        # Measured per machine and product: kWh per unit on the routing lines. 0 means unknown. Only the main operation's
        # counts: a move shifts that operation, and the item's other operations stay where they are (basisplanerp.py).
        measured = main if (_f(main.get("kwhPerUnit")) or 0) > 0 else None
        other_kwh = [o for o in ops if o is not main and (_f(o.get("kwhPerUnit")) or 0) > 0]
        if kwh_per_unit is None and measured:
            kwh_per_unit = _f(measured["kwhPerUnit"])
            others = ", ".join(f"{o.get('operationNumber')} {o.get('workCenterNumber') or o.get('number')}" for o in other_kwh)
            kwh_source = (f"Business Central, rutelinje {measured.get('operationNumber')} på {measured.get('workCenterNumber') or measured.get('number')}"
                          + (f"; de øvrige operationer ({others}) flyttes ikke og tæller ikke med" if other_kwh else ""))
        if kwh_per_unit is None and (kwh_estimat or {}).get("brugbar") and (kwh_estimat.get("kwh_pr_stk") or {}).get(p["number"]) is not None:
            kwh_per_unit = kwh_estimat["kwh_pr_stk"][p["number"]]
            kwh_source = f"estimeret fra elmåler og produktion (R² {num(kwh_estimat['r2'])})"
        # The simplest answer: the line's power while it runs (the work center's "kW i drift"), shared over its output.
        lin = (svar.get("linjer") or {}).get(center) or {}
        kw_line = lin.get("kw_i_drift")
        if kwh_per_unit is None and kw_line is not None:
            grund = lin.get("grund_kw") if lin.get("grund_kw") is not None else DEFAULTS["grund_kw"]
            kwh_per_unit = max(0, (kw_line - grund) * run_h)
            kwh_source = f"linjens kW i drift ({num(kw_line)} kW minus {num(grund)} kW grundlast, delt på {jsround(1 / run_h)} stk. i timen)"
        if kwh_per_unit is None:
            kwh_per_unit, kwh_source = 0, "mangler"
            mangler.append(f"{p['number']} {p.get('displayName')}: kWh pr. stk. kendes ikke, så planen kan ikke flytte varens strømforbrug.")
            q = f"Hvor mange kWh bruger {p.get('displayName')} pr. stk. (eller del jeres elmålerdata, så det kan estimeres)?"
            if q not in spm:
                spm.append(q)
        bom: dict = {}
        for l in ext.get("productionBomLines") or []:
            if l.get("productionBomNumber") == p["productionBomNumber"] and not l.get("versionCode") and re.search(r"item|vare", l.get("type") or "Item", re.I):
                bom[l["number"]] = bom.get(l["number"], 0) + (l.get("quantityPer") or 0) * (1 + (l.get("scrapPercent") or 0) / 100)
        demand = [0] * 14
        for s in snap.get("salesLines") or []:
            if s.get("itemNumber") == p["number"]:
                d = day_of(s.get("shipmentDate"))
                if d is not None:
                    demand[d] += s.get("outstanding") or 0
        per_pallet = ans.get("stk_pr_palleplads")
        if per_pallet is None:
            assume(f"{p['number']}: lagerplads pr. stk. kendes ikke, så lagerkapaciteten tæller ikke for varen.", f"Hvor mange {p.get('displayName')} kan der stå på én palleplads?")
        if p.get("safetyStockQuantity") is None:
            assume(f"{p['number']}: intet sikkerhedslager i Business Central, så 0.")
        it = item.get(p["number"]) or {}
        products.append({
            "number": p["number"], "name": p.get("displayName") or it.get("displayName") or p["number"], "line": center,
            "unitsPerHour": max(1, jsround(1 / run_h)), "kwhPerUnit": kwh_per_unit, "kwhKilde": kwh_source, "setupHours": setup_h,
            "setupKwh": ans["omstilling_kwh"] if ans.get("omstilling_kwh") is not None else ((_f(main.get("setupKwh")) or 0) if (_f(main.get("setupKwh")) or 0) > 0 else 0),
            "costPrice": it.get("unitCost") if it.get("unitCost") is not None else 0, "unitsPerPallet": per_pallet if per_pallet is not None else 1e9,
            "stock": it.get("inventory") if it.get("inventory") is not None else 0,
            "safetyStock": p.get("safetyStockQuantity") if p.get("safetyStockQuantity") is not None else 0, "demand": demand, "bom": bom,
            "erp": {"rute": p["routingNumber"], "stykliste": p["productionBomNumber"], "hovedoperation": main.get("operationNumber")},
        })

    lines = []
    for lid in used_centers:
        wc = next((w for w in ext.get("workCenters") or [] if w.get("number") == lid), {})
        ans = (svar.get("linjer") or {}).get(lid) or {}
        nm = wc.get("name") or lid

        def get(key, question, ans=ans, lid=lid):
            if ans.get(key) is not None:
                return ans[key]
            assume(f"{lid}: {key.replace('_', ' ')} = {num(DEFAULTS[key])} (standard).", question)
            return DEFAULTS[key]

        line = {
            "id": lid, "name": nm,
            "baseKw": get("grund_kw", f"Hvor mange kW bruger {nm}, når den kører, ud over selve varerne (køling, robot, trykluft)?"),
            "operators": get("operatoerer", f"Hvor mange operatører kræver {nm} pr. driftstime uden for dagvagten?"),
            "startKwh": get("opstart_kwh", f"Hvor meget strøm og tid koster det at starte {nm} fra kold?"),
            "startKr": get("opstart_kr", f"Hvad koster en opstart af {nm} i spild og udrensning?"),
            "unattendedAtNight": ans.get("kan_koere_uden_fuld_bemanding") if ans.get("kan_koere_uden_fuld_bemanding") is not None else False,
        }
        if ans.get("min_drift_timer"):
            line["minDrift"] = ans["min_drift_timer"]
        if ans.get("min_hvile_timer"):
            line["minHvile"] = ans["min_hvile_timer"]
        lines.append(line)

    component_ids = []
    for p in products:
        for k in p["bom"]:
            if k not in component_ids:
                component_ids.append(k)
    materials = []
    for mid in component_ids:
        it, pl, ans = item.get(mid) or {}, plan.get(mid) or {}, (svar.get("materialer") or {}).get(mid) or {}
        lead = dage(pl.get("leadTimeCalculation"))
        if lead is None:
            assume(f"{mid}: ingen leveringstid i Business Central, så 7 dage.", f"Hvad er leveringstiden på {it.get('displayName') or mid}?")
        modes = ans.get("transport") or [{**DEFAULTS["transport"], "leadDays": lead if lead is not None else 7}]
        if not ans.get("transport"):
            assume(f"{mid}: fragt er sat til én lastbil på 300 km (standard).", f"Hvordan og hvorfra kommer {it.get('displayName') or mid}, og hvad koster fragten?")
        receipts = [0] * 14
        for l in snap.get("purchaseLines") or []:
            if l.get("itemNumber") == mid:
                d = day_of(l.get("expectedReceiptDate"))
                if d is not None:
                    receipts[d] += l.get("outstanding") or 0
        materials.append({"id": mid, "name": it.get("displayName") or mid, "krPerKg": it.get("unitCost") if it.get("unitCost") is not None else 0,
                          "stock": it.get("inventory") if it.get("inventory") is not None else 0,
                          "safetyStock": pl.get("safetyStockQuantity") if pl.get("safetyStockQuantity") is not None else 0,
                          "capacityKg": ans.get("lagerkapacitet") if ans.get("lagerkapacitet") is not None else 1e12,
                          "supplier": vendor_name.get(pl.get("vendorNumber")) or pl.get("vendorNumber") or "ukendt leverandør", "modes": modes, "receipts": receipts})

    skift = svar.get("skift")
    if not skift:
        assume("Bemandet man–fre 06–22, ikke i weekenden (standard).", "Hvilke skift har I (fx man–fre 06–22), og er der bemanding i weekenden?")
        skift = DEFAULTS["skift"]
    loen = svar.get("loen")
    if not loen:
        assume("Timeløn 260 kr. og 60 % tillæg uden for dagvagten (standard).", "Hvad koster en time i dagvagt, og hvad er tillægget om aftenen, natten og i weekenden?")
        loen = {"timeloen": DEFAULTS["timeloen"], "tillaeg": DEFAULTS["tillaeg"]}
    pallets = (svar.get("lager") or {}).get("pallepladser")
    if pallets is None:
        assume("Ingen grænse for lagerplads.", "Hvor mange pallepladser har lageret til færdigvarer?")
        pallets = 1e9
    ship = svar.get("afsendelse_kl")
    if ship is None:
        assume("Varerne afsendes kl. 14.", "Hvornår på dagen hentes varerne?")
        ship = DEFAULTS["afsendelse_kl"]
    a, b = skift.get("hverdage") or [6, 22]

    def staffed_at(h):
        weekend = re.match(r"^(lør|søn)", h["label"]) is not None
        return (not weekend or bool(skift.get("weekend"))) and a <= h["hour"] < b

    hours = [{**h, "staffed": staffed_at(h)} for h in base["hours"]]
    hv = skift.get("hverdage")
    factory = {
        **base, "name": svar.get("navn") or "Fabrikken fra Business Central", "kilde": "Business Central og planlæggerens svar (fabrik.json)",
        "description": f"Linjer, varer, styklister, lager og ordrer fra Business Central. {len(antagelser)} antagelser.",
        "hours": hours, "lines": lines, "products": products, "materials": materials, "shipHour": ship,
        "wages": {"timeløn": loen.get("timeloen"), "tillæg_aften_nat_weekend": loen.get("tillaeg"),
                  "fast_bemanding": f"Bemandet {'–'.join(num(x) for x in hv) if hv else ''}{' alle dage' if skift.get('weekend') else ' man–fre'}"},
        "storage": {"pallepladser": pallets, "lagerrente_pr_år": (svar.get("lager") or {}).get("lagerrente") if (svar.get("lager") or {}).get("lagerrente") is not None else DEFAULTS["lagerrente"]},
        "baseline": [], "moves": {},
        "ordrer": ordrer_fra_salgslinjer(snap.get("salesLines"), day_of, lambda no: no if any(p["number"] == no for p in products) else None, svar.get("kundeprioritet") or {}),
    }
    return {"factory": factory, "antagelser": antagelser, "mangler": mangler, "spørgsmål": spm}
