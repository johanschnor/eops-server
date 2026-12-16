"""Electricity spot price and CO₂ per hour for every price area EOPS knows: Denmark (DK1, DK2) from Energinet's Energi
Data Service, the other EU price zones, Norway and Switzerland from Energy-Charts or ENTSO-E (europa.py). For Denmark:
  DayAheadPrices  spot price per 15 minutes (DKK/MWh), from 1 October 2025
  Elspotprices    spot price per hour (DKK/MWh), before that
  CO2Emis         measured CO₂ intensity per 5 minutes (g/kWh)
  CO2EmisProg     Energinet's forecast of the same, for today and tomorrow
Everything is averaged to whole UTC hours. Spot prices are without grid tariff, taxes and VAT, in the area's own
currency (DKK for Denmark, EUR elsewhere) until with_real_energy converts them to the company's. Hours that are not
published yet are forecast from earlier years and recent weeks (prisprognose.py), and every hour says where its number
comes from. No key is needed for Energinet and Energy-Charts. Energinet answers 429 when called too often, so calls go
one at a time, at least 1.5 seconds apart against the real API, and a 429 is retried after the wait it asks for.
"""
from __future__ import annotations

import json
import math
import os
import threading
import time
import weakref
from datetime import datetime, timezone
from urllib.parse import urlencode

from . import eloverblik
from ._js import jsround, roundn
from .europa import OMRAADER, co2_eu_per_hour, er_europa_omraade, kilde_navn, maalt_co2_per_hour, spot_eur_per_hour
from .fetch import default_fetch
from .nettarif import egen_tarif as lav_egen_tarif, tarif_for_adresse, tarif_fra_eloverblik
from .prisprognose import TS_GRAENSE, backtest, forecast
from .tid import iso, parse_iso
from .valuta import omregning

HOUR = 3600 * 1000
DAY = 24 * HOUR
WEEK = 7 * DAY
YEAR52 = 52 * WEEK
DAYAHEAD_FROM = parse_iso("2025-09-30T22:00:00Z")
DK_AREAS = ["DK1", "DK2"]
AREAS = DK_AREAS + list(OMRAADER)


def _base():
    return (os.environ.get("ENERGINET_API_URL") or "https://api.energidataservice.dk/dataset").rstrip("/")


def er_dk(a) -> bool:
    return a in DK_AREAS


def omraade_valuta(a) -> str:
    """The currency the area's spot prices are in."""
    return "DKK" if er_dk(a) else "EUR"


class EnergiFejl(Exception):
    def __init__(self, msg, code, **extra):
        super().__init__(msg)
        self.code = code
        self.extra = extra


def _now_ms() -> int:
    return int(time.time() * 1000)


_q_lock = threading.Lock()
_last_call = 0.0
stats = {"calls": 0}
MIN_GAP_S = 1.5


def _get(dataset, params, fetch, max_wait_seconds=20):
    global _last_call
    q = urlencode({"timezone": "UTC", **params})
    url = f"{_base()}/{dataset}?{q}"
    with _q_lock:
        for attempt in range(1, 4):
            if fetch is default_fetch:
                wait = _last_call + MIN_GAP_S - time.time()
                if wait > 0:
                    time.sleep(wait)
                _last_call = time.time()
            stats["calls"] += 1
            res = fetch(url, timeout=60)
            if res.status == 429 and attempt < 3:
                try:
                    text = res.text()
                except Exception:  # noqa: BLE001
                    text = ""
                import re
                m = re.search(r"try again in\s+(\d+)", text, re.I)
                try:
                    s = float(res.headers.get("retry-after") or 0)
                except ValueError:
                    s = 0
                s = s or (float(m[1]) if m else 0) or 30
                if s > max_wait_seconds:
                    raise EnergiFejl(f"Energinet beder om en pause på {int(s) if float(s).is_integer() else s} sekunder", "energinet_pause")
                time.sleep(s)
                continue
            if not res.ok:
                raise EnergiFejl(f"Energinet {dataset} svarede {res.status}", "energinet_fejl")
            return res.json().get("records") or []
    return []


def _iso16(t: int) -> str:
    return datetime.fromtimestamp(t / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M")


def _hour_key(s: str) -> int:
    t = parse_iso(s if s.endswith("Z") else s + "Z")
    return t - (t % HOUR)


def _hourly(records, time_field, value_field, scale=1.0) -> dict:
    """Averages records into whole hours: {hour ms: mean of field}."""
    acc: dict = {}
    for r in records:
        if r.get(time_field) is None or r.get(value_field) is None:
            continue
        try:
            v = float(r[value_field])
        except (TypeError, ValueError):
            continue
        if not math.isfinite(v):
            continue
        a = acc.setdefault(_hour_key(r[time_field]), [0.0, 0])
        a[0] += v * scale
        a[1] += 1
    return {k: s / n for k, (s, n) in acc.items()}


_caches: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()
_cache_lock = threading.Lock()


def _chunked(dataset, time_field, value_field, area, frm, to, days, fetch, max_wait_seconds):
    """Fetches in chunks aligned since 1970, so overlapping requests reuse them. Chunks that ended more than 3 days ago
    are final and kept in memory (per fetch function); newer chunks for 10 minutes."""
    with _cache_lock:
        cache = _caches.get(fetch)
        if cache is None:
            cache = {}
            _caches[fetch] = cache
    size, out = days * DAY, []
    c = (frm // size) * size
    while c < to:
        key = f"{dataset}|{area}|{c}"
        hit = cache.get(key)
        recs = hit["recs"] if hit and hit["until"] > _now_ms() else None
        if recs is None:
            # limit=0 returns every row, and only the two columns used are sent, so one call covers a whole chunk.
            recs = _get(dataset, {"start": _iso16(c), "end": _iso16(c + size), "filter": json.dumps({"PriceArea": [area]}, separators=(",", ":")),
                                  "columns": f"{time_field},{value_field}", "sort": f"{time_field} ASC", "limit": "0"}, fetch, max_wait_seconds)
            cache[key] = {"recs": recs, "until": math.inf if c + size < _now_ms() - 3 * DAY else _now_ms() + 10 * 60000}
        for r in recs:
            t = _hour_key(r[time_field])
            if frm <= t < to:
                out.append(r)
        c += size
    return out


# A self-hosted EOPS server keeps the history itself, in EOPS_DATA_DIR/historik: what was fetched once is kept, and
# only the hours outside what the file covers are fetched. The last two hours are left for the next call, because
# measurements are published with a delay.
_file_locks: dict = {}


def _lokal_historik() -> bool:
    return bool(os.environ.get("EOPS_DATA_DIR"))


def _cached_history(kind, area, frm, to, fetch_range) -> dict:
    d = os.path.join(os.environ["EOPS_DATA_DIR"], "historik")
    fil = os.path.join(d, f"{kind}-{area}.json")
    lock = _file_locks.setdefault(fil, threading.Lock())
    with lock:
        try:
            with open(fil, encoding="utf-8") as fh:
                c = json.load(fh)
        except (OSError, ValueError):
            c = {"fra": None, "til": None, "timer": {}}
        cut = min(to, _now_ms() - 2 * HOUR)
        spans = []
        if c["fra"] is None:
            spans.append((frm, cut))
        else:
            if frm < c["fra"]:
                spans.append((frm, c["fra"]))
            if cut > c["til"]:
                spans.append((c["til"], cut))
        fetched = False
        for a, b in spans:
            if b <= a:
                continue
            for t, v in fetch_range(a, b).items():
                c["timer"][str(t)] = v
            c["fra"] = a if c["fra"] is None else min(c["fra"], a)
            c["til"] = b if c["til"] is None else max(c["til"], b)
            fetched = True
        if spans and fetched:
            os.makedirs(d, exist_ok=True)
            with open(fil + ".tmp", "w", encoding="utf-8") as fh:
                json.dump(c, fh)
            os.replace(fil + ".tmp", fil)
        out = {int(t): v for t, v in c["timer"].items() if frm <= int(t) < to}
    # Hours after the cut (the newest) are fetched fresh, not kept.
    if to > cut:
        out.update(fetch_range(max(frm, cut), to))
    return out


def history_spot(area, frm, to, fetch=None, max_wait_seconds=20) -> dict:
    """History for the forecast: kept in EOPS_DATA_DIR when set."""
    fetch = fetch or default_fetch
    if _lokal_historik():
        return _cached_history("spot", area, frm, to, lambda a, b: spot_per_hour(area, a, b, fetch, max_wait_seconds))
    return spot_per_hour(area, frm, to, fetch, max_wait_seconds)


def history_co2(area, frm, to, fetch=None, max_wait_seconds=20) -> dict:
    fetch = fetch or default_fetch
    if _lokal_historik():
        return _cached_history("co2", area, frm, to, lambda a, b: measured_co2_per_hour(area, a, b, fetch, max_wait_seconds))
    return measured_co2_per_hour(area, frm, to, fetch, max_wait_seconds)


def spot_per_hour(area, frm, to, fetch=None, max_wait_seconds=20) -> dict:
    """Spot price per hour in the area's currency per kWh (DKK for Denmark, EUR elsewhere): {hour ms: price}."""
    fetch = fetch or default_fetch
    if not er_dk(area):
        return spot_eur_per_hour(area, frm, to, fetch)
    prices: dict = {}
    if frm < DAYAHEAD_FROM:
        recs = _chunked("Elspotprices", "HourUTC", "SpotPriceDKK", area, frm, min(to, DAYAHEAD_FROM), 365, fetch, max_wait_seconds)
        prices.update(_hourly(recs, "HourUTC", "SpotPriceDKK", 1 / 1000))
    if to > DAYAHEAD_FROM:
        recs = _chunked("DayAheadPrices", "TimeUTC", "DayAheadPriceDKK", area, max(frm, DAYAHEAD_FROM), to, 365, fetch, max_wait_seconds)
        prices.update(_hourly(recs, "TimeUTC", "DayAheadPriceDKK", 1 / 1000))
    return prices


def measured_co2_per_hour(area, frm, to, fetch=None, max_wait_seconds=20) -> dict:
    """Measured CO₂ per hour in g/kWh: {hour ms: value}."""
    fetch = fetch or default_fetch
    if not er_dk(area):
        return maalt_co2_per_hour(area, frm, to, fetch)
    # 5-minute values: a 120-day chunk is about 35,000 rows in one call.
    return _hourly(_chunked("CO2Emis", "Minutes5UTC", "CO2Emission", area, frm, to, 120, fetch, max_wait_seconds), "Minutes5UTC", "CO2Emission")


def co2_per_hour(area, frm, to, fetch=None, max_wait_seconds=20) -> dict:
    """CO₂ per hour in g/kWh: measured where it exists, the source's forecast for the rest of today and tomorrow."""
    fetch = fetch or default_fetch
    if not er_dk(area):
        return co2_eu_per_hour(area, frm, to, fetch)
    measured = measured_co2_per_hour(area, frm, to, fetch, max_wait_seconds)
    out = {k: {"co2": v, "source": "målt"} for k, v in measured.items()}
    missing = [t for t in range(frm, to, HOUR) if t not in out]
    if missing and missing[-1] > _now_ms() - 6 * HOUR:
        lo = max(missing[0], _now_ms() - 2 * DAY)
        recs = _get("CO2EmisProg", {"start": _iso16(lo), "end": _iso16(to), "filter": json.dumps({"PriceArea": [area]}, separators=(",", ":")),
                                    "sort": "Minutes5UTC ASC", "limit": "10000"}, fetch, max_wait_seconds)
        prog = _hourly(recs, "Minutes5UTC", "CO2Emission")
        for t in missing:
            if t in prog:
                out[t] = {"co2": prog[t], "source": "energinet_prognose"}
    return out


def energy_per_hour(area="DK1", frm=None, to=None, fetch=None, max_wait_seconds=20) -> dict:
    """Spot price and CO₂ for every hour from `frm` to `to` (ms, UTC). Hours without a published price are listed in
    `missing`, never guessed here."""
    fetch = fetch or default_fetch
    if area not in AREAS:
        raise EnergiFejl(f"Ukendt prisområde {area}. Brug {', '.join(AREAS)}.", "ukendt_område")
    spot = spot_per_hour(area, frm, to, fetch, max_wait_seconds)
    co2 = co2_per_hour(area, frm, to, fetch, max_wait_seconds)
    hours, missing = [], []
    for t in range(frm, to, HOUR):
        s, c = spot.get(t), co2.get(t)
        if s is None or c is None:
            missing.append({"start": iso(t), "mangler": [x for x in ("pris" if s is None else None, "CO₂" if c is None else None) if x]})
            continue
        hours.append({"start": iso(t), "spot": jsround(s * 1000) / 1000, "co2": jsround(c["co2"]), "co2Source": c["source"]})
    return {"area": area, "valuta": omraade_valuta(area),
            "source": "Energinet, Energi Data Service (DayAheadPrices/Elspotprices, CO2Emis/CO2EmisProg)" if er_dk(area) else kilde_navn(area),
            "hours": hours, "missing": missing, "spot": spot, "co2": co2}


def forecast_series(fetch_series, targets, last_known, backtest_weeks=8, years=(1, 2), model=None) -> dict:
    """Forecasts one series for `targets` (hour ms): fetches what the models need (the recent weeks, and the same time of
    year in the two earlier years), backtests the models from `backtest_weeks` weekly origins before `last_known`, and
    forecasts with the best (or `model`). Returns { values, model, bedste_i_backtest, backtest }."""
    end = max(targets) + HOUR
    span = min(21, math.ceil((end - last_known) / DAY))
    back = (28 + 7 * backtest_weeks + 14) * DAY
    history: dict = {}
    for y in (0, *years):
        frm = last_known - back - y * YEAR52
        to = last_known if y == 0 else end + 15 * DAY - y * YEAR52
        history.update(fetch_series(frm, to))
    origins = [o for o in (last_known - (i + 1) * WEEK - span * DAY for i in range(backtest_weeks)) if o > last_known - back + 28 * DAY]
    bt = backtest(history, origins, from_day=0, to_day=span, years=years)
    chosen = model or bt["best"]
    values = forecast(history, targets, last_known, model=chosen, years=years)
    return {"values": values, "model": chosen, "bedste_i_backtest": bt["best"], "backtest": bt}


def _describe_backtest(bt, unit, decimals):
    out = {}
    for m, r in bt["models"].items():
        d = {"gennemsnitlig_fejl": None if r["mae"] is None else f"{_numtxt(roundn(r['mae'], decimals))} {unit}",
             "spredning": None if r["rmse"] is None else f"{_numtxt(roundn(r['rmse'], decimals))} {unit}",
             "skævhed": None if r["bias"] is None else roundn(r["bias"], decimals),
             "tracking_signal": None if r["ts"] is None else roundn(r["ts"], 1)}
        if r["ts"] is not None and abs(r["ts"]) > TS_GRAENSE:
            d["skæv"] = True
        d["timer_testet"] = r["n"]
        out[m] = d
    return out


def _numtxt(x):
    from ._js import num
    return num(x)


def with_real_energy(factory: dict, area=None, valuta=None, eur_kurs=None, erp=None, egen_tarif=None, kurs_fetch=None, adresse=None,
                     tarifniveau="B lav", elafgift="godtgjort", prognose=True, backtest_weeks=8, fetch=None, lookup_fetch=None,
                     max_wait_seconds=90, maalepunkt=None, eloverblik_fetch=None, eloverblik_token="env", co2_model=None) -> dict:
    """The factory with real numbers: spot price and CO₂ for the area where published, forecast for the hours after;
    the grid tariff (the company's own, else in Denmark from the address or the metering point, else the sample's in
    Denmark and none elsewhere); prices in the company's currency. Lines, products and the baseline stay."""
    fetch = fetch or default_fetch
    lookup_fetch = lookup_fetch or fetch
    eloverblik_fetch = eloverblik_fetch or fetch
    if eloverblik_token == "env":
        eloverblik_token = os.environ.get("ELOVERBLIK_TOKEN")
    area = area or factory.get("area") or "DK1"
    erp = erp or "Business Central"
    frm, to = parse_iso(factory["hours"][0]["start"]), parse_iso(factory["hours"][-1]["start"]) + HOUR
    w = max_wait_seconds
    dk = er_dk(area)
    e = energy_per_hour(area, frm, to, fetch, w)
    known = {h["start"]: h for h in e["hours"]}
    info = {"kilde": e["source"], "område": area, "timer": len(factory["hours"]), "timer_med_rigtig_pris": len(e["hours"])}
    valuta = str(valuta or e["valuta"]).upper()
    kf = kurs_fetch or fetch
    spot_kurs = omregning(e["valuta"], valuta, eur_kurs=eur_kurs, erp=erp, fetch=kf)
    info["valuta"] = {"valuta": valuta, "spotpris_fra": e["valuta"], "kurs": roundn(spot_kurs["kurs"], 6), "kilde": spot_kurs["kilde"],
                      **({"dato": spot_kurs["dato"]} if spot_kurs.get("dato") else {})}

    spot_f: dict = {}
    co2_f: dict = {}
    spot_sigma = co2_sigma = 0
    if e["missing"]:
        if not prognose:
            first, last = e["missing"][0]["start"], e["missing"][-1]["start"]
            raise EnergiFejl(f"{'Energinet' if dk else 'Kilden'} har ikke pris og CO₂ for {len(e['missing'])} af {len(factory['hours'])} timer ({first} – {last}). "
                             "Spotpriser offentliggøres omkring kl. 13 for næste døgn. Slå prognosen til for at planlægge længere frem.", "mangler_data", missing=e["missing"])
        targets = [parse_iso(m["start"]) for m in e["missing"]]
        now = _now_ms()

        def last_of(keys):
            keys = list(keys)
            return max(keys) + HOUR if keys else now - (now % HOUR)

        last_price = last_of(list(spot_per_hour(area, now - 3 * DAY, now + 2 * DAY, fetch, w).keys()) + list(e["spot"].keys()))
        last_co2 = last_of(list(measured_co2_per_hour(area, now - 2 * DAY, now + HOUR, fetch, w).keys())
                           + [k for k, v in e["co2"].items() if v["source"] == "målt"])
        sf = forecast_series(lambda a, b: history_spot(area, a, b, fetch, w), [t for t in targets if t not in e["spot"]],
                             min(last_price, min(targets)), backtest_weeks=backtest_weeks)
        # CO₂: chosen by the backtest like the price (co2_model to force one).
        co2_targets = [t for t in targets if t not in e["co2"]]
        cf = (forecast_series(lambda a, b: history_co2(area, a, b, fetch, w), co2_targets, min(last_co2, min(targets)),
                              backtest_weeks=backtest_weeks, model=co2_model)
              if co2_targets else {"values": {}, "model": co2_model or "sæson", "backtest": {"models": {}}})
        spot_f, co2_f = sf["values"], cf["values"]
        spot_sigma = (sf["backtest"]["models"].get(sf["model"]) or {}).get("rmse") or 0
        co2_sigma = (cf["backtest"]["models"].get(cf["model"]) or {}).get("rmse") or 0
        ts_list = [t for t in targets if t not in e["spot"]]
        info["prognose"] = {
            "historik": "Energinet, Energi Data Service" if dk else e["source"],
            "metode": "Samme tid på året de to foregående år (forskudt 52 uger) og niveau, form og tendens i de seneste uger. Fire modeller backtestes, og den med mindst gennemsnitlig fejl, der ikke rammer skævt (tracking signal inden for ±4), bruges.",
            "pris": {"model": sf["model"], "backtest": _describe_backtest(sf["backtest"], f"{e['valuta']}/kWh", 3), "fra": iso(min(ts_list)) if ts_list else None},
            "co2": {"model": cf["model"], "backtest": _describe_backtest(cf["backtest"], "g/kWh", 0)} if cf["values"] else None,
            **({"advarsel": "Alle modeller har ramt skævt i backtesten (tracking signal over ±4). Prognosen bruges, men flytninger i prognosetimerne bør tjekkes."}
               if sf["backtest"].get("alle_skaeve") or cf["backtest"].get("alle_skaeve") else {}),
            "timer_med_prognose": len(targets),
        }

    # Grid tariff: the company's own, else from the address, else from the metering point in Eloverblik, else the sample's.
    tariff = None
    tarif_kurs = {"kurs": 1}
    if egen_tarif:
        tariff = lav_egen_tarif(egen_tarif, tz=factory.get("timezone"))
        tarifniveau = "egen"
        info["tarif"] = {"kilde": tariff["kilde"], "valuta": valuta, "note": "Grundpris og tillæg pr. kWh, som virksomheden har skrevet dem. Abonnement og effektbetaling pr. kW er ikke med i timeprisen."}
    elif not dk:
        info["tarif"] = {"kilde": "ingen", "note": "Ingen nettarif er angivet, så kun spotprisen flytter penge. Skriv jeres tidsdifferentierede nettarif i indstillingerne, hvis den varierer over døgnet."}
    elif adresse:
        tariff = tarif_for_adresse(adresse, level=tarifniveau, elafgift=elafgift, fetch=fetch, lookup_fetch=lookup_fetch)
        info["tarif"] = {"kilde": "Energinets DataHub-prisliste", "adresse": tariff["adresse"], "netselskab": tariff["netselskab"], "niveau": tarifniveau, "elafgift": elafgift,
                         "note": "Abonnement pr. måned og effektbetaling pr. kW er ikke med i timeprisen."}
    elif eloverblik_token and dk:
        token = eloverblik.data_token(eloverblik_token, fetch=eloverblik_fetch)
        ids = [maalepunkt] if maalepunkt else [m["id"] for m in eloverblik.maalepunkter(token, fetch=eloverblik_fetch)][:1]
        tariff = tarif_fra_eloverblik(eloverblik.tariffer(token, ids, fetch=eloverblik_fetch), elafgift=elafgift, fetch=fetch)
        tarifniveau = " + ".join(tariff["tariffer"])
        info["tarif"] = {"kilde": tariff["kilde"], "målepunkt": ids[0] if ids else None, "netselskab": tariff["netselskab"], "tariffer": tariff["tariffer"], "elafgift": elafgift,
                         "note": "Målepunktets egne tariffer. Abonnement pr. måned og effektbetaling pr. kW er ikke med i timeprisen."}
    else:
        info["tarif"] = {"kilde": "eksempel", "note": (factory.get("tariff") or {}).get("beskrivelse")}
    # Danish tariffs (price list, metering point, sample) are in DKK.
    if dk and not egen_tarif and valuta != "DKK":
        tarif_kurs = omregning("DKK", valuta, eur_kurs=eur_kurs, erp=erp, fetch=kf)

    hours = []
    for h in factory["hours"]:
        t, k = parse_iso(h["start"]), known.get(h["start"])
        spot_v = e["spot"].get(t)
        if spot_v is None:
            spot_v = spot_f.get(t)
        c = e["co2"].get(t)
        co2_v = c["co2"] if c else co2_f.get(t)
        if spot_v is None or co2_v is None:
            raise EnergiFejl(f"Ingen pris eller CO₂ for {h['label']}, heller ikke som prognose (for lidt historik).", "mangler_data")
        tariff_kr = (h.get("tariff") or 0) if dk else 0
        tariff_parts = None
        if tariff:
            x = tariff["perHour"](t)
            if not x:
                raise EnergiFejl(f"{tariff['netselskab']['navn']} har ingen {tarifniveau}-tarif for {h['label']} i prislisten.", "tarif_mangler")
            tariff_kr, tariff_parts = x["kr"], x["parts"]
        spot = roundn(spot_v * spot_kurs["kurs"], 3)
        tariff_kr *= tarif_kurs["kurs"]
        if tariff_parts and tarif_kurs["kurs"] != 1:
            tariff_parts = {kk: roundn(v * tarif_kurs["kurs"], 4) for kk, v in tariff_parts.items()}
        row = {**h, "spot": spot, "co2": jsround(co2_v), "tariff": roundn(tariff_kr, 4)}
        if tariff_parts:
            row["tariffParts"] = tariff_parts
        row["price"] = roundn(spot + tariff_kr, 3)
        row["priceSource"] = ("energinet" if dk else OMRAADER[area]["kilde"]) if t in e["spot"] else "prognose"
        row["co2Source"] = (k or {}).get("co2Source") or (c["source"] if c else "prognose")
        if t not in e["spot"] and spot_sigma:
            row["priceSigma"] = roundn(spot_sigma * spot_kurs["kurs"], 4)
        if t not in e["co2"] and co2_sigma:
            row["co2Sigma"] = jsround(co2_sigma)
        hours.append(row)
    kilde = "Energinets" if dk else ("ENTSO-E's" if OMRAADER[area]["kilde"] == "entsoe" else "Energy-Charts'") if er_europa_omraade(area) else ""
    beskr_tarif = (("Nettariffen er virksomhedens egen." if egen_tarif else f"Tariffen er {tariff['netselskab']['navn']}s {tarifniveau}-tarif.")
                   if tariff else "Tarifferne er eksempelsatser." if dk else "Ingen nettarif er angivet.")
    return {**factory, "area": area, "valuta": valuta, "hours": hours, "moves": {}, "energi": info,
            "description": f"{factory.get('description', '')} Elpris og CO₂ er {kilde} tal for {area}"
                           f"{', med prognose for timer der ikke er offentliggjort' if info.get('prognose') else ''}"
                           f"{f', omregnet til {valuta}' if valuta != e['valuta'] else ''}. {beskr_tarif}"}
