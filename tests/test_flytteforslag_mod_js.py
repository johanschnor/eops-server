"""The Python engine gives the same answers as the JavaScript EOPS on the same factory (tests/fixtures/*_js.json)."""
import gzip
import json
import math
import time
from pathlib import Path

import pytest

from eops.factory import evaluate_plan
from eops.flytteforslag import flytteforslag

FIX = json.loads(gzip.decompress((Path(__file__).parent / "fixtures" / "flytteforslag_js.json.gz").read_bytes()))


def same(a, b, path="$"):
    """Equal as JSON, numbers within 1e-9 (JavaScript has one number type)."""
    if isinstance(a, bool) or isinstance(b, bool):
        assert a == b, path
    elif isinstance(a, (int, float)) and isinstance(b, (int, float)):
        assert math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9), f"{path}: {a} != {b}"
    elif isinstance(a, dict) and isinstance(b, dict):
        assert set(a) == set(b), f"{path}: keys {sorted(set(a) ^ set(b))}"
        for k in a:
            same(a[k], b[k], f"{path}.{k}")
    elif isinstance(a, list) and isinstance(b, list):
        assert len(a) == len(b), f"{path}: length {len(a)} != {len(b)}"
        for i, (x, y) in enumerate(zip(a, b)):
            same(x, y, f"{path}[{i}]")
    else:
        assert a == b, f"{path}: {a!r} != {b!r}"


def test_evaluering_som_js():
    f = FIX["factory"]
    for e in FIX["evals"]:
        r = json.loads(json.dumps(evaluate_plan(f, e["plan"], per_hour=e["perHour"])))
        same(r, e["result"])


OPT = {"prioritet": "prioritet", "maks": "maks", "typer": "typer", "sprog": "sprog", "frys": "frys", "blokeret": "blokeret"}


@pytest.mark.parametrize("case", FIX["cases"], ids=[c["name"] for c in FIX["cases"]])
def test_flytteforslag_som_js(case):
    t = time.time()
    r = flytteforslag(case["factory"], case["factory"]["baseline"], **{OPT[k]: v for k, v in case["opts"].items()})
    print(f"{case['name']}: {time.time() - t:.1f} s")
    same(json.loads(json.dumps(r)), case["result"])
