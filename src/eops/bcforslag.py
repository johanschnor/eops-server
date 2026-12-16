"""Move suggestions for an ERP extension that sends its own data ("the ERP sends, the server answers"). The Business
Central extension, the Odoo module and the Monitor ERP client collect the same rows and post them here. Nothing is
stored: the factory is built, priced with the area's hourly prices and CO₂, the planner's production orders become the
baseline, and the moves go back.

Payload: { version, firma, kilde, sprog, items, salesLines, purchaseLines, vendors, itemPlanning, productionBomLines,
  routingLines, workCenters, productionOrders, prodOrderRoutingLines, capacityEntries, meterReadings, indstillinger }.
indstillinger has the shape of fabrik.json (navn, skift, loen, lager, afsendelse_kl, linjer: { <work center>:
{ kw_i_drift, grund_kw, operatoerer } }, varer, prisaftale, mandskab, prioritet) plus adresse, tarifniveau, maks,
vindue_timer, frys_timer, and outside Denmark omraade (price area), valuta, eur_kurs and egen_tarif.
"""
from __future__ import annotations

import os
import re

from . import eloverblik
from ._js import jsround, roundn
from .basisplanerp import basisplan_fra_produktionsordrer
from .energi import AREAS, with_real_energy
from .europa import omraade_tz
from .fabrikfraerp import byg_fabrik_fra_erp
from .flytteforslag import flytteforslag, offentligt
from .kalibrering import anvend_kalibrering, estimer_linjefaktorer, glat_kalibrering, linje_kwh_fra_kapacitet
from .mandskab import anvend_mandskab
from .prisaftale import anvend_prisaftale
from .tid import imorgen_i, iso, lokal_dato, now_ms, parse_iso
from .valuta import omregning

LISTS = ["items", "salesLines", "purchaseLines", "vendors", "itemPlanning", "productionBomLines", "routingLines", "workCenters",
         "productionOrders", "prodOrderRoutingLines", "capacityEntries", "meterReadings"]
MAX_ROWS = 50000
HOUR = 3600 * 1000


def omraade_fra_postnummer(pn) -> str:
    """"DK1" for Jutland and Funen (postcodes 5000–9999), "DK2" for Zealand, the islands and Bornholm."""
    try:
        return "DK1" if float(pn) >= 5000 else "DK2"
    except (TypeError, ValueError):
        return "DK2"


def tjek_indhold(body) -> str | None:
    """Checks the payload's shape. Gives None when it can be used, else what is wrong."""
    if not isinstance(body, dict):
        return "Indholdet skal være et JSON-objekt."
    for k in LISTS:
        if body.get(k) is not None and not isinstance(body[k], list):
            return f"{k} skal være en liste."
        if len(body.get(k) or []) > MAX_ROWS:
            return f"{k} har mere end {MAX_ROWS} rækker."
    if not body.get("productionOrders"):
        return "Ingen produktionsordrer: der er intet at flytte."
    if body.get("indstillinger") is not None and not isinstance(body["indstillinger"], dict):
        return "indstillinger skal være et objekt."
    return None


def maaler_fra_aflaesninger(rows):
    """A meter function from readings the ERP sends ([{ time, kwh }], one row per hour or quarter), summed per UTC hour."""
    m: dict = {}
    for r in rows or []:
        t = parse_iso(r.get("time"))
        try:
            kwh = float(r.get("kwh"))
        except (TypeError, ValueError):
            continue
        if t is None:
            continue
        h = t - (t % HOUR)
        m[h] = m.get(h, 0) + kwh
    return lambda frm, to: {k: v for k, v in m.items() if frm <= k < to}


def eloverblik_maaler(refresh_token, fetch=None):
    """A meter function from an Eloverblik refresh token: the company's metered kWh per hour, all metering points summed."""
    def maal(frm, to):
        token = eloverblik.data_token(refresh_token, fetch=fetch)
        ids = [m["id"] for m in eloverblik.maalepunkter(token, fetch=fetch)]
        rows = eloverblik.timeserier(token, ids, lokal_dato(frm), lokal_dato(to + 24 * HOUR), fetch=fetch)
        m: dict = {}
        for r in rows:
            t = parse_iso(r["hour_utc"])
            m[t] = m.get(t, 0) + r["kwh"]
        return m
    return maal


SETTINGS_ERRORS = {"mangler_entsoe", "ukendt_valuta", "ugyldig_tarif", "ukendt_område"}


def fabrik_fra_bc(body, fetch=None, lookup_fetch=None, now=None, dato=None, maaler_fn=None, kalibrering=None, laer=True) -> dict:
    """The factory from the posted data, priced and with the planner's production orders as the baseline. Returns
    { fejl } (an answer to send as it is) or { real, built, bp, svar, dato, laering }."""
    now = now if now is not None else now_ms()
    fejl = tjek_indhold(body)
    if fejl:
        return {"fejl": {"status": "fejl", "besked": fejl}}
    svar = body.get("indstillinger") or {}
    ext = {k: body.get(k) or [] for k in ("itemPlanning", "productionBomLines", "routingLines", "workCenters", "productionOrders", "prodOrderRoutingLines")}
    snap = {"hentet": iso(now), "items": body.get("items") or [], "salesLines": body.get("salesLines") or [], "purchaseLines": body.get("purchaseLines") or [],
            "vendors": body.get("vendors") or [], "output": [], "extension": ext}
    # The price area: as set in the ERP; in Denmark without one, from the address's postcode (DK1 west of the Great Belt).
    m = re.search(r"\b(\d{4})\b(?!.*\b\d{4}\b)", svar.get("adresse") or "")
    # Business Central's enum names cannot hold a hyphen, so it sends IT_CNOR for IT-CNOR.
    area = str(svar["omraade"]).upper().replace("_", "-") if svar.get("omraade") else omraade_fra_postnummer(m[1]) if m else "DK1"
    if area not in AREAS:
        return {"fejl": {"status": "fejl", "besked": f"Ukendt prisområde {svar.get('omraade')}. Brug {', '.join(AREAS)}."}}
    dk = area.startswith("DK")
    erp = str(body.get("kilde") or "Business Central")[:40]
    tz = omraade_tz(area)
    dato = dato or imorgen_i(tz, now)
    built = byg_fabrik_fra_erp(snap, svar, start=dato, tz=tz)
    if not built["factory"]:
        return {"fejl": {"status": "mangler", "besked": " ".join(built["mangler"]), "mangler": built["mangler"]}}
    if maaler_fn is None and body.get("meterReadings"):
        maaler_fn = maaler_fra_aflaesninger(body["meterReadings"])
    try:
        real = with_real_energy(built["factory"], area=area, valuta=svar.get("valuta") or None, eur_kurs=svar.get("eur_kurs"), erp=erp,
                                egen_tarif=svar.get("egen_tarif") or None, adresse=(svar.get("adresse") or None) if dk else None,
                                tarifniveau=svar.get("tarifniveau") or "B lav", fetch=fetch, lookup_fetch=lookup_fetch, eloverblik_token=None)
    except Exception as e:  # noqa: BLE001
        code = getattr(e, "code", None)
        if code in SETTINGS_ERRORS:
            return {"fejl": {"status": "fejl", "kode": code, "besked": str(e)}}
        raise
    laering = {"status": "ingen_kørsler" if maaler_fn else "ingen_måler"}
    kal = kalibrering
    if laer and maaler_fn and body.get("capacityEntries"):
        try:
            model = linje_kwh_fra_kapacitet(body["capacityEntries"], built["factory"])
            ts = list(model)
            maalt = maaler_fn(min(ts), max(ts) + HOUR) if ts else {}
            est = estimer_linjefaktorer(maalt, model)
            kal = glat_kalibrering(kalibrering, est, now)
            laering = {"status": "lært" if est["brugbar"] else "ikke_nok_data", "estimat": est, "gemt": kal}
        except Exception as err:  # noqa: BLE001
            laering = {"status": "fejl", "besked": f"Måleren kunne ikke læses: {err}"}
    anvend_kalibrering(real, kal)
    anvend_prisaftale(real, svar.get("prisaftale"))
    anvend_mandskab(real, svar.get("mandskab"))
    real["prioritet"] = "pris" if svar.get("prioritet") == "pris" else "co2"
    bp = basisplan_fra_produktionsordrer(real, ext)
    if not bp["plan"]:
        return {"fejl": {"status": "ingen_ordrer", "besked": "Ingen af produktionsordrerne ligger inden for de næste 14 dage på en linje, planen kender.",
                         "produktionsordrer": bp["ordrer"], "noter": bp["noter"], "mangler": built["mangler"]}}
    return {"real": real, "built": built, "bp": bp, "svar": svar, "dato": dato, "laering": laering}


def _num_or(v, default):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    return x if x == x and x else default


def forslag_fra_bc(body, typer=None, kurs_fetch=None, **opts) -> dict:
    """The moves for the posted data. Returns { status, … } as the extension shows it."""
    now = opts.get("now") if opts.get("now") is not None else now_ms()
    opts["now"] = now
    kinds = ["flyt", "byt", "del"]
    asked = typer if typer is not None else ([t for t in body.get("typer") if t in kinds] if isinstance((body or {}).get("typer"), list) else None)
    typer = asked if asked else None
    f = fabrik_fra_bc(body, **opts)
    if "fejl" in f:
        return f["fejl"]
    real, built, bp, svar, dato, laering = f["real"], f["built"], f["bp"], f["svar"], f["dato"], f["laering"]
    maks = int(min(20, max(1, _num_or(svar.get("maks"), 5))))
    vindue = int(min(168, max(1, _num_or(svar.get("vindue_timer"), 48))))
    # The smallest saving worth suggesting is 50 kr., in the company's currency (about 7 EUR).
    if real.get("valuta") and real["valuta"] != "DKK":
        kurs = omregning("DKK", real["valuta"], eur_kurs=svar.get("eur_kurs"), erp=str(body.get("kilde") or "Business Central")[:40],
                         fetch=kurs_fetch or opts.get("fetch"))["kurs"]
        min_kr = jsround(50 * kurs * 100) / 100
    else:
        min_kr = 50
    sprog = "en" if body.get("sprog") and not re.match(r"^da", str(body["sprog"]), re.I) else "da"
    # Frozen zone: the first hours of the plan (from midnight tomorrow) that no move may touch. From the request
    # (frys_timer), else EOPS_FRYS_TIMER, else none: released orders are locked either way.
    raw = svar.get("frys_timer") if svar.get("frys_timer") is not None else os.environ.get("EOPS_FRYS_TIMER", 0)
    try:
        frys = int(min(72, max(0, jsround(float(raw)))))
    except (TypeError, ValueError):
        frys = 0
    ff = flytteforslag(real, bp["plan"], prioritet=real["prioritet"], maks=maks, vindue=vindue, min_kr=min_kr, sprog=sprog, frys=frys,
                       blokeret=bp["blokeret"], typer=typer)
    energi = real.get("energi") or {}
    priser = {"kilde": energi.get("kilde"), "tarif": (energi.get("tarif") or {}).get("kilde"), "prognose": bool(energi.get("prognose")), "valutakurs": energi.get("valuta")}
    if energi.get("prisaftale"):
        priser["prisaftale"] = energi["prisaftale"]["type"]
    return {
        "status": "ok", "dato": dato, "prioritet": real["prioritet"], "beregnet": iso(now),
        "forslag": [offentligt(x) for x in ff["forslag"]],
        "samlet": {"sparer_kr": ff["samlet"]["sparer_kr"], "sparer_co2_kg": ff["samlet"]["sparer_co2_kg"], "flytninger": ff["samlet"]["flytninger"]},
        "produktionsordrer": bp["ordrer"], "noter": bp["noter"],
        "antagelser": built["antagelser"], "mangler": built["mangler"],
        "kalibrering": {**laering, **({"anvendt": real["kalibrering"]["faktorer"]} if real.get("kalibrering") else {})},
        "område": real["area"], "valuta": real["valuta"], "priser": priser,
    }
