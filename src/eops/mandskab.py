"""The shared crew. The operators in a shift can move between the processes, so not every line can run at once: in
each staffed hour the operators needed by the running lines (line operators, at least 1 during a changeover) may not
exceed the crew on duty. fabrik.json: "mandskab": 4, or per shift { "06-14": 4, "14-22": 3 } (local hours, end exclusive)."""
from __future__ import annotations

from ._js import da_num


def mandskab_for(spec, hour: int):
    """The crew per staffed hour from the spec (number or { "HH-HH": n }); None for hours the spec does not cover."""
    if spec is None:
        return None
    if isinstance(spec, (int, float)) and not isinstance(spec, bool):
        return spec
    for rng, n in spec.items():
        a, b = (int(x) for x in rng.split("-"))
        if (a <= hour < b) if a <= b else (hour >= a or hour < b):
            return float(n) if not float(n).is_integer() else int(float(n))
    return None


def anvend_mandskab(real: dict, spec) -> dict:
    """Sets hour["mandskab"] on the staffed hours (mutates and returns the factory; real["mandskab"] describes it)."""
    if spec is None:
        return real
    for h in real["hours"]:
        n = mandskab_for(spec, h["hour"]) if h.get("staffed") else None
        if n is not None:
            h["mandskab"] = n
        else:
            h.pop("mandskab", None)
    need = max(l["operators"] for l in real["lines"])
    crews = [h["mandskab"] for h in real["hours"] if h.get("mandskab") is not None]
    lo = min(crews) if crews else float("inf")
    alle = sum(l["operators"] for l in real["lines"])
    real["mandskab"] = {
        "spec": spec, "operatører_hvis_alle_linjer_kører": alle,
        "note": f"Med {da_num(lo)} operatører kan ikke alle linjer køre på én gang (alle kræver {da_num(alle)}). Planen vælger, hvilke processer der kører hvornår."
        if lo < alle else "Mandskabet rækker til, at alle linjer kører på én gang, så det begrænser ikke planen.",
        **({"advarsel": f"En linje kræver {da_num(need)} operatører, men et skift har kun {da_num(lo)}. Den linje kan ikke køre i det skift."} if lo < need else {}),
    }
    return real
