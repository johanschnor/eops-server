"""Whole ERP requests give the same answer in Python as in the JavaScript EOPS, on the same recorded outside data
(Energinet, Energy-Charts, ECB) and the same clock."""
import gzip
import json
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import pytest

import eops.energi
import eops.europa
import eops.valuta
from eops.bcforslag import forslag_fra_bc
from eops.fetch import Response
from test_flytteforslag_mod_js import same

FIX = json.loads(gzip.decompress((Path(__file__).parent / "fixtures" / "bcforslag_js.json.gz").read_bytes()))


def key(url):
    u = urlsplit(url)
    return (u.netloc, u.path, tuple(sorted(parse_qsl(u.query))))


REPLAY = {key(u): r for u, r in FIX["recorded"].items()}


def replay(url, method="GET", headers=None, body=None, timeout=30):
    r = REPLAY.get(key(url))
    assert r is not None, f"ikke optaget: {url}"
    return Response(r["status"], r["text"].encode())


@pytest.fixture(autouse=True)
def fast_ur(monkeypatch):
    now = FIX["now"]
    monkeypatch.setattr(eops.energi, "_now_ms", lambda: now)
    monkeypatch.setattr(eops.europa, "_now_ms", lambda: now)
    monkeypatch.setattr(eops.valuta, "now_ms", lambda: now)
    monkeypatch.delenv("EOPS_DATA_DIR", raising=False)
    monkeypatch.delenv("EOPS_FRYS_TIMER", raising=False)


@pytest.mark.parametrize("case", FIX["cases"], ids=[c["name"] for c in FIX["cases"]])
def test_erp_svar_som_js(case):
    r = forslag_fra_bc(case["body"], typer=case["opts"]["typer"], fetch=replay, now=FIX["now"])
    same(json.loads(json.dumps(r)), case["result"])
