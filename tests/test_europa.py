"""Energy-Charts' CO₂ forecast is only used when it is plausible next to the last days' measurements."""
import json

import eops.europa as eu
from eops.fetch import Response

HOUR = 3600 * 1000
NOW = 1_800_000_000_000 - (1_800_000_000_000 % HOUR)


def fake(forecast_level):
    def fetch(url, method="GET", headers=None, body=None, timeout=30):
        secs, co2, fc = [], [], []
        for t in range(NOW - 200 * 24 * HOUR, NOW + 2 * 24 * HOUR, HOUR):
            secs.append(t // 1000)
            co2.append(600.0 if t < NOW else None)
            fc.append(forecast_level if t >= NOW else None)
        return Response(200, json.dumps({"unix_seconds": secs, "co2eq": co2, "co2eq_forecast": fc}).encode())
    return fetch


def test_urimelig_prognose_bruges_ikke(monkeypatch):
    monkeypatch.setattr(eu, "_now_ms", lambda: NOW)
    bad = eu.co2_eu_per_hour("CZ", NOW, NOW + 24 * HOUR, fake(18.0))
    assert not bad  # 18 g/kWh next to 600 measured: not used, energi.py forecasts those hours instead
    good = eu.co2_eu_per_hour("CZ", NOW, NOW + 24 * HOUR, fake(580.0))
    assert len(good) == 24 and all(v["source"] == "energy_charts_prognose" for v in good.values())


def test_alle_eu_lande_med_day_ahead_marked():
    lande = {o["land"] for o in eu.OMRAADER.values()} | {"DK"}
    eu27 = {"AT", "BE", "BG", "HR", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE", "IT", "LV", "LT", "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE"}
    assert eu27 <= lande  # every EU country with a coupled day-ahead market (not Cyprus and Malta; Luxembourg is in DE-LU)
