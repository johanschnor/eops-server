"""Day-ahead price and CO₂ per hour for every EU price zone outside Denmark, plus Norway and Switzerland. Denmark (DK1,
DK2) is on Energinet (energi.py).

  Energy-Charts (Fraunhofer ISE, api.energy-charts.info), open, no key, every area but Ireland:
    /price?bzn=…        day-ahead price, EUR/MWh
    /co2eq?country=…    CO₂ g/kWh: co2eq (measured) and co2eq_forecast (the rest of today and tomorrow)
  ENTSO-E Transparency Platform (web-api.tp.entsoe.eu), for Ireland (SEM), which Energy-Charts does not have; needs
  ENTSOE_API_TOKEN (free at transparency.entsoe.eu):
    A44                 day-ahead price, EUR/MWh
    A75/A16             actual production per type; CO₂ is computed from the mix (UDLEDNING). No forecast: the hours
                        ahead are forecast from history in energi.py, as for prices after tomorrow.
Prices here are EUR per kWh. Each area has its time zone (tz): the factory's days, shifts and tariff hours are local to
it. Great Britain has no ENTSO-E data since Brexit and is not here; Cyprus and Malta have no day-ahead market.
Energy-Charts allows about 2 calls a minute per endpoint, so calls go through one queue per endpoint (2 at once, then
one every 30 seconds) and a 429 waits as asked. A 4-month range is one call, so a year of history is a few calls.
"""
from __future__ import annotations

import math
import os
import re
import threading
import time
import weakref
from datetime import datetime, timezone
from urllib.parse import quote, urlencode

from .fetch import default_fetch
from .tid import parse_iso

HOUR = 3600 * 1000
DAY = 24 * HOUR


def _ec_base():
    return (os.environ.get("ENERGY_CHARTS_URL") or "https://api.energy-charts.info").rstrip("/")


def _entsoe_base():
    return (os.environ.get("ENTSOE_API_URL") or "https://web-api.tp.entsoe.eu/api").rstrip("/")


def _ec(ec, bzn, tz, navn, land):
    return {"kilde": "energy-charts", "ec": ec, "bzn": bzn, "tz": tz, "navn": navn, "land": land}


def _en(eic, tz, navn, land):
    return {"kilde": "entsoe", "eic": eic, "tz": tz, "navn": navn, "land": land}


# The areas outside Denmark. ec = Energy-Charts' country, bzn = price zone, eic = ENTSO-E's code, land = ISO country.
OMRAADER = {
    "DE": _ec("de", "DE-LU", "Europe/Berlin", "Tyskland og Luxembourg", "DE"),
    "NL": _ec("nl", "NL", "Europe/Amsterdam", "Holland", "NL"),
    "BE": _ec("be", "BE", "Europe/Brussels", "Belgien", "BE"),
    "FR": _ec("fr", "FR", "Europe/Paris", "Frankrig", "FR"),
    "AT": _ec("at", "AT", "Europe/Vienna", "Østrig", "AT"),
    "CH": _ec("ch", "CH", "Europe/Zurich", "Schweiz", "CH"),
    "PL": _ec("pl", "PL", "Europe/Warsaw", "Polen", "PL"),
    "CZ": _ec("cz", "CZ", "Europe/Prague", "Tjekkiet", "CZ"),
    "SK": _ec("sk", "SK", "Europe/Bratislava", "Slovakiet", "SK"),
    "HU": _ec("hu", "HU", "Europe/Budapest", "Ungarn", "HU"),
    "SI": _ec("si", "SI", "Europe/Ljubljana", "Slovenien", "SI"),
    "HR": _ec("hr", "HR", "Europe/Zagreb", "Kroatien", "HR"),
    "RO": _ec("ro", "RO", "Europe/Bucharest", "Rumænien", "RO"),
    "BG": _ec("bg", "BG", "Europe/Sofia", "Bulgarien", "BG"),
    # Italy has seven price zones; CO₂ is Italy's as a whole.
    "IT": _ec("it", "IT-North", "Europe/Rome", "Norditalien", "IT"),
    "IT-CNOR": _ec("it", "IT-Centre-North", "Europe/Rome", "Italien, Centro-Nord", "IT"),
    "IT-CSUD": _ec("it", "IT-Centre-South", "Europe/Rome", "Italien, Centro-Sud", "IT"),
    "IT-SUD": _ec("it", "IT-South", "Europe/Rome", "Italien, Sud", "IT"),
    "IT-CALA": _ec("it", "IT-Calabria", "Europe/Rome", "Italien, Calabrien", "IT"),
    "IT-SICI": _ec("it", "IT-Sicily", "Europe/Rome", "Italien, Sicilien", "IT"),
    "IT-SARD": _ec("it", "IT-Sardinia", "Europe/Rome", "Italien, Sardinien", "IT"),
    # Energy-Charts also has the Nordic, Baltic and Iberian zones and Greece; CO₂ is the country's.
    "SE1": _ec("se", "SE1", "Europe/Stockholm", "Sverige, Luleå (SE1)", "SE"),
    "SE2": _ec("se", "SE2", "Europe/Stockholm", "Sverige, Sundsvall (SE2)", "SE"),
    "SE3": _ec("se", "SE3", "Europe/Stockholm", "Sverige, Stockholm (SE3)", "SE"),
    "SE4": _ec("se", "SE4", "Europe/Stockholm", "Sverige, Malmö (SE4)", "SE"),
    "NO1": _ec("no", "NO1", "Europe/Oslo", "Norge, Oslo (NO1)", "NO"),
    "NO2": _ec("no", "NO2", "Europe/Oslo", "Norge, Kristiansand (NO2)", "NO"),
    "NO3": _ec("no", "NO3", "Europe/Oslo", "Norge, Trondheim (NO3)", "NO"),
    "NO4": _ec("no", "NO4", "Europe/Oslo", "Norge, Tromsø (NO4)", "NO"),
    "NO5": _ec("no", "NO5", "Europe/Oslo", "Norge, Bergen (NO5)", "NO"),
    "FI": _ec("fi", "FI", "Europe/Helsinki", "Finland", "FI"),
    "EE": _ec("ee", "EE", "Europe/Tallinn", "Estland", "EE"),
    "LV": _ec("lv", "LV", "Europe/Riga", "Letland", "LV"),
    "LT": _ec("lt", "LT", "Europe/Vilnius", "Litauen", "LT"),
    "ES": _ec("es", "ES", "Europe/Madrid", "Spanien", "ES"),
    "PT": _ec("pt", "PT", "Europe/Lisbon", "Portugal", "PT"),
    "GR": _ec("gr", "GR", "Europe/Athens", "Grækenland", "GR"),
    # Ireland's single market (SEM) is not in Energy-Charts.
    "IE": _en("10Y1001A1001A59C", "Europe/Dublin", "Irland og Nordirland (SEM)", "IE"),
}


def er_europa_omraade(a) -> bool:
    return a in OMRAADER


def omraade_tz(a) -> str:
    """The area's time zone (Danish time for DK1, DK2 and anything unknown)."""
    return (OMRAADER.get(a) or {}).get("tz") or "Europe/Copenhagen"


def kilde_navn(a) -> str:
    if (OMRAADER.get(a) or {}).get("kilde") == "entsoe":
        return "ENTSO-E Transparency Platform (A44 day-ahead-priser, A75 produktion; CO₂ beregnet ud fra produktionsmixet)"
    return "Energy-Charts, Fraunhofer ISE (day-ahead-priser, CO₂ målt og prognose)"


class EuropaFejl(Exception):
    def __init__(self, msg, code):
        super().__init__(msg)
        self.code = code


def _omraade(a):
    o = OMRAADER.get(a)
    if not o:
        raise EuropaFejl(f"Ukendt prisområde {a}.", "ukendt_område")
    if o["kilde"] == "entsoe" and not os.environ.get("ENTSOE_API_TOKEN"):
        raise EuropaFejl(f"{o['navn']} kræver en ENTSO-E-nøgle. Sæt ENTSOE_API_TOKEN (gratis på transparency.entsoe.eu).", "mangler_entsoe")
    return o


# --- Emissions per source (life cycle, IPCC AR5 medians) ---------------------

UDLEDNING = {"brunkul": 1100, "torv": 1100, "stenkul": 850, "gas": 490, "olie": 700, "atom": 12, "vind": 11, "sol": 41,
             "biomasse": 230, "vandkraft": 24, "affald": 400, "andet": 300}


def kategori_for(navn):
    """A production type's name → category, or None when it is not production (storage, load, flows)."""
    n = str(navn or "").lower()
    if re.search(r"load|residual|share|cross border|consumption|import|export|pumped storage|storage", n):
        return None
    for keys, kat in ((("lignite", "brown coal"), "brunkul"), (("peat",), "torv"), (("hard coal", "coal-derived"), "stenkul"),
                      (("gas",), "gas"), (("oil",), "olie"), (("nuclear",), "atom"), (("wind",), "vind"), (("solar",), "sol"),
                      (("biomass",), "biomasse"), (("hydro", "marine"), "vandkraft"), (("waste",), "affald"),
                      (("geothermal", "other"), "andet")):
        if any(k in n for k in keys):
            return kat
    return None


def co2_af_mix(mw: dict):
    total = udl = 0.0
    for k, v in mw.items():
        total += v
        udl += v * UDLEDNING.get(k, UDLEDNING["andet"])
    return udl / total if total > 0 else None


def _num(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def co2_fra_produktion(pp) -> dict:
    """CO₂ per hour from production per type: {hour ms: g/kWh}. Hours with fewer than 80 % of the categories that
    produce in the period are left out (the newest hour is often half reported)."""
    typer = [{"kat": kategori_for(t.get("name")), "data": t.get("data") or []} for t in (pp or {}).get("production_types") or []]
    typer = [t for t in typer if t["kat"]]
    kategorier = {t["kat"] for t in typer if any((_num(v) or 0) > 0 for v in t["data"])}
    out = {}
    for i, s in enumerate((pp or {}).get("unix_seconds") or []):
        mw: dict = {}
        for t in typer:
            v = t["data"][i] if i < len(t["data"]) else None
            if v is not None:
                mw[t["kat"]] = mw.get(t["kat"], 0) + max(0, _num(v) or 0)
        if len(mw) < max(1, math.ceil(len(kategorier) * 0.8)):
            continue
        g = co2_af_mix(mw)
        if g is not None:
            ms = int(s) * 1000
            out[ms - ms % HOUR] = g
    return out


def time_gennemsnit(sek, vaerdier, scale: float = 1) -> dict:
    """Averages a series (unix seconds + values, None skipped) into whole UTC hours: {hour ms: mean × scale}."""
    acc: dict = {}
    for i, s in enumerate(sek or []):
        v = vaerdier[i] if vaerdier is not None and i < len(vaerdier) else None
        x = _num(v)
        if x is None:
            continue
        ms = int(s) * 1000
        k = ms - ms % HOUR
        a = acc.setdefault(k, [0.0, 0])
        a[0] += x * scale
        a[1] += 1
    return {k: s / n for k, (s, n) in acc.items()}


# --- Energy-Charts -----------------------------------------------------------

class _Koe:
    def __init__(self):
        self.lock = threading.Lock()
        self.tokens = 2.0
        self.sidst = time.time()


_koeer: dict = {}
_koeer_lock = threading.Lock()


def _interval() -> float:
    return float(os.environ.get("ENERGY_CHARTS_INTERVAL_MS", "30000")) / 1000


def _ec_json(sti: str, fetch):
    endpoint = sti.split("?")[0]
    with _koeer_lock:
        k = _koeer.setdefault(endpoint, _Koe())
    with k.lock:
        # Only the real API is rate limited; a test's fetch function is not.
        iv = _interval() if fetch is default_fetch else 0
        if iv > 0:
            nu = time.time()
            k.tokens = min(2, k.tokens + (nu - k.sidst) / iv)
            k.sidst = nu
            if k.tokens < 1:
                time.sleep((1 - k.tokens) * iv)
                k.tokens, k.sidst = 1, time.time()
            k.tokens -= 1
        forsoeg = 0
        while True:
            r = fetch(f"{_ec_base()}{sti}", headers={"accept": "application/json"}, timeout=60)
            if r.status == 429 and forsoeg < 2:
                forsoeg += 1
                s = _num(r.headers.get("retry-after"))
                time.sleep((min(120, s) if s and s > 0 else 30) * (1 if iv > 0 else 0))
                k.tokens, k.sidst = 0, time.time()
                continue
            if not r.ok:
                raise EuropaFejl(f"Energy-Charts {endpoint} svarede {r.status}", "energy_charts_fejl")
            return r.json()


def _dato(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d")


# Ranges are fetched in chunks aligned since 1970, so overlapping requests reuse them; chunks that ended more than 3
# days ago are final and kept in memory, newer ones for 10 minutes.
_caches: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()
_cache_lock = threading.Lock()


def _cache_for(fetch) -> dict:
    with _cache_lock:
        c = _caches.get(fetch)
        if c is None:
            c = {}
            _caches[fetch] = c
        return c


def _now_ms() -> int:
    return int(time.time() * 1000)


def _ec_chunked(kind, o, frm, to, fetch):
    cache, size, out = _cache_for(fetch), 120 * DAY, []
    c = (frm // size) * size
    while c < to:
        key = f"{kind}|{o['bzn']}|{c}"
        hit = cache.get(key)
        j = hit["j"] if hit and hit["until"] > _now_ms() else None
        if j is None:
            # Dates are local (CET) and end is inclusive, so a day extra covers the chunk's last hour in UTC.
            sti = (f"/price?bzn={quote(o['bzn'])}&start={_dato(c)}&end={_dato(c + size)}" if kind == "price"
                   else f"/co2eq?country={o['ec']}&start={_dato(c)}&end={_dato(c + size)}")
            j = _ec_json(sti, fetch)
            cache[key] = {"j": j, "until": math.inf if c + size < _now_ms() - 3 * DAY else _now_ms() + 10 * 60000}
        out.append(j)
        c += size
    return out


def _in_range(m: dict, frm, to) -> dict:
    return {k: v for k, v in m.items() if frm <= k < to}


# --- ENTSO-E -----------------------------------------------------------------

PSR_NAVN = {
    "B01": "Biomass", "B02": "Fossil brown coal / lignite", "B03": "Fossil coal-derived gas", "B04": "Fossil gas", "B05": "Fossil hard coal",
    "B06": "Fossil oil", "B07": "Fossil oil shale", "B08": "Fossil peat", "B09": "Geothermal", "B10": "Hydro pumped storage",
    "B11": "Hydro run-of-river", "B12": "Hydro water reservoir", "B13": "Marine", "B14": "Nuclear", "B15": "Biomass (other renewable)",
    "B16": "Solar", "B17": "Waste", "B18": "Wind offshore", "B19": "Wind onshore", "B20": "Other", "B25": "Energy storage",
}


def _tag(blok: str, navn: str):
    m = re.search(rf"<{re.escape(navn)}>([^<]*)</{re.escape(navn)}>", blok)
    return m[1] if m else None


def _varighed_min(res):
    m = re.match(r"^PT(\d+)M$", str(res or ""))
    return int(m[1]) if m else (60 if res == "PT1H" else None)


def _punkter_i_blok(blok: str, vaerdi_tag: str) -> list:
    """Points in every period of a TimeSeries block: [{ s, v, min }]. curveType A03: a missing position repeats the one before."""
    a03 = _tag(blok, "curveType") == "A03"
    ud = []
    for p in blok.split("<Period>")[1:]:
        ms = re.search(r"<start>([^<]+)</start>", p)
        me = re.search(r"<end>([^<]+)</end>", p)
        start, slut = parse_iso(ms[1] if ms else None), parse_iso(me[1] if me else None)
        mn = _varighed_min(_tag(p, "resolution"))
        if start is None or not mn:
            continue
        antal = round((slut - start) / (mn * 60000)) if slut is not None else None
        pkt = []
        for m in re.finditer(r"<Point>([\s\S]*?)</Point>", p):
            pos, v = _num(_tag(m[1], "position")), _num(_tag(m[1], vaerdi_tag))
            if pos is not None and v is not None:
                pkt.append((int(pos), v))
        pkt.sort()
        if not pkt:
            continue
        sidste = antal if a03 and antal else pkt[-1][0]
        j, v = 0, None
        for pos in range(1, sidste + 1):
            if j < len(pkt) and pkt[j][0] == pos:
                v = pkt[j][1]
                j += 1
            elif not a03:
                continue
            if v is not None:
                ud.append({"s": round((start + (pos - 1) * mn * 60000) / 1000), "v": v, "min": mn})
    return ud


def entsoe_fejl(xml: str):
    """An error answer (Acknowledgement_MarketDocument) → its text, else None. "No matching data" is not an error."""
    if "Acknowledgement_MarketDocument" not in xml:
        return None
    tekst = _tag(xml, "text") or "ukendt fejl"
    return None if re.search(r"No matching data found", tekst, re.I) else tekst


def parse_priser(xml) -> dict:
    """A44 → { unix_seconds, price } in EUR/MWh; where a time has several resolutions, the finest is used."""
    pr: dict = {}
    for blok in str(xml or "").split("<TimeSeries>")[1:]:
        for p in _punkter_i_blok(blok, "price.amount"):
            f = pr.get(p["s"])
            if not f or p["min"] < f["min"]:
                pr[p["s"]] = p
    daekket = {p["s"] // 3600 for p in pr.values() if p["min"] < 60}
    alle = sorted((p for p in pr.values() if p["min"] < 60 or p["s"] // 3600 not in daekket), key=lambda p: p["s"])
    return {"unix_seconds": [p["s"] for p in alle], "price": [p["v"] for p in alle]}


def parse_produktion(xml) -> dict:
    """A75/A16 → { unix_seconds, production_types } as hourly means. Series with only an outBiddingZone are consumption."""
    pr_type: dict = {}
    for blok in str(xml or "").split("<TimeSeries>")[1:]:
        if re.search(r"<outBiddingZone_Domain\.mRID", blok) and not re.search(r"<inBiddingZone_Domain\.mRID", blok):
            continue
        psr = _tag(blok, "psrType")
        if not psr:
            continue
        m = pr_type.setdefault(psr, {})
        for p in _punkter_i_blok(blok, "quantity"):
            t = (p["s"] // 3600) * 3600
            a = m.setdefault(t, [0.0, 0])
            a[0] += p["v"]
            a[1] += 1
    timer = sorted({t for m in pr_type.values() for t in m})
    return {"unix_seconds": timer,
            "production_types": [{"name": PSR_NAVN.get(psr, f"Other ({psr})"), "psr": psr,
                                  "data": [m[t][0] / m[t][1] if t in m else None for t in timer]} for psr, m in pr_type.items()]}


def _entsoe_fmt(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y%m%d%H%M")


def _entsoe_xml(params: dict, fetch) -> str:
    url = f"{_entsoe_base()}?{urlencode({**params, 'securityToken': os.environ.get('ENTSOE_API_TOKEN', '')})}"
    r = fetch(url, timeout=60)
    xml = r.text()
    fejl = entsoe_fejl(xml)
    if fejl:
        raise EuropaFejl(f"ENTSO-E: {fejl[:200]}", "entsoe_fejl")
    if not r.ok and "Acknowledgement_MarketDocument" not in xml:
        raise EuropaFejl(f"ENTSO-E svarede {r.status}", "entsoe_fejl")
    return xml


def _entsoe_chunked(kind, o, frm, to, fetch):
    """ENTSO-E gives at most a year per call; production is large, so both are fetched in 30-day chunks."""
    cache, size, out = _cache_for(fetch), 30 * DAY, []
    c = (frm // size) * size
    while c < to:
        key = f"entsoe-{kind}|{o['eic']}|{c}"
        hit = cache.get(key)
        j = hit["j"] if hit and hit["until"] > _now_ms() else None
        if j is None:
            span = {"periodStart": _entsoe_fmt(c), "periodEnd": _entsoe_fmt(c + size)}
            if kind == "price":
                j = parse_priser(_entsoe_xml({"documentType": "A44", "in_Domain": o["eic"], "out_Domain": o["eic"],
                                              "contract_MarketAgreement.type": "A01", **span}, fetch))
            else:
                j = parse_produktion(_entsoe_xml({"documentType": "A75", "processType": "A16", "in_Domain": o["eic"], **span}, fetch))
            cache[key] = {"j": j, "until": math.inf if c + size < _now_ms() - 3 * DAY else _now_ms() + 10 * 60000}
        out.append(j)
        c += size
    return out


# --- What energi.py uses -----------------------------------------------------

def spot_eur_per_hour(area, frm, to, fetch=None) -> dict:
    """Day-ahead price per hour in EUR/kWh: {hour ms: price}."""
    fetch = fetch or default_fetch
    o, out = _omraade(area), {}
    dele = _entsoe_chunked("price", o, frm, to, fetch) if o["kilde"] == "entsoe" else _ec_chunked("price", o, frm, to, fetch)
    for j in dele:
        out.update(time_gennemsnit(j.get("unix_seconds"), j.get("price"), 1 / 1000))
    return _in_range(out, frm, to)


def maalt_co2_per_hour(area, frm, to, fetch=None) -> dict:
    """Measured CO₂ per hour in g/kWh (Energy-Charts' co2eq, or computed from ENTSO-E's production)."""
    fetch = fetch or default_fetch
    o, out = _omraade(area), {}
    if o["kilde"] == "entsoe":
        for j in _entsoe_chunked("production", o, frm, to, fetch):
            out.update(co2_fra_produktion(j))
    else:
        for j in _ec_chunked("co2", o, frm, to, fetch):
            out.update(time_gennemsnit(j.get("unix_seconds"), j.get("co2eq")))
    return _in_range(out, frm, to)


def co2_eu_per_hour(area, frm, to, fetch=None) -> dict:
    """CO₂ per hour, {hour ms: { co2, source }}: measured, then Energy-Charts' forecast (today and tomorrow)."""
    fetch = fetch or default_fetch
    o = _omraade(area)
    src = "beregnet" if o["kilde"] == "entsoe" else "målt"
    out = {k: {"co2": v, "source": src} for k, v in maalt_co2_per_hour(area, frm, to, fetch).items()}
    if o["kilde"] == "energy-charts" and to > _now_ms() - 6 * HOUR:
        prog: dict = {}
        for j in _ec_chunked("co2", o, max(frm, _now_ms() - 2 * DAY), to, fetch):
            for k, v in time_gennemsnit(j.get("unix_seconds"), j.get("co2eq_forecast")).items():
                if frm <= k < to and k not in out:
                    prog[k] = v
        # Energy-Charts' forecast is far off for some countries (in December 2026 about 18 g/kWh for Czechia and
        # Bulgaria, measured at 600 and 400). A forecast whose median is outside 0.4–2.5 × the median of the last three
        # measured days is not used; those hours are then forecast from history in energi.py.
        if prog:
            maalt = sorted(maalt_co2_per_hour(area, _now_ms() - 3 * DAY, _now_ms(), fetch).values())
            p_med = sorted(prog.values())[len(prog) // 2]
            if maalt:
                m_med = maalt[len(maalt) // 2]
                if not (0.4 * m_med <= p_med <= 2.5 * m_med):
                    prog = {}
        for k, v in prog.items():
            out[k] = {"co2": v, "source": "energy_charts_prognose"}
    return out
