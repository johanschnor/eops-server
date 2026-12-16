"""Minimum run time and minimum rest time per line, for machines that are not light switches (a furnace, an extruder):
line minDrift (once started, runs at least this many hours) and minHvile (once stopped, stays off at least this many).
Before the plan the line counts as off; a run cut by the end of the plan is not limited."""
from __future__ import annotations


def driftstid_brud(busy, min_drift=0, min_hvile=0) -> dict:
    """The runs and rests that are too short, for the evaluator. busy: per hour whether the line runs.
    Returns { korte_kørsler: [{ fra, timer }], korte_pauser: [{ fra, timer }] } with hour indices."""
    min_drift = min_drift or 0
    min_hvile = min_hvile or 0
    H = len(busy)
    segs = []
    h = 0
    while h < H:
        if not busy[h]:
            h += 1
            continue
        e = h
        while e < H and busy[e]:
            e += 1
        segs.append((h, e))
        h = e
    runs = [{"fra": a, "timer": b - a} for a, b in segs if min_drift > 1 and b < H and b - a < min_drift]
    rests = []
    for i in range(1, len(segs)):
        gap = segs[i][0] - segs[i - 1][1]
        if min_hvile > 1 and gap < min_hvile:
            rests.append({"fra": segs[i - 1][1], "timer": gap})
    return {"korte_kørsler": runs, "korte_pauser": rests}
