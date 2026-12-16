"""Grid tariffs per hour for a business.

Denmark, from the factory's address:
1. Address → grid company: Green Power Denmark's open "Find netselskab" lookup, the one elnet.dk uses.
2. Grid company → tariff: Energinet's DataHub price list (Energi Data Service, DatahubPricelist). A factory pays a B or
   A tariff: "B lav" (10 kV, customer's side of the transformer), "B høj" (10 kV), "A lav" (50/60 kV), "A høj", plus
   at most one discount, plus Energinet's transmission and system tariffs, and the electricity tax unless it is
   refunded (process power in a manufacturing business, the default here).
Or from the metering point's own charges in Eloverblik (tarif_fra_eloverblik).
Anywhere: the company's own time-of-use tariff (egen_tarif).
Prices are per kWh excluding VAT. Subscriptions per month and capacity payments per kW are not in the hourly price.
"""
from __future__ import annotations

import json
import math
import os
import re
import time
from datetime import date
from urllib.parse import quote, urlencode

from ._js import jsround
from .fetch import default_fetch
from .tid import lokal_dele, lokal_til_utc, utc_ms


def _datahub_url():
    return f"{(os.environ.get('ENERGINET_API_URL') or 'https://api.energidataservice.dk/dataset').rstrip('/')}/DatahubPricelist"


def opslag_url():
    return os.environ.get("NETSELSKAB_OPSLAG_URL") or "https://api.elnet.greenpowerdenmark.dk/api/supplierlookup"


ENERGINET_GLN = "5790000432752"
ENERGINET = {"transmission": "Transmissions nettarif", "system": "Systemtarif", "elafgift": "Elafgift"}

# The names grid companies give the same business tariff in the price list (spelling varies).
LEVELS = {
    "B lav": {
        "main": ["Nettarif B lav", "Nettarif B lav time", "B-Lav Nettarif", "B-Lav Kunde tarif", "Nettarit B lav - tidsdifferentieret", "Nettarit B-lav - tidsdifferentieret", "Netarif B lav", "Nettarit B lav", "Nettarif B Lav", "Nettarif B-lav", "Nettarit B-lav time"],
        "discount": ["Rabat på Nettarif B lav - KONSTANT Net A/S", "Rabat Nettarif B lav - KONSTANT Net A/S", "Rabat Nettarif B lav", "Nettarif B-lav time rabat", "Nettarif B lav time (Rabat)"],
    },
    "B høj": {
        "main": ["Nettarif B høj", "Nettarif B høj time", "B-Høj kunde tarif", "Nettarif B høj - tidsdifferentieret", "Nettarif B-høj - tidsdifferentieret", "Nettarif B Høj", "Nettarif B-høj"],
        "discount": ["Rabat på Nettarif B høj - KONSTANT Net A/S", "Rabat Nettarif B høj - KONSTANT Net A/S", "Rabat Nettarif B høj", "Nettarif B-høj rabat"],
    },
    "A lav": {
        "main": ["Nettarif A lav", "Nettarif A lav time", "Nettarif A-lav time", "Nettarif A Lav", "Nettarif A-lav"],
        "discount": ["Rabat på Nettarif A lav - KONSTANT Net A/S", "Rabat Nettarif A lav - KONSTANT Net A/S", "Rabat Nettarif A lav"],
    },
    "A høj": {
        "main": ["Nettarif A høj", "Net tarif A høj", "Nettarif A Høj", "Nettarif - A høj"],
        "discount": ["Rabat på Nettarif A høj - KONSTANT Net A/S", "Rabat Nettarif A høj - KONSTANT Net A/S", "Rabat på Nettarif A høj - KONSTANTNet A/S", "Rabat Nettarif A høj"],
    },
}


class TarifFejl(Exception):
    def __init__(self, msg, code):
        super().__init__(msg)
        self.code = code


def dk_time(ms: int) -> int:
    return lokal_dele(ms)["time"]


def dk_lokal_til_utc(tekst):
    """"YYYY-MM-DDTHH:MM:SS" in Danish time → UTC ms, or None."""
    if not re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", str(tekst or "")):
        return None
    return lokal_til_utc(tekst)


def _f(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def parse_prisliste(records) -> list:
    """DatahubPricelist records → [{ gln, kode, ejer, note, fra, til, priser[24] }] (ms, kr./kWh)."""
    ud = []
    for r in records or []:
        r = r or {}
        gln = str(r["GLN_Number"]) if r.get("GLN_Number") else None
        kode = str(r["ChargeTypeCode"]).strip() if r.get("ChargeTypeCode") is not None else None
        fra = dk_lokal_til_utc(r.get("ValidFrom"))
        if not gln or not kode or fra is None:
            continue
        til = dk_lokal_til_utc(r.get("ValidTo")) if r.get("ValidTo") else None
        p1 = _f(r.get("Price1"))
        if p1 is None:
            continue
        priser = []
        for i in range(1, 25):
            v = p1 if r.get("ResolutionDuration") == "P1D" else _f(r.get(f"Price{i}") if r.get(f"Price{i}") is not None else p1)
            priser.append(v if v is not None else p1)
        ud.append({"gln": gln, "kode": kode, "ejer": r.get("ChargeOwner") or ("Energinet" if gln == ENERGINET_GLN else None),
                   "note": r.get("Note") or None, "fra": fra, "til": til, "priser": priser})
    return ud


def _gyldig(r, t):
    return r["fra"] <= t and (r["til"] is None or t < r["til"])


def _newest(rows, gln, notes, t):
    """The newest row valid at t among rows whose note is in `notes`."""
    hits = [r for r in rows if r["gln"] == gln and r["note"] in notes and _gyldig(r, t)]
    return max(hits, key=lambda r: r["fra"]) if hits else None


def netselskaber(rows, level, t=None) -> list:
    """Grid companies with a business tariff at the given level at time t: [{ gln, navn }]."""
    t = t if t is not None else int(time.time() * 1000)
    notes = LEVELS[level]["main"]
    seen: dict = {}
    for r in rows:
        if r["note"] in notes and _gyldig(r, t) and r["gln"] != ENERGINET_GLN:
            seen[r["gln"]] = {"gln": r["gln"], "navn": r["ejer"] or r["gln"]}
    return list(seen.values())


def tarif_i_timen(rows, gln, level, elafgift, t):
    """The tariff in hour t, kr./kWh excl. VAT, split into parts. None when a needed tariff is missing (never guessed)."""
    h = dk_time(t)
    main = _newest(rows, gln, LEVELS[level]["main"], t)
    if not main:
        return None
    discount = _newest(rows, gln, LEVELS[level]["discount"], t)
    parts = {"net": main["priser"][h], "rabat": discount["priser"][h] if discount else 0}
    for k, note in ENERGINET.items():
        if k == "elafgift" and elafgift == "godtgjort":
            continue
        r = _newest(rows, ENERGINET_GLN, [note], t)
        if not r:
            return None
        parts[k] = r["priser"][h]
    return {"kr": jsround(sum(parts.values()) * 10000) / 10000, "parts": parts}


_cache = {"at": 0, "rows": None}


def hent_prisliste(fetch=None) -> list:
    """Fetches the price list rows for business tariffs and Energinet's own (one call, kept for 24 hours)."""
    global _cache
    fetch = fetch or default_fetch
    real = fetch is default_fetch
    if _cache["rows"] is not None and time.time() * 1000 - _cache["at"] < 24 * 3600 * 1000 and real:
        return _cache["rows"]
    notes = [n for l in LEVELS.values() for n in l["main"] + l["discount"]] + list(ENERGINET.values())
    params = urlencode({"filter": json.dumps({"Note": notes}, ensure_ascii=False, separators=(",", ":")), "limit": "0"})
    res = fetch(f"{_datahub_url()}?{params}", timeout=60)
    if not res.ok:
        raise TarifFejl(f"Energinet DatahubPricelist svarede {res.status}", "energinet_fejl")
    cut = utc_ms(2024, 1, 1)
    rows = [r for r in parse_prisliste(res.json().get("records")) if r["til"] is None or r["til"] >= cut]
    if real:
        _cache = {"at": time.time() * 1000, "rows": rows}
    return rows


# --- Address → grid company ----------------------------------------------------

def rens_adresse(tekst):
    """One line without floor and door ("Ringstedgade 66, 2. th, 4000 Roskilde" → "Ringstedgade 66, 4000 Roskilde"), or None."""
    s = re.sub(r"\s+", " ", str(tekst or "")).strip()
    if not s or len(s) > 120:
        return None
    s = re.sub(r"(\d+\s?[A-Za-zÆØÅæøå]?)[\s,]+(?:st|kl|kld|\d{1,2})(?:\.\s*(?:th|tv|mf|sal|\d{1,4})?\.?|\s+(?:th|tv|mf|sal)\.?)(?=\s*,|\s+\d{4}\b)",
               r"\1", s, count=1, flags=re.I)
    s = re.sub(r"[.*]", " ", s)
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"\s*,\s*", ", ", s)
    s = re.sub(r",\s*,", ",", s).strip()
    har_postnr = re.search(r"\b\d{4}\b", s)
    har_husnr = re.search(r"[A-Za-zÆØÅæøåéü'-]\s+\d+\s?[A-Za-zÆØÅæøå]?(?=\s*,|\s+\d{4}\b)", s)
    if not har_postnr or not har_husnr:
        return None
    if re.search(r"[^0-9A-Za-zÆØÅæøåÄÖÜäöüÉé ,'-]", s):
        return None
    return s


_HUSNR = re.compile(r"([A-Za-zÆØÅæøåéü'-])\s+(\d+)\s?([A-Za-zÆØÅæøå])?(?=\s*,|\s+\d{4}\b)")


def forsoeg(ren_adresse) -> list:
    """The addresses to try in order: exact, without house letter, and street + postcode only ("vej")."""
    if not ren_adresse:
        return []
    ud = [{"adresse": ren_adresse, "praecision": "adresse"}]
    m = _HUSNR.search(ren_adresse)
    if m and m[3]:
        ud.append({"adresse": _HUSNR.sub(r"\1 \2", ren_adresse, count=1), "praecision": "adresse"})
    if m:
        ud.append({"adresse": re.sub(r"\s+,", ",", _HUSNR.sub(r"\1", ren_adresse, count=1), count=1), "praecision": "vej"})
    return ud


def _normaliser_navn(navn) -> str:
    s = str(navn or "").lower()
    s = re.sub(r"\s+-\s+\d{3}$", "", s)
    s = re.sub(r"\(([^)]*)\)", r" \1 ", s)
    s = re.sub(r"\ba\.?\s?m\.?\s?b\.?\s?a\.?", " ", s)
    s = re.sub(r"\ba/s\b", " ", s)
    s = re.sub(r"\belnetselskabet\b|\bnetselskabet\b", " ", s)
    s = re.sub(r"[^a-z0-9æøå]+", " ", s)
    return s.strip()


def match_netselskab(svar, selskaber):
    """Matches the lookup's answer to a grid company in the price list: by grid area number, then by name."""
    if not (svar or {}).get("name") or not isinstance(selskaber, list):
        return None
    d = str(svar.get("def") or "").rjust(3, "0")
    if re.match(r"^\d{3}$", d):
        efter = [s for s in selskaber if s["navn"].endswith(f" - {d}")]
        if len(efter) == 1:
            return efter[0]
    navn = _normaliser_navn(svar["name"])
    if not navn:
        return None
    ens = [s for s in selskaber if _normaliser_navn(s["navn"]) == navn]
    if len(ens) == 1:
        return ens[0]
    if not ens:
        delvis = [s for s in selskaber if (n := _normaliser_navn(s["navn"])) and (navn in n or n in navn)]
        if len(delvis) == 1:
            return delvis[0]
    return None


def slaa_adresse_op(adresse, fetch=None, timeout=8) -> dict:
    """Looks the address up at Green Power Denmark: { fundet: False } or { fundet: True, navn, omraade }."""
    fetch = fetch or default_fetch
    res = fetch(f"{opslag_url()}/{quote(adresse, safe='')}", headers={"Accept": "application/json"}, timeout=timeout)
    if res.status == 404:
        return {"fundet": False}
    if not res.ok:
        raise TarifFejl(f"Opslaget svarede {res.status}", "opslag_fejl")
    try:
        j = json.loads(res.text())
    except ValueError:
        return {"fundet": False}
    if not (j or {}).get("name"):
        return {"fundet": False}
    return {"fundet": True, "navn": str(j["name"]), "omraade": str(j["def"]) if j.get("def") is not None else None}


def tarif_for_adresse(adresse, level="B lav", elafgift="godtgjort", fetch=None, lookup_fetch=None) -> dict:
    """The factory's tariff from its address: { netselskab, niveau, elafgift, perHour(t) → { kr, parts } | None }."""
    fetch = fetch or default_fetch
    lookup_fetch = lookup_fetch or fetch
    if level not in LEVELS:
        raise TarifFejl(f"Ukendt tarifniveau \"{level}\". Brug {', '.join(LEVELS)}.", "ukendt_niveau")
    ren = rens_adresse(adresse)
    if not ren:
        raise TarifFejl("Adressen skal have vej, husnummer og postnummer, fx \"Industrivej 12, 7100 Vejle\".", "ugyldig_adresse")
    svar = praecision = None
    for f in forsoeg(ren):
        r = slaa_adresse_op(f["adresse"], lookup_fetch)
        if r["fundet"]:
            svar, praecision = {"name": r["navn"], "def": r["omraade"]}, f["praecision"]
            break
    if not svar:
        raise TarifFejl(f"Fandt ikke netselskabet for {ren}.", "netselskab_ikke_fundet")
    rows = hent_prisliste(fetch)
    selskab = match_netselskab(svar, netselskaber(rows, level))
    if not selskab:
        raise TarifFejl(f"{svar['name']} (netområde {svar['def']}) har ingen {level}-tarif i Energinets prisliste.", "tarif_ikke_fundet")
    return {"adresse": ren, "praecision": praecision, "netselskab": {"navn": selskab["navn"], "gln": selskab["gln"], "netområde": svar["def"]},
            "niveau": level, "elafgift": elafgift, "perHour": lambda t: tarif_i_timen(rows, selskab["gln"], level, elafgift, t)}


def tarif_fra_eloverblik(charges, elafgift="godtgjort", fetch=None) -> dict:
    """The tariff of a metering point from its charges in Eloverblik ([{ name, owner }]): every tariff the grid company
    puts on the point is looked up in the price list by GLN and name, plus Energinet's own. No level is guessed."""
    fetch = fetch or default_fetch
    net = [c for c in charges or [] if c.get("owner") and c["owner"] != ENERGINET_GLN]
    if not net:
        raise TarifFejl("Eloverblik viste ingen tariffer fra netselskabet på målepunktet.", "ingen_tariffer")
    gln = net[0]["owner"]
    names = list(dict.fromkeys(c["name"] for c in net if c["owner"] == gln))
    params = urlencode({"filter": json.dumps({"GLN_Number": [gln, ENERGINET_GLN], "Note": names + list(ENERGINET.values())}, ensure_ascii=False, separators=(",", ":")), "limit": "0"})
    res = fetch(f"{_datahub_url()}?{params}", timeout=60)
    if not res.ok:
        raise TarifFejl(f"Energinet DatahubPricelist svarede {res.status}", "energinet_fejl")
    rows = parse_prisliste(res.json().get("records"))
    missing = [n for n in names if not any(r["gln"] == gln and r["note"] == n for r in rows)]

    def per_hour(t):
        h, parts = dk_time(t), {}
        for n in names:
            r = _newest(rows, gln, [n], t)
            if r:
                parts[n] = r["priser"][h]
        if not parts:
            return None
        for k, note in ENERGINET.items():
            if k == "elafgift" and elafgift == "godtgjort":
                continue
            r = _newest(rows, ENERGINET_GLN, [note], t)
            if not r:
                return None
            parts[k] = r["priser"][h]
        return {"kr": jsround(sum(parts.values()) * 10000) / 10000, "parts": parts}

    ejer = next((r["ejer"] for r in rows if r["gln"] == gln), None)
    return {"kilde": "Eloverblik (målepunktets tariffer) og Energinets DataHub-prisliste", "netselskab": {"navn": ejer if ejer is not None else gln, "gln": gln},
            "tariffer": names, "mangler_i_prisliste": missing, "elafgift": elafgift, "perHour": per_hour}


# --- The company's own tariff (outside Denmark, or to override) -----------------

def egen_tarif(spec, tz=None) -> dict:
    """A time-of-use grid tariff the company types in, in its own currency per kWh excl. VAT:
      { grundpris, perioder: [{ fra_kl, til_kl, tillaeg, hverdage?, maaneder? }] }
    Each hour costs grundpris plus the tillaeg of every period it falls in (fra_kl ≤ hour < til_kl, over midnight when
    fra_kl > til_kl; weekdays only with hverdage; only in the months listed). Hours are local to the factory."""
    def fejl(m):
        return TarifFejl(f"Egen nettarif: {m}", "ugyldig_tarif")

    if not spec or not isinstance(spec, dict):
        raise fejl("skal være et objekt med grundpris og perioder.")
    grund = _f(spec.get("grundpris") if spec.get("grundpris") is not None else 0)
    if grund is None or grund < 0:
        raise fejl("grundpris skal være et tal på 0 eller mere.")
    perioder = []
    for i, p in enumerate(spec.get("perioder") or []):
        fra, til, x = _f(p.get("fra_kl")), _f(p.get("til_kl")), _f(p.get("tillaeg"))
        if not (fra is not None and til is not None and 0 <= fra <= 23 and 1 <= til <= 24 and fra != til):
            raise fejl(f"periode {i + 1} skal have fra_kl 0–23 og til_kl 1–24.")
        if x is None:
            raise fejl(f"periode {i + 1} mangler tillaeg.")
        md = {int(m) for m in p["maaneder"]} if isinstance(p.get("maaneder"), list) and p["maaneder"] else None
        perioder.append({"fra": fra, "til": til, "tillaeg": x, "hverdage": bool(p.get("hverdage")), "md": md})

    def lbl(v):
        return str(int(v)) if float(v).is_integer() else str(v)

    def per_hour(t):
        d = lokal_dele(t, tz or "Europe/Copenhagen")
        ugedag = (date(d["aar"], d["md"], d["dag"]).weekday() + 1) % 7  # 0 = Sunday, as getUTCDay
        parts = {"grundpris": grund}
        for i, p in enumerate(perioder):
            i_tid = p["fra"] <= d["time"] < p["til"] if p["fra"] < p["til"] else (d["time"] >= p["fra"] or d["time"] < p["til"])
            if i_tid and (not p["hverdage"] or 1 <= ugedag <= 5) and (not p["md"] or d["md"] in p["md"]):
                parts[f"periode {i + 1} ({lbl(p['fra'])}–{lbl(p['til'])})"] = p["tillaeg"]
        return {"kr": jsround(sum(parts.values()) * 10000) / 10000, "parts": parts}

    return {"kilde": "virksomhedens egen nettarif", "netselskab": {"navn": "Egen nettarif"}, "niveau": "egen", "elafgift": None, "perHour": per_hour}
