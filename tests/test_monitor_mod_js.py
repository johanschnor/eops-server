"""The Monitor ERP client reads the same body from the same Monitor answers as the JavaScript EOPS."""
import gzip
import json
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from eops.fetch import Response
from eops.monitor import MonitorKlient, hent_fra_monitor, minutter
from test_flytteforslag_mod_js import same

FIX = json.loads(gzip.decompress((Path(__file__).parent / "fixtures" / "monitor_js.json.gz").read_bytes()))


def key(url, method):
    u = urlsplit(url)
    return (method, u.path, tuple(sorted(parse_qsl(u.query))))


def test_timespan():
    t = 600000000
    assert minutter(str(90 * t)) == 90 and minutter(30 * t) == 30 and minutter("01:30:00") == 90 and minutter("1.00:00:00") == 1440


def test_monitor_som_js():
    svar = {}
    for r in FIX["recorded"]:
        svar.setdefault(key(r["url"], r["method"]), []).append(r)

    def fetch(url, method="GET", headers=None, body=None, timeout=30):
        lst = svar.get(key(url, method))
        assert lst, f"ikke optaget: {method} {url}"
        r = lst.pop(0)
        return Response(r["status"], r["text"].encode(), r["headers"])

    k = MonitorKlient("https://monitor.test:8001/", "001.1", "EOPS", "hemmelig", "da", fetch, side_str=7)
    r = hent_fra_monitor(k, FIX["indstillinger"], now=FIX["now"], firma="Vesterå (Monitor)")
    same(json.loads(json.dumps(r)), FIX["result"])
