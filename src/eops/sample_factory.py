"""A fictional plastics factory with 14 days of hourly electricity prices, three production lines and four products.
It is the calendar every factory built from an ERP starts from (hours, labels, staffed hours, an example tariff), and a
test bench and demo for the engine. Deterministic (seeded), so the numbers are the same on every run. All names are
made up, and so are the tariffs: they look like a Danish grid company's time zones, but are not any real company's.
"""
from __future__ import annotations

import math
import re
from datetime import date

from ._js import jsround, roundn
from .tid import DK_TZ, iso, lokal_dele, parse_iso, utc_ms

HOUR = 3600 * 1000
DAY = 24 * HOUR
WEEKDAYS = ["man", "tir", "ons", "tor", "fre", "lør", "søn"]


def _imul(a: int, b: int) -> int:
    return ((a & 0xFFFFFFFF) * (b & 0xFFFFFFFF)) & 0xFFFFFFFF


def _i32(x: int) -> int:
    x &= 0xFFFFFFFF
    return x - 0x100000000 if x & 0x80000000 else x


def rng(seed: int):
    """mulberry32, as in the JavaScript sample: the same seed gives the same numbers."""
    state = [seed]

    def nxt():
        s = _i32(state[0])
        s = _i32(s + 0x6D2B79F5)
        state[0] = s
        t = _imul(s ^ ((s & 0xFFFFFFFF) >> 15), 1 | s)
        t = _i32((t + _imul(t ^ (t >> 7), 61 | t)) ^ t) & 0xFFFFFFFF
        return ((t ^ (t >> 14)) & 0xFFFFFFFF) / 4294967296
    return nxt


WEEKDAY_SPOT = [0.42, 0.40, 0.38, 0.38, 0.40, 0.48, 0.78, 1.05, 1.10, 0.95, 0.85, 0.80,
                0.76, 0.74, 0.76, 0.82, 0.98, 1.30, 1.42, 1.35, 1.10, 0.88, 0.70, 0.55]


def _weather(d, h):
    if d == 1 and 17 <= h < 21:
        return 1.9
    if d == 3 and 20 <= h < 22:
        return 0.6
    if d == 4 and 6 <= h < 10:
        return 0.5
    if d in (5, 6):
        return 0.6
    if d == 7:
        return 1.1
    if d == 9:
        return 0.8
    if d == 12 and h < 8:
        return 0.5
    return 1


def _is_storm(d, h):
    return (d == 3 and h >= 22) or (d == 4 and h < 6)


TARIFF = {"lav": 0.12, "høj": 0.36, "spids": 0.95, "fast": 0.15,
          "beskrivelse": "Eksempelsatser: lavlast 00–06, spidslast 17–21, højlast resten af døgnet, plus 0,15 kr./kWh til Energinets tariffer og elafgift på procesel efter godtgørelse. Ikke et rigtigt netselskabs satser."}


def _tariff_zone(h):
    return "lav" if h < 6 else "spids" if 17 <= h < 21 else "høj"


LINES = [
    ["L1", "Sprøjtestøbning stor (robotcelle)", 30, 0.25, True, 150, 400],
    ["L2", "Sprøjtestøbning lille (robotcelle)", 15, 0.25, True, 60, 150],
    ["L3", "Montage og pakning", 5, 3, False, 0, 50],
]
PRODUCTS = [
    ["A", "Fiskekasse 70 L", "L1", 60, 4.2, 1, 200, 38, 50, 1300, 600, 600, 1000],
    ["D", "Pallekasse 600 L", "L1", 8, 28, 1, 200, 420, 4, 64, 30, 32, 32],
    ["B", "Spand 10 L", "L2", 240, 0.35, 1, 60, 9, 400, 4000, 2000, 2100, 2100],
    ["C", "Samlesæt kasse og låg", "L3", 400, 0.05, 0, 0, 52, 100, 1800, 800, 1600, 1600],
]
BOM = {"A": {"PP": 3.2}, "D": {"PP": 28}, "B": {"HDPE": 0.45}, "C": {"KARTON": 0.25}}
WAGES = {"timeløn": 260, "tillæg_aften_nat_weekend": 0.6,
         "fast_bemanding": "Man–fre 06–22 (to skift). Timer i det tidsrum er betalt i forvejen og koster ikke ekstra. Timer uden for koster fuld timeløn plus 60 % tillæg."}
STORAGE = {"pallepladser": 140, "lagerrente_pr_år": 0.20}
CUSTOMERS = [["Nordsø Fiskeauktion (opdigtet)", 3], ["Byggemarked Syd (opdigtet)", 1], ["Agro Logistik (opdigtet)", 2],
             ["Havnens Grossist (opdigtet)", 2], ["Køkkenkæden (opdigtet)", 1]]


class _Cal:
    def __init__(self, tz):
        self.tz = tz

    def local(self, t):
        p = lokal_dele(t, self.tz)
        return {"year": p["aar"], "month": p["md"], "day": p["dag"], "hour": p["time"], "minute": p["min"]}

    def offset(self, t):
        l = self.local(t)
        return utc_ms(l["year"], l["month"], l["day"], l["hour"], l["minute"]) - t

    def midnight(self, y, m, d):
        g = utc_ms(y, m, d)
        return g - self.offset(g)

    def to_ms(self, x):
        if isinstance(x, str):
            if re.match(r"^\d{4}-\d{2}-\d{2}$", x):
                return self.midnight(*(int(v) for v in x.split("-")))
            return parse_iso(x)
        return int(x)

    def monday_on_or_before(self, t):
        l = self.local(t + 12 * HOUR)
        noon = utc_ms(l["year"], l["month"], l["day"], 12)
        back = date(l["year"], l["month"], l["day"]).weekday()  # 0 = Monday
        d = lokal_dele(noon - back * DAY, "UTC")
        return self.midnight(d["aar"], d["md"], d["dag"])

    def next_monday(self, now_ms):
        l = self.local(now_ms)
        noon = utc_ms(l["year"], l["month"], l["day"], 12)
        dow = date(l["year"], l["month"], l["day"]).weekday()
        d = lokal_dele(noon + ((7 - dow) % 7) * DAY, "UTC")
        return self.midnight(d["aar"], d["md"], d["dag"])


def sample_factory(start=None, anchor=None, tz=None, now_ms=None) -> dict:
    """start: the first day of the 14-day horizon ("YYYY-MM-DD" local, an ISO time or ms). anchor: the Monday the
    sample's two weeks count from (default: the Monday of the start's week). tz: the factory's time zone."""
    import time as _time
    cal = _Cal(tz or DK_TZ)
    r = rng(20261130)
    t0 = cal.to_ms(start) if start is not None else cal.next_monday(now_ms if now_ms is not None else int(_time.time() * 1000))
    a0 = cal.monday_on_or_before(cal.to_ms(anchor)) if anchor is not None else cal.monday_on_or_before(t0)
    offset = jsround((t0 - a0) / DAY)
    if offset < 0:
        raise ValueError("Planens start ligger før ankerdagen.")
    day_start = []
    for d in range(15):
        l = cal.local(t0 + d * DAY + 12 * HOUR)
        day_start.append(cal.midnight(l["year"], l["month"], l["day"]))

    hours = []
    for d in range(14):
        a = d + offset
        t = day_start[d]
        while t < day_start[d + 1]:
            l = cal.local(t)
            h = l["hour"]
            weekend = a % 7 >= 5
            noise = 1 + (r() - 0.5) * 0.12
            shape = 0.8 * (0.6 + 0.4 * WEEKDAY_SPOT[h] / 0.9) if weekend else WEEKDAY_SPOT[h]
            spot = 0.02 + r() * 0.04 if _is_storm(a, h) else shape * _weather(a, h) * noise
            co2 = 38 + jsround(r() * 12) if _is_storm(a, h) else jsround(45 + 260 * min(1, spot / 1.6) * (0.9 + r() * 0.2))
            zone = _tariff_zone(h)
            tariff = TARIFF[zone] + TARIFF["fast"]
            hours.append({
                "index": len(hours), "start": iso(t), "day": d, "hour": h,
                "label": f"{WEEKDAYS[a % 7]} {l['day']:02d}.{l['month']:02d} kl. {h:02d}",
                "staffed": not weekend and 6 <= h < 22,
                "spot": roundn(spot, 3), "tariffZone": zone, "tariff": roundn(tariff, 3), "price": roundn(spot + tariff, 3), "co2": co2,
            })
            t += HOUR

    lines = [{"id": i, "name": n, "baseKw": b, "operators": o, "unattendedAtNight": u, "startKwh": sk, "startKr": sr} for i, n, b, o, u, sk, sr in LINES]
    products = [{
        "number": number, "name": name, "line": line, "unitsPerHour": ph, "kwhPerUnit": kwh, "setupHours": sh, "setupKwh": skwh,
        "costPrice": cost, "unitsPerPallet": pp, "stock": stock, "safetyStock": safety, "bom": BOM[number],
        "demand": [0 if (d + offset) % 7 >= 5 else (w1 if d + offset < 7 else w2) for d in range(14)],
    } for number, name, line, ph, kwh, sh, skwh, cost, pp, stock, safety, w1, w2 in PRODUCTS]

    index = {(h["day"], h["hour"]): h["index"] for h in hours}

    def at(d, h):
        if (d, h) not in index:
            raise KeyError(f"Ingen time dag {d} kl. {h}")
        return index[(d, h)]

    return {
        "name": "Plastværket Vesterå (opdigtet)", "area": "DK1",
        "description": "Sprøjtestøbning af kasser og spande. Ét elforbrug, ingen gas, så CO₂-afgiften rammer ikke direkte. Uge 2 har højere efterspørgsel på fiskekasser, så linje L1 skal køre ekstra timer.",
        "start": iso(t0), "anchor": iso(a0), "timezone": cal.tz, "shipHour": 14,
        "hours": hours, "lines": lines, "products": products, "wages": dict(WAGES), "storage": dict(STORAGE), "tariff": dict(TARIFF),
        "ordrer": _sample_orders(products, day_start, cal),
        "baseline": _baseline_plan(at, offset), "moves": {},
    }


def _sample_orders(products, day_start, cal):
    r = rng(20261201)
    out, n = [], 1000

    def d_iso(t):
        l = cal.local(t + 12 * HOUR)
        return f"{l['year']}-{l['month']:02d}-{l['day']:02d}"

    for p in products:
        for d, qty in enumerate(p["demand"]):
            if not qty:
                continue
            parts = 2 + math.floor(r() * 2) if qty >= 100 else 1
            left = qty
            for i in range(parts):
                antal = left if i == parts - 1 else min(left - (parts - 1 - i), max(1, jsround((qty / parts) * (0.6 + r() * 0.8) / 10) * 10))
                if antal <= 0:
                    continue
                left -= antal
                kunde, prioritet = CUSTOMERS[math.floor(r() * len(CUSTOMERS))]
                out.append({"id": f"SO-{n}", "kunde": kunde, "vare": p["number"], "antal": antal, "leveringsdag": d,
                            "ordredato": d_iso(day_start[d] - (2 + math.floor(r() * 19)) * DAY), "prioritet": prioritet,
                            "værdi_kr": jsround(antal * p["costPrice"] * 1.6)})
                n += 1
    return out


def _baseline_plan(at, offset=0):
    runs = []
    for d in range(14):
        a = d + offset
        dow = a % 7
        if dow < 5:
            runs.append({"line": "L1", "product": "D", "from": at(d, 6), "to": at(d, 11)})
            runs.append({"line": "L1", "product": "A", "from": at(d, 11), "to": at(d, 22)})
            runs.append({"line": "L2", "product": "B", "from": at(d, 13), "to": at(d, 22)})
            runs.append({"line": "L3", "product": "C", "from": at(d, 6), "to": at(d, 10)})
        if a >= 6 and (dow == 6 or dow <= 3) and d < 13:
            runs.append({"line": "L1", "product": "A", "from": at(d, 22), "to": at(d + 1, 6)})
    return sorted(runs, key=lambda x: (x["from"], x["line"]))
