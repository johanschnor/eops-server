"""The HTTP server: health, the key, a whole ERP request, the Claude connector's OAuth discovery and login page."""
import json

import pytest
from starlette.testclient import TestClient

import eops.energi
import eops.europa
import eops.valuta
from eops.server import EopsServer
from test_bcforslag_mod_js import FIX, replay
from test_flytteforslag_mod_js import same

KEY = "k" * 40


@pytest.fixture
def env(tmp_path, monkeypatch):
    now = FIX["now"]
    for m in (eops.energi, eops.europa, eops.valuta):
        monkeypatch.setattr(m, "default_fetch", replay)
    monkeypatch.setattr(eops.energi, "MIN_GAP_S", 0)
    monkeypatch.setenv("ENERGY_CHARTS_INTERVAL_MS", "0")
    monkeypatch.setattr(eops.energi, "_now_ms", lambda: now)
    monkeypatch.setattr(eops.europa, "_now_ms", lambda: now)
    monkeypatch.setattr(eops.valuta, "now_ms", lambda: now)
    monkeypatch.delenv("EOPS_FRYS_TIMER", raising=False)
    return {"EOPS_DATA_DIR": str(tmp_path / "data"), "EOPS_API_NOEGLE": KEY}


def test_sundhed_og_noegle(env):
    s = EopsServer({**env, "EOPS_API_NOEGLE": "kort"})
    c = TestClient(s.app())
    h = c.get("/healthz")
    assert h.status_code == 503 and "EOPS_API_NOEGLE" in h.json()["problemer"][0]
    s = EopsServer(env)
    c = TestClient(s.app())
    assert c.get("/healthz").json()["status"] == "ok"
    assert c.post("/api/bc/flytteforslag", json={}, headers={"authorization": "Bearer forkert"}).status_code == 401
    assert "EOPS-server" in c.get("/").text and c.post("/mcp", json={}).status_code == 404  # no connector without its settings


def test_erp_kald_gennem_serveren(env, monkeypatch):
    case = FIX["cases"][0]
    import eops.bcforslag
    monkeypatch.setattr(eops.bcforslag, "now_ms", lambda: FIX["now"])
    s = EopsServer(env)
    monkeypatch.delenv("EOPS_DATA_DIR")  # the recording is of the range fetched without the local history
    c = TestClient(s.app())
    r = c.post("/api/bc/flytteforslag", json=case["body"], headers={"authorization": f"Bearer {KEY}"})
    assert r.status_code == 200, r.text
    got = r.json()
    same(got, case["result"])
    assert json.load(open(f"{env['EOPS_DATA_DIR']}/seneste-bc.json"))["body"]["firma"] == "Vesterå"


def test_claude_connector_oauth(env):
    s = EopsServer({**env, "EOPS_PUBLIC_URL": "https://eops.example.test", "EOPS_CLAUDE_ADGANGSKODE": "en-lang-adgangskode"})
    with TestClient(s.app(), base_url="https://eops.example.test") as c:
        meta = c.get("/.well-known/oauth-authorization-server").json()
        assert meta["registration_endpoint"].endswith("/register") and "S256" in meta["code_challenge_methods_supported"]
        assert c.get("/.well-known/oauth-protected-resource/mcp").json()["resource"].startswith("https://eops.example.test")
        assert c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).status_code == 401
        reg = c.post("/register", json={"redirect_uris": ["https://claude.ai/api/mcp/auth_callback"], "client_name": "Claude",
                                        "token_endpoint_auth_method": "none", "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"]}).json()
        import base64, hashlib, secrets
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        a = c.get("/authorize", params={"client_id": reg["client_id"], "redirect_uri": "https://claude.ai/api/mcp/auth_callback", "response_type": "code",
                                        "code_challenge": challenge, "code_challenge_method": "S256", "state": "x", "scope": "eops"}, follow_redirects=False)
        assert a.status_code in (302, 307) and "/login?r=" in a.headers["location"]
        r = a.headers["location"].split("r=")[1]
        assert c.post("/login", data={"r": r, "adgangskode": "forkert"}).status_code == 401
        ok = c.post("/login", data={"r": r, "adgangskode": "en-lang-adgangskode"}, follow_redirects=False)
        code = ok.headers["location"].split("code=")[1].split("&")[0]
        tok = c.post("/token", data={"grant_type": "authorization_code", "code": code, "redirect_uri": "https://claude.ai/api/mcp/auth_callback",
                                     "client_id": reg["client_id"], "code_verifier": verifier}).json()
        assert tok["access_token"]
        tools = c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                       headers={"authorization": f"Bearer {tok['access_token']}", "accept": "application/json, text/event-stream", "mcp-protocol-version": "2025-06-18"})
        assert tools.status_code == 200, tools.text
        names = [t["name"] for t in tools.json()["result"]["tools"]]
        assert {"omraader", "energi_naeste_dogn", "flytteforslag", "procesprofil", "eops_status"} <= set(names)


def test_nyt_omraade_hentes_i_baggrunden(env, monkeypatch):
    """A request for an area without history starts fetching it and is told to try again, instead of hanging."""
    import threading
    case = FIX["cases"][2]  # DE
    s = EopsServer({**env, "EOPS_HISTORIK_VENT_S": "0.2"})
    hold = threading.Event()
    monkeypatch.setattr("eops.server.history_spot", lambda *a, **k: hold.wait(5))
    monkeypatch.setattr("eops.server.history_co2", lambda *a, **k: None)
    c = TestClient(s.app())
    r = c.post("/api/bc/flytteforslag", json=case["body"], headers={"authorization": f"Bearer {KEY}"})
    hold.set()
    assert r.status_code == 503 and r.json()["kode"] == "henter_historik" and "DE" in r.json()["besked"] and r.headers["retry-after"] == "300"
