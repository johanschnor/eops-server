"""Monitor ERP (Monitor ERP System AB, widely used by Nordic manufacturers) as a source for EOPS, through Monitor's own
REST API. The connector reads what the Business Central extension sends and gives it the same shape (bcforslag.py), so
the engine, the calibration and Claude's tools work unchanged. Accepted moves are written back with Monitor's Replan.

  Login     POST /{sprog}/{firma}/login { Username, Password, ForceRelogin } → header X-Monitor-SessionId
  Reading   GET  /{sprog}/{firma}/api/v1/{Module}/{Entity}?$filter&$select&$expand&$orderby&$top&$skip
  Writing   POST /{sprog}/{firma}/api/v1/Manufacturing/ManufacturingOrders/Replan { Id, StartDate: { Value } }

Energy figures Monitor has no field for are the company's own extra fields (Common/ExtraFields):
  EOPSKWHSTK  decimal on the operation row: kWh per unit on that work center
  EOPSKWHOPS  decimal on the operation row: kWh per setup
  EOPSKW      decimal on the work center: running kW
  EOPSGRUNDKW decimal on the work center: base load kW
  EOPSOPERAT  decimal on the work center: operators per running hour
Monitor's certificate is usually self-signed: export it from the Monitor server and point MONITOR_CA_FIL at it.
"""
from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime
from urllib.parse import urlencode, urlsplit

import httpx

from .europa import omraade_tz
from .fetch import FetchError, Response
from .tid import _zone, iso as iso_ms, now_ms, parse_iso

HOUR = 3600 * 1000
DAY = 24 * HOUR
TICKS_PER_MIN = 600000000  # TimeSpan is sent as an Int64 of 100 ns ticks
FELTER = {"kwhStk": "EOPSKWHSTK", "kwhOpstilling": "EOPSKWHOPS", "kw": "EOPSKW", "grundKw": "EOPSGRUNDKW", "operatoerer": "EOPSOPERAT"}
MO_PLANLAGT, MO_STARTET = (1, 2), 3
MONITOR_TYPER = ["flyt", "byt"]  # a split needs a new order, which EOPS does not create in Monitor


class MonitorFejl(Exception):
    def __init__(self, msg, code, status=None):
        super().__init__(msg)
        self.code = code
        self.status = status


def _num(x):
    if x is None or x == "":
        return None
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def minutter(ts) -> float:
    """Minutes from a Monitor TimeSpan: ticks (number or numeric string) or "[d.]hh:mm:ss[.fff]"."""
    if ts is None or ts == "":
        return 0
    if isinstance(ts, (int, float)) or re.match(r"^-?\d+$", str(ts)):
        return float(ts) / TICKS_PER_MIN
    m = re.match(r"^(-)?(?:(\d+)\.)?(\d+):(\d+):(\d+(?:\.\d+)?)$", str(ts))
    if not m:
        return 0
    v = int(m[2] or 0) * 1440 + int(m[3]) * 60 + int(m[4]) + float(m[5]) / 60
    return -v if m[1] else v


def _monitor_fetch():
    """Monitor's own HTTP client: its certificate (MONITOR_CA_FIL) on top of the usual ones."""
    ca = os.environ.get("MONITOR_CA_FIL")
    client = httpx.Client(verify=ca if ca else True, follow_redirects=True)

    def fetch(url, method="GET", headers=None, body=None, timeout=60):
        try:
            r = client.request(method, url, headers=headers, content=body, timeout=timeout)
        except httpx.HTTPError as e:
            why = str(e) or e.__class__.__name__
            hint = " Peg MONITOR_CA_FIL på Monitors certifikat." if re.search(r"CERT|certificate|SELF_SIGNED|verify", why, re.I) else ""
            o = urlsplit(url)
            raise MonitorFejl(f"Monitor svarer ikke på {o.scheme}://{o.netloc} ({why}).{hint}", "monitor_net") from e
        return Response(r.status_code, r.content, dict(r.headers))
    return fetch


class MonitorKlient:
    """A Monitor API client. url: https://host:8001, sprog: "sv"/"da"/"en", firma: "001.1"."""

    def __init__(self, url, firma, bruger, kode, sprog="sv", fetch=None, side_str=500):
        if not url or not firma or not bruger or not kode:
            raise MonitorFejl("Monitor mangler MONITOR_URL, MONITOR_FIRMA, MONITOR_BRUGER eller MONITOR_KODE.", "monitor_opsaetning")
        self.base = f"{str(url).rstrip('/')}/{sprog}/{firma}"
        self._bruger, self._kode = bruger, kode
        self.fetch = fetch or _monitor_fetch()
        self.side_str = side_str
        self.session = None
        self._lock = threading.Lock()

    def login(self):
        with self._lock:
            r = self.fetch(f"{self.base}/login", method="POST", headers={"content-type": "application/json", "accept": "application/json"},
                           body=json.dumps({"Username": self._bruger, "Password": self._kode, "ForceRelogin": True}).encode(), timeout=30)
            if not r.ok:
                raise MonitorFejl(f"Monitor afviste login (HTTP {r.status}): {r.text()[:200]}", "monitor_login")
            try:
                b = r.json()
            except ValueError:
                b = {}
            if (b or {}).get("MfaToken"):
                raise MonitorFejl("Monitor-brugeren kræver tofaktorlogin. Brug en API-bruger uden tofaktor.", "monitor_login")
            s = r.headers.get("x-monitor-sessionid")
            if not s:
                raise MonitorFejl("Monitor sendte ingen X-Monitor-SessionId.", "monitor_login")
            self.session = s

    def call(self, path, method="GET", body=None, retry=True):
        if not self.session:
            self.login()
        used = self.session
        headers = {"accept": "application/json", "x-monitor-sessionid": used}
        if body is not None:
            headers["content-type"] = "application/json"
        r = self.fetch(f"{self.base}/api/v1/{path}", method=method, headers=headers, body=body, timeout=60)
        if r.status in (401, 403) and retry:
            if self.session == used:
                self.session = None
            return self.call(path, method, body, False)
        if not r.ok:
            raise MonitorFejl(f"Monitor {method} {path.split('?')[0]}: HTTP {r.status} {r.text()[:300]}", "monitor_fejl", r.status)
        return None if r.status == 204 else r.json()

    def alle(self, entity, filter=None, select=None, expand=None) -> list:
        """All rows of an entity, page by page (ordered by Id, so paging is stable)."""
        out, skip = [], 0
        while True:
            q = {"$orderby": "Id", "$top": str(self.side_str), "$skip": str(skip)}
            if filter:
                q["$filter"] = filter
            if select:
                q["$select"] = select
            if expand:
                q["$expand"] = expand
            rows = self.call(f"{entity}?{urlencode(q)}")
            lst = rows if isinstance(rows, list) else (rows or {}).get("value") or []
            out.extend(lst)
            if len(lst) < self.side_str:
                return out
            skip += self.side_str

    def kommando(self, path, body):
        return self.call(path, "POST", json.dumps(body).encode())


def monitor_klient(cfg: dict, fetch=None) -> MonitorKlient:
    return MonitorKlient(cfg.get("url"), cfg.get("firma"), cfg.get("bruger"), cfg.get("kode"), cfg.get("sprog") or "sv", fetch)


def _local(ms, tz) -> datetime:
    return datetime.fromtimestamp(ms / 1000, _zone(tz))


def _iso(x) -> str:
    t = parse_iso(x) if x else None
    return iso_ms(t) if t is not None else ""


def hent_fra_monitor(klient: MonitorKlient, indstillinger=None, now=None, firma="Monitor ERP") -> dict:
    """Reads Monitor and returns { body, kort, hentet }: body in the Business Central extension's shape, kort maps
    manufacturing order numbers to Monitor's ids and statuses, for writing back."""
    indstillinger = indstillinger or {}
    now = now if now is not None else now_ms()
    tz = omraade_tz(indstillinger.get("omraade") or "DK1")
    parts = klient.alle("Inventory/Parts", filter="Status lt 9", expand="PartPlanningInformations")
    preps = klient.alle("Manufacturing/Preparations", expand="Operations,Materials")
    wcs = klient.alle("Manufacturing/WorkCenters")
    mos = klient.alle("Manufacturing/ManufacturingOrders", filter="Status eq 1 or Status eq 2 or Status eq 3 or Status eq 4", expand="Operations")
    salg = klient.alle("Sales/CustomerOrderRows", filter="RestQuantity gt 0 and Status lt 9 and OrderRowType eq 1")
    koeb = klient.alle("Purchase/PurchaseOrderRows", filter="RestQuantity gt 0 and RowStatus lt 8")
    lokationer = klient.alle("Inventory/PartLocations", select="PartId,Balance")
    felter = klient.alle("Common/ExtraFields", filter=" or ".join(f"Identifier eq '{f}'" for f in FELTER.values()))
    leverandoerer = klient.alle("Purchase/Suppliers", select="Id,SupplierCode,Name")

    part_no = {str(p.get("Id")): p.get("PartNumber") for p in parts}
    wc_no = {str(w.get("Id")): w.get("Number") for w in wcs}
    extra = {}
    for f in felter:
        if _num(f.get("DecimalValue")) is not None:
            extra[f"{f.get('Identifier')}:{f.get('ParentId')}"] = _num(f.get("DecimalValue"))

    def ext(i, parent):
        return extra.get(f"{i}:{parent}")

    balance: dict = {}
    for l in lokationer:
        balance[str(l.get("PartId"))] = balance.get(str(l.get("PartId")), 0) + (_num(l.get("Balance")) or 0)
    prep_of = {str(p.get("Id")): p for p in preps}

    items = [{"number": p.get("PartNumber"), "displayName": p.get("Description") or p.get("PartNumber"), "type": "Inventory",
              "inventory": balance.get(str(p.get("Id")), 0), "unitCost": _num(p.get("StandardPrice")) or 0, "baseUnitOfMeasureCode": ""} for p in parts]
    item_planning = []
    for p in parts:
        made = _num(p.get("Type")) == 1 and p.get("PreparationId") is not None and str(p.get("PreparationId")) in prep_of
        pl = (p.get("PartPlanningInformations") or [{}])[0] or {}
        lead = round(minutter(pl.get("LeadTime")) / 1440) if pl.get("LeadTime") is not None else None
        item_planning.append({"number": p.get("PartNumber"), "displayName": p.get("Description") or p.get("PartNumber"), "replenishmentSystem": "Prod. Order" if made else "Purchase",
                              "productionBomNumber": p.get("PartNumber") if made else "", "routingNumber": p.get("PartNumber") if made else "",
                              "safetyStockQuantity": _num(pl.get("SafetyStock")), "leadTimeCalculation": f"{lead}D" if lead else "",
                              "minimumOrderQuantity": _num(pl.get("MinQuantity")) or 0, "vendorNumber": ""})
    routing_lines, bom_lines = [], []
    for p in parts:
        prep = prep_of.get(str(p.get("PreparationId"))) if _num(p.get("Type")) == 1 and p.get("PreparationId") is not None else None
        if not prep:
            continue
        for o in prep.get("Operations") or []:
            wc = wc_no.get(str(o.get("WorkCenterId"))) or str(o.get("WorkCenterId"))
            kwh, setup_kwh = ext(FELTER["kwhStk"], o.get("Id")), ext(FELTER["kwhOpstilling"], o.get("Id"))
            row = {"routingNumber": p.get("PartNumber"), "versionCode": "", "operationNumber": str(o.get("OperationNumber")), "type": "Work Center", "number": wc,
                   "workCenterNumber": wc, "setupTime": minutter(o.get("SetupTime")), "setupTimeUnitOfMeasureCode": "MINUTES",
                   "runTime": minutter(o.get("UnitTime")), "runTimeUnitOfMeasureCode": "MINUTES"}
            if kwh and kwh > 0:
                row["kwhPerUnit"] = kwh
            if setup_kwh and setup_kwh > 0:
                row["setupKwh"] = setup_kwh
            routing_lines.append(row)
        for i, m in enumerate(prep.get("Materials") or []):
            if m.get("IsForCalculationOnly"):
                continue
            bom_lines.append({"productionBomNumber": p.get("PartNumber"), "versionCode": "", "lineNumber": _num(m.get("RowIndex")) if _num(m.get("RowIndex")) is not None else i,
                              "type": "Item", "number": part_no.get(str(m.get("PartId"))) or str(m.get("PartId")), "quantityPer": _num(m.get("Quantity")) or 0,
                              "unitOfMeasureCode": "", "scrapPercent": _num(m.get("ExtraPercent")) or 0})
    work_centers = [{"number": w.get("Number"), "name": w.get("Description") or w.get("Number"), "capacity": _num(w.get("NumberOfPlanningUnits")) or 1,
                     "efficiency": 100, "unitOfMeasureCode": "MINUTES", "shopCalendarCode": ""} for w in wcs]

    def iso_dato(ms):
        return _local(ms, tz).strftime("%Y-%m-%d")

    def iso_tid(ms):
        return _local(ms, tz).strftime("%H:%M:%S")

    kort = {}
    aktive = [m for m in mos if _num(m.get("Status")) in (*MO_PLANLAGT, MO_STARTET)]
    production_orders = []
    for m in aktive:
        kort[m.get("OrderNumber")] = {"id": m.get("Id"), "status": int(_num(m.get("Status")))}
        pno = part_no.get(str(m.get("PartId")))
        rest = _num(m.get("RestQuantity"))
        production_orders.append({"status": "Released" if _num(m.get("Status")) == MO_STARTET else "Firm Planned", "number": m.get("OrderNumber"), "description": pno or "",
                                  "sourceType": "Item", "sourceNumber": pno or str(m.get("PartId")),
                                  "quantity": rest if rest is not None else (_num(m.get("PlannedQuantity")) or 0),
                                  "startingDateTime": _iso(m.get("StartDate")), "endingDateTime": _iso(m.get("FinishDate")),
                                  "dueDate": iso_dato(parse_iso(m["FinishDate"])) if m.get("FinishDate") else "", "routingNumber": pno or "", "locationCode": ""})
    por = []
    for m in aktive:
        for o in m.get("Operations") or []:
            wc = wc_no.get(str(o.get("WorkCenterId"))) or ""
            por.append({"status": "Released" if _num(m.get("Status")) == MO_STARTET else "Firm Planned", "prodOrderNumber": m.get("OrderNumber"), "routingReferenceNumber": 0,
                        "operationNumber": str(o.get("OperationNumber")), "type": "Work Center", "number": wc, "workCenterNumber": wc,
                        "startingDateTime": _iso(o.get("PlannedStartDate")), "endingDateTime": _iso(o.get("PlannedFinishDate")),
                        "setupTime": minutter(o.get("PlannedSetupTime")), "runTime": minutter(o.get("PlannedUnitTime"))})
    capacity = []
    for m in mos:
        for o in m.get("Operations") or []:
            if not o.get("ActualStartDate") or not o.get("ActualFinishDate"):
                continue
            a, b = parse_iso(o["ActualStartDate"]), parse_iso(o["ActualFinishDate"])
            if a is None or b is None or not b > a or a < now - 30 * DAY or b - a > DAY:
                continue
            capacity.append({"workCenterNumber": wc_no.get(str(o.get("WorkCenterId"))) or "",
                             "itemNumber": part_no.get(str(o.get("PartId") if o.get("PartId") is not None else m.get("PartId"))) or "",
                             "postingDate": iso_dato(a), "startingTime": iso_tid(a), "endingTime": iso_tid(b),
                             "outputQuantity": _num(o.get("ReportedQuantity")) or 0, "runTime": (b - a) / 60000})
    sales = [{"orderNumber": str(s.get("ParentOrderId")), "customer": "", "itemNumber": part_no.get(str(s.get("PartId"))) or str(s.get("PartId")),
              "outstanding": _num(s.get("RestQuantity")) or 0, "shipmentDate": iso_dato(parse_iso(s["DeliveryDate"])) if s.get("DeliveryDate") else "", "orderDate": ""} for s in salg]
    purchases = [{"orderNumber": str(r.get("ParentOrderId")), "vendorNumber": "", "itemNumber": part_no.get(str(r.get("PartId"))) or str(r.get("PartId")),
                  "outstanding": _num(r.get("RestQuantity")) or 0, "expectedReceiptDate": iso_dato(parse_iso(r["DeliveryDate"])) if r.get("DeliveryDate") else ""} for r in koeb]
    vendors = [{"number": s.get("SupplierCode"), "displayName": s.get("Name")} for s in leverandoerer]
    linjer = dict(indstillinger.get("linjer") or {})
    for w in wcs:
        kw, grund, op = ext(FELTER["kw"], w.get("Id")), ext(FELTER["grundKw"], w.get("Id")), ext(FELTER["operatoerer"], w.get("Id"))
        if kw is None and grund is None and op is None:
            continue
        x = {}
        if kw is not None:
            x["kw_i_drift"] = kw
        if grund is not None:
            x["grund_kw"] = grund
        if op is not None:
            x["operatoerer"] = op
        linjer[w.get("Number")] = {**x, **(linjer.get(w.get("Number")) or {})}
    body = {"version": 1, "firma": firma, "kilde": "Monitor ERP", "items": items, "itemPlanning": item_planning, "salesLines": sales, "purchaseLines": purchases,
            "vendors": vendors, "routingLines": routing_lines, "productionBomLines": bom_lines, "workCenters": work_centers, "productionOrders": production_orders,
            "prodOrderRoutingLines": por, "capacityEntries": capacity, "indstillinger": {**indstillinger, "linjer": linjer}}
    return {"body": body, "kort": kort, "hentet": iso_ms(now)}


def skriv_forslag(klient: MonitorKlient, forslag: dict, kort: dict) -> dict:
    """Writes an accepted suggestion back to Monitor: each moved order is replanned from its new start, and Monitor
    recalculates its finish and operations. Started orders are left to the planner."""
    for c in forslag.get("ændringer") or []:
        if c.get("ny_ordre"):
            return {"ok": False, "besked": "En deling kræver en ny produktionsordre, og den oprettes ikke i Monitor. Del ordren selv."}
        k = kort.get(c.get("produktionsordre"))
        if not k:
            return {"ok": False, "besked": f"Ordre {c.get('produktionsordre')} findes ikke længere i Monitor. Hent forslag igen."}
        if k["status"] == MO_STARTET:
            return {"ok": False, "besked": f"Ordre {c.get('produktionsordre')} er startet i Monitor og flyttes ikke automatisk."}
    ordrer = []
    for c in forslag.get("ændringer") or []:
        k = kort[c["produktionsordre"]]
        klient.kommando("Manufacturing/ManufacturingOrders/Replan", {"Id": k["id"], "StartDate": {"Value": c["ny_start"]}, "FinishDate": {"Value": None}})
        ordrer.append({"ordre": c["produktionsordre"], "ny_start": c["ny_start"]})
    return {"ok": True, "ordrer": ordrer}


def monitor_fra_miljoe(env=None):
    """The Monitor settings from the environment, or None when Monitor is not set up."""
    env = env if env is not None else os.environ
    if not env.get("MONITOR_URL"):
        return None
    return {"url": env["MONITOR_URL"], "sprog": env.get("MONITOR_SPROG") or "sv", "firma": env.get("MONITOR_FIRMA"),
            "bruger": env.get("MONITOR_BRUGER"), "kode": env.get("MONITOR_KODE")}
