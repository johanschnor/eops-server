"""Local time in a time zone (IANA name). The factory's shifts, dates and tariff hours are local to the factory: Danish
time by default, the price area's time zone otherwise (europa.OMRAADER[area]["tz"])."""
from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

DK_TZ = "Europe/Copenhagen"


@lru_cache(maxsize=64)
def _zone(tz: str) -> ZoneInfo:
    return ZoneInfo(tz)


def now_ms() -> int:
    return int(time.time() * 1000)


def lokal_dele(ms: int, tz: str = DK_TZ) -> dict:
    """{ aar, md, dag, time, min } in the time zone."""
    d = datetime.fromtimestamp(ms / 1000, _zone(tz))
    return {"aar": d.year, "md": d.month, "dag": d.day, "time": d.hour, "min": d.minute}


def lokal_dato(ms: int, tz: str = DK_TZ) -> str:
    """"YYYY-MM-DD" in the time zone."""
    d = lokal_dele(ms, tz)
    return f"{d['aar']}-{d['md']:02d}-{d['dag']:02d}"


def utc_ms(y: int, mo: int, d: int, h: int = 0, mi: int = 0) -> int:
    return int(datetime(y, mo, d, h, mi, tzinfo=timezone.utc).timestamp() * 1000)


def lokal_til_utc(tekst, tz: str = DK_TZ):
    """"YYYY-MM-DDTHH:MM…" local in the time zone → UTC ms (None when not a time)."""
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2}))?", str(tekst or ""))
    if not m:
        return None
    som_utc = utc_ms(int(m[1]), int(m[2]), int(m[3]), int(m[4] or 0), int(m[5] or 0))
    gaet = som_utc - 3600 * 1000
    for _ in range(2):
        d = lokal_dele(gaet, tz)
        gaet += som_utc - utc_ms(d["aar"], d["md"], d["dag"], d["time"], d["min"])
    return gaet


def imorgen_i(tz: str = DK_TZ, now: int | None = None) -> str:
    """Tomorrow's date in the time zone."""
    return lokal_dato((now if now is not None else now_ms()) + 24 * 3600 * 1000, tz)


def iso(ms: int) -> str:
    """Date.prototype.toISOString: 2026-12-03T10:00:00.000Z."""
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{int(ms) % 1000:03d}Z"


def parse_iso(s) -> int | None:
    """Date.parse for ISO times (with Z or an offset; a bare date is UTC midnight). None when not a time."""
    if s is None:
        return None
    t = str(s).strip()
    if not t:
        return None
    try:
        if re.match(r"^\d{4}-\d{2}-\d{2}$", t):
            return int(datetime.fromisoformat(t).replace(tzinfo=timezone.utc).timestamp() * 1000)
        d = datetime.fromisoformat(t.replace("Z", "+00:00"))
        if d.tzinfo is None:  # JavaScript reads a date-time without zone as local time; the server runs in UTC
            d = d.replace(tzinfo=timezone.utc)
        return int(d.timestamp() * 1000)
    except ValueError:
        return None
