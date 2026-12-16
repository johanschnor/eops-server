"""Learning each line's real power from the electricity meter. A new customer starts with rough figures (kW i drift per
work center, or kWh per unit from the ERP); the meter (Eloverblik, or readings the ERP sends) then says what was used.
For the hours the ERP says a line ran (capacity ledger entries), the model's kWh per line is known hour by hour. The
meter measures the whole site. Least squares on those hours:
  metered kWh(h) = base load + Σ_line factor_line × model kWh_line(h)
gives a factor per line (1.0 = the model is right, 1.3 = the line uses 30 % more) and the base load the model does not
have. A factor is used only when the fit explains enough of the meter (R² ≥ 0.6), lies in 0.3–3, and its own 95 %
interval is at most ± 0.25: lines that often run at the same time can share the explanation in many ways (Render et
al., Quantitative Analysis for Management, ch. 4, multicollinearity). Factors are smoothed over time (each new estimate
moves the stored factor 30 % of the way).
"""
from __future__ import annotations

import math

from ._js import jsround, roundn, to_fixed
from .tid import iso, lokal_til_utc

MIN_TIMER, MIN_DRIFT, MIN_R2, ALFA = 72, 12, 0.6, 0.3
MAKS_USIKKERHED = 0.25
HOUR = 3600 * 1000


def _least_squares(X, y):
    """Solves (XᵀX) b = Xᵀy by Gauss–Jordan elimination, carrying the identity along so the diagonal of (XᵀX)⁻¹ comes
    out too. Returns { b, inv } or None when the system is singular."""
    k = len(X[0])
    A = []
    for i in range(k):
        row = [sum(r[i] * r[j] for r in X) for j in range(k)] + [1.0 if i == j else 0.0 for j in range(k)] + [sum(r[i] * y[n] for n, r in enumerate(X))]
        A.append(row)
    for c in range(k):
        p = c
        for r in range(c + 1, k):
            if abs(A[r][c]) > abs(A[p][c]):
                p = r
        if abs(A[p][c]) < 1e-9:
            return None
        A[c], A[p] = A[p], A[c]
        d = A[c][c]
        A[c] = [v / d for v in A[c]]
        for r in range(k):
            if r != c:
                m = A[r][c]
                if m:
                    A[r] = [a - m * b for a, b in zip(A[r], A[c])]
    return {"b": [row[2 * k] for row in A], "inv": [row[k + i] for i, row in enumerate(A)]}


def estimer_linjefaktorer(maalt: dict, model: dict) -> dict:
    """The factor per line and the base load. maalt: {hour ms: kWh}. model: {hour ms: { line: kWh }}."""
    hours = sorted(t for t in model if t in maalt)
    if len(hours) < MIN_TIMER:
        return {"timer": len(hours), "brugbar": False, "grund": f"Kun {len(hours)} timer med både måling og plan; der skal mindst {MIN_TIMER} til.", "linjer": {}}
    ids = []
    for t in hours:
        for k in model[t]:
            if k not in ids:
                ids.append(k)
    running = {i: sum(1 for t in hours if (model[t].get(i) or 0) > 0) for i in ids}
    used = [i for i in ids if running[i] >= MIN_DRIFT and len(hours) - running[i] >= MIN_DRIFT]
    linjer = {i: {"faktor": None, "timer_i_drift": running[i], "brugbar": False,
                  "grund": "Kører for få timer i perioden." if running[i] < MIN_DRIFT else "Kører næsten hele tiden, så den kan ikke skilles fra grundlasten."}
              for i in ids if i not in used}
    if not used:
        return {"timer": len(hours), "brugbar": False, "grund": "Ingen linje både kører og står stille nok timer.", "linjer": linjer}
    X = [[1] + [model[t].get(i) or 0 for i in used] for t in hours]
    y = [maalt[t] for t in hours]
    ls = _least_squares(X, y)
    if not ls:
        return {"timer": len(hours), "brugbar": False, "grund": "Linjerne kører for ens til at skilles ad.", "linjer": linjer}
    b = ls["b"]
    fit = [sum(v * b[i] for i, v in enumerate(r)) for r in X]
    mean = sum(y) / len(y)
    sse = sum((v - fit[i]) ** 2 for i, v in enumerate(y))
    r2 = 1 - sse / (sum((v - mean) ** 2 for v in y) or 1)
    s2 = sse / max(1, len(hours) - len(X[0]))
    for i, lid in enumerate(used):
        faktor = b[i + 1]
        halv = 1.96 * math.sqrt(max(0, s2 * ls["inv"][i + 1]))
        ok = r2 >= MIN_R2 and 0.3 <= faktor <= 3 and halv <= MAKS_USIKKERHED
        x = {"faktor": roundn(faktor, 2), "usikkerhed": roundn(halv, 2), "timer_i_drift": running[lid], "brugbar": ok}
        if not ok:
            x["grund"] = (f"Modellen forklarer kun {jsround(r2 * 100)} % af målingerne." if r2 < MIN_R2
                          else f"Faktoren {to_fixed(faktor, 2)} er uden for 0,3–3: tjek kW i drift for linjen." if faktor < 0.3 or faktor > 3
                          else f"Faktoren {to_fixed(faktor, 2)} er for usikker (± {to_fixed(halv, 2)}): linjen kører for ofte samtidig med andre til at skilles ad.")
        linjer[lid] = x
    return {"timer": len(hours), "r2": roundn(r2, 2), "grundlast_kw": roundn(b[0], 1), "linjer": linjer, "brugbar": any(x["brugbar"] for x in linjer.values())}


def glat_kalibrering(prev, est, now: int) -> dict:
    """The stored calibration moved toward a new estimate (30 % of the way; the first estimate as it is), without saving."""
    prev = prev or {"linjer": {}, "historik": []}
    if not (est or {}).get("brugbar"):
        return prev
    linjer = dict(prev.get("linjer") or {})
    for lid, x in est["linjer"].items():
        if not x["brugbar"]:
            continue
        old = (linjer.get(lid) or {}).get("faktor")
        faktor = x["faktor"] if old is None else roundn(old + ALFA * (x["faktor"] - old), 3)
        linjer[lid] = {"faktor": faktor, "estimater": ((linjer.get(lid) or {}).get("estimater") or 0) + 1, "opdateret": iso(now)}
    hist = list(prev.get("historik") or []) + [{"tid": iso(now), "timer": est["timer"], "r2": est["r2"], "faktorer": {k: x["faktor"] for k, x in est["linjer"].items()}}]
    return {"linjer": linjer, "grundlast_kw": est["grundlast_kw"], "r2": est["r2"], "opdateret": iso(now), "historik": hist[-60:]}


def linje_kwh_fra_kapacitet(entries, factory) -> dict:
    """The model's kWh per line per hour from what was run: the ERP's capacity ledger entries ({ workCenterNumber,
    itemNumber, postingDate, startingTime, endingTime }, local time). Returns {hour ms: { line: kWh }}."""
    product = {p["number"]: p for p in factory["products"]}
    line = {l["id"]: l for l in factory["lines"]}
    out: dict = {}
    for e in entries or []:
        l = line.get(e.get("workCenterNumber"))
        p = product.get(e.get("itemNumber")) or next((x for x in factory["products"] if x["line"] == e.get("workCenterNumber")), None)
        if not l or not p or not e.get("startingTime") or not e.get("endingTime"):
            continue
        kw = p["unitsPerHour"] * p["kwhPerUnit"] + l["baseKw"]
        d = str(e.get("postingDate"))[:10]
        start = lokal_til_utc(f"{d}T{str(e['startingTime'])[:8]}", factory["timezone"])
        end = lokal_til_utc(f"{d}T{str(e['endingTime'])[:8]}", factory["timezone"])
        if start is None or end is None:
            continue
        if not end > start:
            end += 24 * HOUR  # ran past midnight
        if end - start > 24 * HOUR:
            continue
        t = start - (start % HOUR)
        while t < end:
            part = (min(end, t + HOUR) - max(start, t)) / HOUR
            if part > 0:
                x = out.setdefault(t, {y["id"]: 0 for y in factory["lines"]})
                x[l["id"]] += kw * part
            t += HOUR
    if out:
        frm, to = min(out), max(out)
        for t in range(frm, to + 1, HOUR):
            out.setdefault(t, {y["id"]: 0 for y in factory["lines"]})
    return dict(sorted(out.items()))


def anvend_kalibrering(real: dict, kal) -> dict:
    """The factory with each calibrated line's kWh scaled by its factor (mutates and returns it)."""
    if not (kal or {}).get("linjer"):
        return real

    def f(lid):
        return (kal["linjer"].get(lid) or {}).get("faktor")

    brugt = [l for l in real["lines"] if f(l["id"]) is not None and f(l["id"]) != 1]
    if not brugt:
        return real
    real["lines"] = [{**l, "baseKw": l["baseKw"] * f(l["id"])} if f(l["id"]) is not None else l for l in real["lines"]]
    real["products"] = [{**p, "kwhPerUnit": p["kwhPerUnit"] * f(p["line"]), "setupKwh": (p.get("setupKwh") or 0) * f(p["line"])} if f(p["line"]) is not None else p
                        for p in real["products"]]
    real["kalibrering"] = {"kilde": "elmåleren (Eloverblik) mod de gemte planer", "opdateret": kal.get("opdateret"), "faktorer": {l["id"]: f(l["id"]) for l in brugt},
                           "forklaring": "Hver linjes kWh er ganget med sin faktor, lært af måleren. 1,2 betyder, at linjen bruger 20 % mere, end opsætningen sagde."}
    return real
