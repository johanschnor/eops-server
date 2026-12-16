# EOPS for Odoo: the request to the EOPS server, built from plain data read out of Odoo (models/eops_suggestion.py).
# It has the Business Central extension's shape (lib/bcforslag.js on the server), so the server needs nothing new for
# Odoo. No Odoo imports here, so it can be tested without Odoo:  python3 payload.py < data.json > payload.json
#
# data = {
#   "company": str, "currency": "DKK", "eur_rate": float | None (company currency per EUR),
#   "lang": the user's language (en_US, da_DK …), for the language of the suggestions' texts,
#   "products": [{ id, code, name, qty_available, standard_price, made, safety_stock, lead_days, min_qty }],
#   "boms": [{ product_id, operations: [{ sequence, workcenter_id, minutes_per_unit, setup_minutes, kwh_per_unit, setup_kwh }],
#              lines: [{ product_id, qty_per_unit }] }],
#   "workcenters": [{ id, code, name, running_kw, base_kw, operators, min_run_hours, min_rest_hours }],
#   "productions": [{ name, product_id, qty, state, date_start, date_finished, date_deadline,
#                     workorders: [{ workcenter_id, sequence, date_start, date_finished, setup_minutes, minutes }] }],
#   "sale_lines": [{ order, customer, product_id, qty, date }], "purchase_lines": [{ order, vendor, product_id, qty, date }],
#   "productivity": [{ workcenter_id, product_id, date_start, date_end, qty }],
#   "meter_readings": [{ time, kwh }],
# }
# Datetimes are Odoo's: UTC, "YYYY-MM-DD HH:MM:SS" (or ISO). settings is the planner's settings in fabrik.json's shape.
import json
import sys
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

# Each price area's time zone, as on the server (eops/europa.py). Capacity entries are sent in the factory's local time.
TZ = {"DK1": "Europe/Copenhagen", "DK2": "Europe/Copenhagen", "DE": "Europe/Berlin", "NL": "Europe/Amsterdam", "BE": "Europe/Brussels",
      "FR": "Europe/Paris", "AT": "Europe/Vienna", "CH": "Europe/Zurich", "PL": "Europe/Warsaw", "IT": "Europe/Rome",
      "SE1": "Europe/Stockholm", "SE2": "Europe/Stockholm", "SE3": "Europe/Stockholm", "SE4": "Europe/Stockholm",
      "NO1": "Europe/Oslo", "NO2": "Europe/Oslo", "NO3": "Europe/Oslo", "NO4": "Europe/Oslo", "NO5": "Europe/Oslo",
      "FI": "Europe/Helsinki", "EE": "Europe/Tallinn", "LV": "Europe/Riga", "LT": "Europe/Vilnius", "ES": "Europe/Madrid",
      "PT": "Europe/Lisbon", "GR": "Europe/Athens", "CZ": "Europe/Prague", "SK": "Europe/Bratislava", "HU": "Europe/Budapest",
      "SI": "Europe/Ljubljana", "HR": "Europe/Zagreb", "RO": "Europe/Bucharest", "BG": "Europe/Sofia", "IT-CNOR": "Europe/Rome",
      "IT-CSUD": "Europe/Rome", "IT-SUD": "Europe/Rome", "IT-CALA": "Europe/Rome", "IT-SICI": "Europe/Rome", "IT-SARD": "Europe/Rome",
      "IE": "Europe/Dublin"}
AREAS = list(TZ)
# Odoo manufacturing order states: draft and confirmed can be moved; in progress is shown but left to the planner.
MOVABLE = ("draft", "confirmed")
STARTED = ("progress",)
# Moves and swaps. A split needs a new manufacturing order for the rest, which the module does not create.
KINDS = ["flyt", "byt"]


def to_utc(value):
    """An Odoo datetime (naive UTC string or datetime, or ISO with an offset) as an aware UTC datetime, or None."""
    if not value:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        s = str(value).replace("Z", "+00:00")
        dt = datetime.fromisoformat(s if "T" in s else s.replace(" ", "T"))
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def iso(value):
    dt = to_utc(value)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ") if dt else ""


def local(value, tz):
    dt = to_utc(value)
    return dt.astimezone(ZoneInfo(tz)) if dt and ZoneInfo else dt


def build_payload(data, settings, now=None):
    """The request for POST /api/bc/flytteforslag."""
    now = to_utc(now) or datetime.now(timezone.utc)
    area = (settings.get("omraade") or "DK1").upper()
    tz = TZ.get(area, "Europe/Copenhagen")
    products = {p["id"]: p for p in data.get("products", [])}
    wcs = {w["id"]: w for w in data.get("workcenters", [])}

    def item_no(pid):
        p = products.get(pid)
        return (p.get("code") or f"ID{pid}") if p else f"ID{pid}"

    def wc_no(wid):
        w = wcs.get(wid)
        return (w.get("code") or w.get("name") or f"WC{wid}") if w else f"WC{wid}"

    bom_of = {b["product_id"]: b for b in data.get("boms", [])}
    items, item_planning = [], []
    for p in products.values():
        no = item_no(p["id"])
        made = bool(p.get("made")) and p["id"] in bom_of
        items.append({"number": no, "displayName": p.get("name") or no, "type": "Inventory", "inventory": p.get("qty_available") or 0,
                      "unitCost": p.get("standard_price") or 0, "baseUnitOfMeasureCode": ""})
        lead = p.get("lead_days")
        item_planning.append({"number": no, "displayName": p.get("name") or no, "replenishmentSystem": "Prod. Order" if made else "Purchase",
                              "productionBomNumber": no if made else "", "routingNumber": no if made else "",
                              "safetyStockQuantity": p.get("safety_stock"), "leadTimeCalculation": f"{int(round(lead))}D" if lead else "",
                              "minimumOrderQuantity": p.get("min_qty") or 0, "vendorNumber": ""})

    routing_lines, bom_lines = [], []
    for b in data.get("boms", []):
        no = item_no(b["product_id"])
        for op in sorted(b.get("operations", []), key=lambda o: o.get("sequence") or 0):
            wc = wc_no(op["workcenter_id"])
            line = {"routingNumber": no, "versionCode": "", "operationNumber": str(op.get("sequence") or 10), "type": "Work Center",
                    "number": wc, "workCenterNumber": wc, "setupTime": op.get("setup_minutes") or 0, "setupTimeUnitOfMeasureCode": "MINUTES",
                    "runTime": op.get("minutes_per_unit") or 0, "runTimeUnitOfMeasureCode": "MINUTES"}
            if (op.get("kwh_per_unit") or 0) > 0:
                line["kwhPerUnit"] = op["kwh_per_unit"]
            if (op.get("setup_kwh") or 0) > 0:
                line["setupKwh"] = op["setup_kwh"]
            routing_lines.append(line)
        for i, l in enumerate(b.get("lines", [])):
            bom_lines.append({"productionBomNumber": no, "versionCode": "", "lineNumber": (i + 1) * 10000, "type": "Item",
                              "number": item_no(l["product_id"]), "quantityPer": l.get("qty_per_unit") or 0, "unitOfMeasureCode": "", "scrapPercent": 0})

    work_centers = [{"number": wc_no(w["id"]), "name": w.get("name") or wc_no(w["id"]), "capacity": 1, "efficiency": 100,
                     "unitOfMeasureCode": "MINUTES", "shopCalendarCode": ""} for w in wcs.values()]

    production_orders, routing = [], []
    for m in data.get("productions", []):
        if m.get("state") not in MOVABLE + STARTED:
            continue
        status = "Released" if m["state"] in STARTED else "Firm Planned"
        production_orders.append({"status": status, "number": m["name"], "description": products.get(m["product_id"], {}).get("name", ""),
                                  "sourceType": "Item", "sourceNumber": item_no(m["product_id"]), "quantity": m.get("qty") or 0,
                                  "startingDateTime": iso(m.get("date_start")), "endingDateTime": iso(m.get("date_finished")),
                                  "dueDate": iso(m.get("date_deadline"))[:10], "routingNumber": item_no(m["product_id"]), "locationCode": ""})
        for w in m.get("workorders", []):
            if not (w.get("date_start") and w.get("date_finished")):
                continue
            wc = wc_no(w["workcenter_id"])
            routing.append({"status": status, "prodOrderNumber": m["name"], "routingReferenceNumber": 0, "operationNumber": str(w.get("sequence") or 10),
                            "type": "Work Center", "number": wc, "workCenterNumber": wc, "startingDateTime": iso(w["date_start"]),
                            "endingDateTime": iso(w["date_finished"]), "setupTime": w.get("setup_minutes") or 0, "runTime": w.get("minutes") or 0})

    # What was actually run the last 30 days: the work centers' time logs, in the factory's local time.
    capacity = []
    for t in data.get("productivity", []):
        a, b = local(t.get("date_start"), tz), local(t.get("date_end"), tz)
        if not a or not b or b <= a or b - a > timedelta(days=1) or to_utc(t["date_start"]) < now - timedelta(days=30):
            continue
        capacity.append({"workCenterNumber": wc_no(t["workcenter_id"]), "itemNumber": item_no(t["product_id"]) if t.get("product_id") else "",
                         "postingDate": a.strftime("%Y-%m-%d"), "startingTime": a.strftime("%H:%M:%S"), "endingTime": b.strftime("%H:%M:%S"),
                         "outputQuantity": t.get("qty") or 0, "runTime": (b - a).total_seconds() / 60})

    sales = [{"orderNumber": s.get("order") or "", "customer": s.get("customer") or "", "itemNumber": item_no(s["product_id"]),
              "outstanding": s.get("qty") or 0, "shipmentDate": local(s.get("date"), tz).strftime("%Y-%m-%d") if s.get("date") else "", "orderDate": ""}
             for s in data.get("sale_lines", []) if (s.get("qty") or 0) > 0]
    purchases = [{"orderNumber": r.get("order") or "", "vendorNumber": r.get("vendor") or "", "itemNumber": item_no(r["product_id"]),
                  "outstanding": r.get("qty") or 0, "expectedReceiptDate": local(r.get("date"), tz).strftime("%Y-%m-%d") if r.get("date") else ""}
                 for r in data.get("purchase_lines", []) if (r.get("qty") or 0) > 0]

    # The work centers' energy fields, unless the settings name the line already.
    lines = dict(settings.get("linjer") or {})
    for w in wcs.values():
        e = {k: v for k, v in (("kw_i_drift", w.get("running_kw")), ("grund_kw", w.get("base_kw")), ("operatoerer", w.get("operators")),
                               ("min_drift_timer", w.get("min_run_hours")), ("min_hvile_timer", w.get("min_rest_hours"))) if v}
        if e:
            lines[wc_no(w["id"])] = {**e, **lines.get(wc_no(w["id"]), {})}
    indstillinger = {**settings, "linjer": lines, "omraade": area}
    if data.get("currency"):
        indstillinger["valuta"] = data["currency"]
    if data.get("eur_rate"):
        indstillinger["eur_kurs"] = data["eur_rate"]

    return {"version": 1, "firma": data.get("company") or "Odoo", "kilde": "Odoo", "typer": KINDS, "sprog": data.get("lang") or "en_US",
            "items": items, "itemPlanning": item_planning, "salesLines": sales, "purchaseLines": purchases,
            "vendors": [], "routingLines": routing_lines, "productionBomLines": bom_lines, "workCenters": work_centers,
            "productionOrders": production_orders, "prodOrderRoutingLines": routing, "capacityEntries": capacity,
            "meterReadings": data.get("meter_readings") or [], "indstillinger": indstillinger}


if __name__ == "__main__":
    inp = json.load(sys.stdin)
    json.dump(build_payload(inp["data"], inp.get("settings") or {}, inp.get("now")), sys.stdout, ensure_ascii=False)
