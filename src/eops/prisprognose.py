"""Forecast of spot price and CO₂ per hour beyond what is published, from two things:
  season: the same time of year in previous years (shifted 52 weeks, so weekdays line up), which says how the level
          normally moves from the recent weeks to the target days, and the daily and weekly shape
  recent weeks: the level and shape of the last weeks, and a damped trend over the last four weeks
Four models are compared in a backtest on past data:
  sidste_uge   the same hour one week before the last known value (the usual naive benchmark)
  sæson        recent level × seasonal change × hour/weekday shape (half recent weeks, half earlier years)
  sæson_trend  as sæson, plus the recent trend, damped so it fades over a week
  maaned       same time last year (±14 days, per weekday type and hour) × the deviation of the last 30 days from the
               same 30 days last year
Pure functions on a dict {hour ms: value}; fetching is in energi.py. Holidays count as weekdays.
"""
from __future__ import annotations

import math
from datetime import datetime

from ._js import mean
from .tid import _zone

HOUR = 3600 * 1000
DAY = 24 * HOUR
WEEK = 7 * DAY
YEAR52 = 52 * WEEK
MODELS = ["sidste_uge", "sæson", "sæson_trend", "maaned"]
TS_GRAENSE = 4

_local_cache: dict = {}


def _local(t: int) -> str:
    v = _local_cache.get(t)
    if v is None:
        d = datetime.fromtimestamp(t / 1000, _zone("Europe/Copenhagen"))
        typ = "lør" if d.weekday() == 5 else "søn" if d.weekday() == 6 else "hverdag"
        v = f"{typ}|{d.hour}"
        if len(_local_cache) > 200000:
            _local_cache.clear()
        _local_cache[t] = v
    return v


def _values(history: dict, frm: int, to: int) -> list:
    out = []
    t = frm - (frm % HOUR)
    while t < to:
        v = history.get(t)
        if v is not None:
            out.append((t, v))
        t += HOUR
    return out


def _shape(pairs):
    """Mean per (weekday type, hour) divided by the overall mean. None when the window has too little data."""
    alle = mean(v for _, v in pairs)
    if alle is None or len(pairs) < 24 * 7 or abs(alle) < 0.01:
        return None
    acc: dict = {}
    for t, v in pairs:
        a = acc.setdefault(_local(t), [0.0, 0])
        a[0] += v
        a[1] += 1
    return {k: s / n / alle for k, (s, n) in acc.items()}


def _season_ratio(history, recent_from, recent_to, target_from, target_to, years):
    """Seasonal change from the recent window to the target window, from previous years: geometric mean of the
    ratios, kept within 0.5–2 so one odd year cannot run away with it."""
    logs = []
    for y in years:
        a = mean(v for _, v in _values(history, target_from - y * YEAR52, target_to - y * YEAR52))
        b = mean(v for _, v in _values(history, recent_from - y * YEAR52, recent_to - y * YEAR52))
        if a is not None and b is not None and a > 0.02 and b > 0.02:
            logs.append(math.log(a / b))
    if not logs:
        return 1
    return min(2, max(0.5, math.exp(mean(logs))))


def _trend_per_day(history, last_known):
    """Slope per day of the daily means over the last 28 days (least squares)."""
    days = []
    for d in range(27, -1, -1):
        m = mean(v for _, v in _values(history, last_known - (d + 1) * DAY, last_known - d * DAY))
        if m is not None:
            days.append((27 - d, m))
    if len(days) < 14:
        return 0
    mx, my = mean(x for x, _ in days), mean(y for _, y in days)
    sxx = sum((x - mx) ** 2 for x, _ in days)
    return sum((x - mx) * (y - my) for x, y in days) / sxx


def forecast(history: dict, targets: list, last_known: int, model: str = "sæson", years=(1, 2), recent_days: int = 14) -> dict:
    """Forecasts `targets` (hour ms) from `history` known up to `last_known` (exclusive). Returns {target: value}."""
    out: dict = {}
    if not targets:
        return out
    if model == "maaned":
        recent = mean(v for _, v in _values(history, last_known - 30 * DAY, last_known))
        last_year = mean(v for _, v in _values(history, last_known - 30 * DAY - YEAR52, last_known - YEAR52))
        ratio = min(2, max(0.5, recent / last_year)) if recent is not None and last_year is not None and last_year > 0.01 else 1
        by_day: dict = {}
        for t in targets:
            day = math.floor((t - last_known) / DAY)
            if day not in by_day:
                c = last_known + day * DAY + DAY // 2 - YEAR52
                acc: dict = {}
                for tt, v in _values(history, c - 14 * DAY, c + 14 * DAY):
                    a = acc.setdefault(_local(tt), [0.0, 0])
                    a[0] += v
                    a[1] += 1
                by_day[day] = {k: s / n for k, (s, n) in acc.items()}
            ly = by_day[day].get(_local(t))
            v = ly * ratio if ly is not None else recent
            if v is not None:
                out[t] = v
        return out
    if model == "sidste_uge":
        for t in targets:
            s = t - WEEK
            while s >= last_known:
                s -= WEEK
            v = history.get(s)
            if v is not None:
                out[t] = v
        return out
    recent = _values(history, last_known - recent_days * DAY, last_known)
    level = mean(v for _, v in recent)
    if level is None:
        return out
    recent_shape = _shape(_values(history, last_known - 28 * DAY, last_known))
    slope = _trend_per_day(history, last_known) if model == "sæson_trend" else 0
    by_day = {}
    for t in targets:
        day = math.floor((t - last_known) / DAY)
        if day not in by_day:
            c = last_known + day * DAY + DAY // 2
            ratio = _season_ratio(history, last_known - recent_days * DAY, last_known, c - 7 * DAY, c + 7 * DAY, years)
            season_pairs = [p for y in years for p in _values(history, c - 14 * DAY - y * YEAR52, c + 14 * DAY - y * YEAR52)]
            by_day[day] = (ratio, _shape(season_pairs))
    phi = 0.8
    for t in targets:
        days_ahead = (t - last_known) / DAY
        ratio, s_shape = by_day[math.floor(days_ahead)]
        k = _local(t)
        parts = [x for x in ((recent_shape or {}).get(k), (s_shape or {}).get(k)) if x is not None]
        f = mean(parts) if parts else 1
        # Damped trend: the sum of phi^i for i = 1..days ahead, so it adds at most phi/(1-phi) = 4 days of slope.
        damped = slope * (phi * (1 - phi ** days_ahead)) / (1 - phi) if slope else 0
        out[t] = (level + damped) * ratio * f
    return out


def vaelg_model(models: dict) -> dict:
    """The model with the lowest MAE among those whose tracking signal is within ±TS_GRAENSE; if every model is biased,
    the lowest MAE anyway, flagged (alle_skaeve)."""
    ranked = sorted(((m, r) for m, r in models.items() if r.get("mae") is not None), key=lambda x: x[1]["mae"])
    unbiased = [(m, r) for m, r in ranked if r.get("ts") is None or abs(r["ts"]) <= TS_GRAENSE]
    pick = unbiased[0] if unbiased else ranked[0] if ranked else None
    out = {"best": pick[0] if pick else "sæson"}
    if ranked and not unbiased:
        out["alle_skaeve"] = True
    return out


def backtest(history: dict, origins: list, from_day: float = 1, to_day: float = 14, years=(1, 2), models=None) -> dict:
    """From each origin, forecast from_day–to_day days ahead with only the data known then, and compare with what
    happened. Returns per model { mae, rmse, bias, ts, n } and the best model.
      rmse  the root of the mean squared error: the estimate of the forecast error's standard deviation (Silver, Pyke &
            Thomas §3.5.1, pp. 107–108, who recommend it over 1.25 × MAD), used to weigh a move against the error
      ts    tracking signal: the sum of each origin's mean error over the mean absolute of those (Stevenson ch. 3,
            p. 109). Beyond ±4 the model is biased: it is then only chosen if every model is."""
    models = models or MODELS
    res = {m: {"abs": 0.0, "err": 0.0, "sq": 0.0, "n": 0, "per_origin": []} for m in models}
    for o in origins:
        targets = []
        t = o + int(from_day * DAY)
        while t < o + to_day * DAY:
            if t in history:
                targets.append(t)
            t += HOUR
        if not targets:
            continue
        known = {k: v for k, v in history.items() if k < o}
        for m in models:
            f = forecast(known, targets, o, model=m, years=years)
            oe, on = 0.0, 0
            for t in targets:
                p = f.get(t)
                if p is None:
                    continue
                e = p - history[t]
                r = res[m]
                r["abs"] += abs(e)
                r["err"] += e
                r["sq"] += e * e
                r["n"] += 1
                oe += e
                on += 1
            if on:
                res[m]["per_origin"].append(oe / on)

    def tracking_signal(xs):
        if len(xs) < 3:
            return None
        mad = sum(abs(x) for x in xs) / len(xs)
        return sum(xs) / mad if mad > 0 else None

    out = {m: {"mae": r["abs"] / r["n"] if r["n"] else None, "rmse": math.sqrt(r["sq"] / r["n"]) if r["n"] else None,
               "bias": r["err"] / r["n"] if r["n"] else None, "ts": tracking_signal(r["per_origin"]), "n": r["n"]} for m, r in res.items()}
    return {"models": out, **vaelg_model(out), "origins": len(origins)}
