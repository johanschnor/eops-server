"""Eloverblik (Energinet's DataHub), the customer API: the company makes its own key (refresh token) on eloverblik.dk
under "Datadeling" (signed in with MitID Erhverv) and sets it as ELOVERBLIK_TOKEN. With it:
  1. a data token (valid about a day)            GET  /token
  2. the company's metering points               GET  /meteringpoints/meteringpoints
  3. metered consumption per hour                POST /meterdata/gettimeseries/{from}/{to}/Hour
  4. the metering points' tariffs (charges)      POST /meteringpoints/meteringpoint/getcharges
Only consumption metering points (typeOfMP "E17") are used. Data usually arrives a day or two after the hour. Denmark only.
"""
from __future__ import annotations

import json
import math
import os
import time

from ._js import jsround
from .fetch import default_fetch
from .tid import iso, parse_iso

HOUR = 3600 * 1000


def _base():
    return (os.environ.get("ELOVERBLIK_API_URL") or "https://api.eloverblik.dk/customerapi/api").rstrip("/")


class EloverblikFejl(Exception):
    def __init__(self, msg, code="eloverblik_fejl"):
        super().__init__(msg)
        self.code = code


def _call(sti, token, method="GET", body=None, fetch=None, timeout=120):
    fetch = fetch or default_fetch
    headers = {"Authorization": f"Bearer {token}", "accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    r = fetch(f"{_base()}{sti}", method=method, headers=headers, body=json.dumps(body).encode() if body is not None else None, timeout=timeout)
    if r.status in (401, 403):
        raise EloverblikFejl("Eloverblik afviste nøglen. Lav en ny på eloverblik.dk under Datadeling, og sæt den som ELOVERBLIK_TOKEN.", "ugyldig_noegle")
    if r.status in (429, 503):
        raise EloverblikFejl(f"Eloverblik er travl (HTTP {r.status}). Prøv igen om lidt.", "travl")
    if not r.ok:
        raise EloverblikFejl(f"Eloverblik {'/'.join(sti.split('/')[:3])}: HTTP {r.status}")
    return r.json()


_tokens: dict = {}


def data_token(refresh_token=None, fetch=None) -> str:
    """The data token lasts about a day; it is kept for 20 hours per refresh token."""
    refresh_token = refresh_token or os.environ.get("ELOVERBLIK_TOKEN")
    if not refresh_token:
        raise EloverblikFejl("Der er ingen Eloverblik-nøgle. Virksomheden laver den på eloverblik.dk under Datadeling (MitID Erhverv), og den sættes som ELOVERBLIK_TOKEN.", "ingen_noegle")
    hit = _tokens.get(refresh_token)
    if hit and hit["until"] > time.time() * 1000:
        return hit["token"]
    j = _call("/token", refresh_token, fetch=fetch)
    if not (j or {}).get("result"):
        raise EloverblikFejl("Eloverblik gav intet data-token")
    _tokens[refresh_token] = {"token": j["result"], "until": time.time() * 1000 + 20 * HOUR}
    return j["result"]


def parse_maalepunkter(j) -> list:
    """Consumption metering points: [{ id, postnummer, adresse }]."""
    out = []
    for m in (j or {}).get("result") or []:
        if not (m or {}).get("meteringPointId") or (m.get("typeOfMP") and m["typeOfMP"] != "E17"):
            continue
        adr = " ".join(x for x in (m.get("streetName"), m.get("buildingNumber")) if x)
        out.append({"id": str(m["meteringPointId"]), "postnummer": str(m["postcode"]) if m.get("postcode") else None,
                    "adresse": adr + (f", {m['cityName']}" if m.get("cityName") else "")})
    return out


def maalepunkter(token, fetch=None) -> list:
    return parse_maalepunkter(_call("/meteringpoints/meteringpoints?includeAll=false", token, fetch=fetch))


_RES_MS = {"PT15M": 15 * 60000, "PT1H": HOUR}


def parse_timeserier(data) -> list:
    """gettimeseries → [{ maalepunkt, hour_utc, kwh, kvalitet }], quarters summed to whole UTC hours."""
    pr: dict = {}
    for r in (data or {}).get("result") or []:
        for ts in ((r or {}).get("MyEnergyData_MarketDocument") or {}).get("TimeSeries") or []:
            mp = ts.get("mRID") if ts.get("mRID") is not None else (((ts.get("MarketEvaluationPoint") or {}).get("mRID") or {}).get("name"))
            mp = str(mp if mp is not None else "")
            if not mp:
                continue
            for p in ts.get("Period") or []:
                res = _RES_MS.get((p or {}).get("resolution"))
                start = parse_iso(((p or {}).get("timeInterval") or {}).get("start"))
                if not res or start is None:
                    continue
                for pt in p.get("Point") or []:
                    try:
                        pos, kwh = float(pt.get("position")), float(pt.get("out_Quantity.quantity"))
                    except (TypeError, ValueError):
                        continue
                    if not pos >= 1 or not math.isfinite(kwh):
                        continue
                    t = ((start + (int(pos) - 1) * res) // HOUR) * HOUR
                    k = f"{mp}|{t}"
                    x = pr.setdefault(k, {"maalepunkt": mp, "hour_utc": iso(t), "kwh": 0.0, "kvalitet": None})
                    x["kwh"] += kwh
                    q = pt.get("out_Quantity.quality")
                    # A04 = measured. If one of the quarters is estimated or incomplete, the hour is marked so.
                    if q and q != "A04":
                        x["kvalitet"] = q
                    elif q and not x["kvalitet"]:
                        x["kvalitet"] = q
    return sorted(({**x, "kwh": jsround(x["kwh"] * 1000) / 1000} for x in pr.values()), key=lambda x: x["hour_utc"])


def timeserier(token, ids, fra_dato, til_dato, fetch=None) -> list:
    """Metered consumption per hour for the metering points in [fra_dato, til_dato) (YYYY-MM-DD, Danish dates)."""
    return parse_timeserier(_call(f"/meterdata/gettimeseries/{fra_dato}/{til_dato}/Hour", token, "POST", {"meteringPoints": {"meteringPoint": ids}}, fetch))


def parse_tariffer(data) -> list:
    """The metering points' tariffs: [{ maalepunkt, name, owner, periodType }]."""
    ud = []
    for r in (data or {}).get("result") or []:
        res = (r or {}).get("result") or r or {}
        mp = str(res["meteringPointId"]) if res.get("meteringPointId") else None
        for t in res.get("tariffs") or []:
            if not (t or {}).get("name") or not t.get("owner"):
                continue
            ud.append({"maalepunkt": mp, "name": str(t["name"]), "owner": str(t["owner"]), "periodType": t.get("periodType")})
    return ud


def tariffer(token, ids, fetch=None) -> list:
    return parse_tariffer(_call("/meteringpoints/meteringpoint/getcharges", token, "POST", {"meteringPoints": {"meteringPoint": ids}}, fetch))
