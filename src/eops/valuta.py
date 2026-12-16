"""The company's currency. Spot prices come in DKK (Energinet) or EUR (Energy-Charts, ENTSO-E); wages and everything
else the ERP system sends are in the company's local currency (LCY). The plan's prices are therefore converted to LCY,
and every amount EOPS answers with (fields named kr, sparer_kr …) is in that currency.
The rate: what the ERP system sends (eur_kurs: LCY per EUR, from its own exchange rates), else the ECB's daily
reference rates (open, no key), else a fixed fallback, said in the answer."""
from __future__ import annotations

import os
import re

from .fetch import default_fetch, FetchError
from .tid import now_ms


def _ecb_url():
    return os.environ.get("ECB_URL") or "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"


# Fallback, units per EUR. DKK is pegged to the euro.
RESERVE = {"EUR": 1, "DKK": 7.46, "SEK": 11.2, "NOK": 11.7, "PLN": 4.3, "CHF": 0.94, "CZK": 25, "HUF": 390, "GBP": 0.84,
           "RON": 5.0, "BGN": 1.96}

_cache = None


class ValutaFejl(Exception):
    code = "ukendt_valuta"


def ecb_kurser(fetch=None, now: int | None = None) -> dict:
    """Units of each currency per EUR: { kurser: { DKK: 7.47, … }, dato, kilde }. Fetched once a day."""
    global _cache
    fetch = fetch or default_fetch
    now = now if now is not None else now_ms()
    if _cache and _cache["fetch"] is fetch and now - _cache["tid"] < 12 * 3600000:
        return _cache["data"]
    try:
        r = fetch(_ecb_url(), timeout=10)
        if not r.ok:
            raise FetchError(f"HTTP {r.status}")
        xml = r.text()
        kurser = {"EUR": 1}
        for m in re.finditer(r"currency=['\"]([A-Z]{3})['\"]\s+rate=['\"]([\d.]+)['\"]", xml):
            kurser[m[1]] = float(m[2])
        if len(kurser) < 5:
            raise FetchError("ingen kurser i svaret")
        d = re.search(r"time=['\"](\d{4}-\d{2}-\d{2})['\"]", xml)
        data = {"kurser": kurser, "dato": d[1] if d else None, "kilde": "ECB's referencekurser"}
        _cache = {"tid": now, "data": data, "fetch": fetch}
        return data
    except Exception as err:  # noqa: BLE001 - any failure falls back to the fixed rates
        data = {"kurser": dict(RESERVE), "dato": None, "kilde": f"faste reservekurser (ECB svarede ikke: {err})"}
        _cache = {"tid": now - 11 * 3600000, "data": data, "fetch": fetch}  # try again in an hour
        return data


def omregning(fra, til, eur_kurs=None, erp: str = "Business Central", fetch=None, now: int | None = None) -> dict:
    """How many units of `til` one unit of `fra` is. eur_kurs (units of `til` per EUR, from the ERP system named `erp`)
    is used when given and `til` is not EUR. Returns { kurs, kilde, dato }."""
    fra = str(fra or "").upper()
    til = str(til or "").upper()
    if not fra or not til or fra == til:
        return {"kurs": 1, "kilde": "samme valuta"}
    try:
        bc_val = float(eur_kurs) if eur_kurs is not None else 0
    except (TypeError, ValueError):
        bc_val = 0
    bc = bc_val if bc_val > 0 and til != "EUR" else None
    # A DKK→EUR or EUR→DKK conversion with the ERP system's rate needs nothing else.
    if bc and fra == "EUR":
        return {"kurs": bc, "kilde": f"{erp}s valutakurs"}
    e = ecb_kurser(fetch, now)

    def pr(c):
        return bc if c == til and bc else e["kurser"].get(c)

    if not (pr(fra) or 0) > 0 or not (pr(til) or 0) > 0:
        raise ValutaFejl(f"Ingen valutakurs fra {fra} til {til}. Opret en EUR-kurs i {erp}.")
    out = {"kurs": pr(til) / pr(fra), "kilde": f"{erp}s EUR-kurs og {e['kilde']}" if bc else e["kilde"]}
    if e.get("dato"):
        out["dato"] = e["dato"]
    return out
