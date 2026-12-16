"""EOPS server: the company's own backend, run by the company itself (its own Azure, a container or a server in the
basement). No accounts, no database and nothing shared with anyone: one API key the company makes, and a data folder
for the price history and what the meter has taught. Free to use (PolyForm Shield 1.0.0, see LICENSE).

The Business Central extension, the Odoo module and the Monitor ERP client call POST /api/bc/flytteforslag with the key
(bcforslag.py). Business Central in the cloud runs at Microsoft, so the server must be reachable over HTTPS.

Settings (environment variables):
  EOPS_API_NOEGLE    the key the ERP sends (at least 32 characters; `eops-server --ny-noegle` makes one)
  EOPS_DATA_DIR      where the price history and the learned line factors are kept (default ./eops-data)
  ELOVERBLIK_TOKEN   optional: the company's Eloverblik key, so the server learns each line's real power (Denmark only)
  ENTSOE_API_TOKEN   optional: an ENTSO-E key, only needed for Ireland (IE)
  EOPS_OMRAADE       optional: the price area (DK1, DE, SE3 …), so the price history is fetched for it at startup
  EOPS_PUBLIC_URL    optional, with EOPS_CLAUDE_ADGANGSKODE: the server's own https address; turns on the Claude
                     connector at <address>/mcp, with a login only the company has (login.py)
  EOPS_CLAUDE_ADGANGSKODE  the password for that login (at least 12 characters)
  MONITOR_URL        optional: Monitor ERP's API (https://host:8001) instead of Business Central, with MONITOR_FIRMA
                     (e.g. 001.1), MONITOR_SPROG (sv/da/en), MONITOR_BRUGER, MONITOR_KODE and MONITOR_CA_FIL (monitor.py)
  EOPS_PLANLAEGGER_ADGANGSKODE  with Monitor: the planner's page /planlaegger (at least 12 characters)
  EOPS_MONITOR_HENT_KL  with Monitor: fetch suggestions every weekday at this local time, e.g. 13:45
  EOPS_HISTORIK_VENT_S  how long a call waits for the price history being fetched before it is told to try again (60)
  EOPS_FRYS_TIMER    frozen zone: the first hours of the plan (from midnight tomorrow) that no move may touch, 0–72 (0)
  PORT               default 8080
"""
from __future__ import annotations

import argparse
import base64
import hmac
import html
import json
import os
import re
import secrets
import sys
import threading
import time
from datetime import datetime

import anyio
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from starlette.routing import Route

from . import __version__
from .bcforslag import eloverblik_maaler, forslag_fra_bc, omraade_fra_postnummer
from .energi import AREAS, history_co2, history_spot
from .europa import omraade_tz
from .monitor import MONITOR_TYPER, hent_fra_monitor, monitor_fra_miljoe, monitor_klient, skriv_forslag
from .tid import _zone, iso, now_ms

HOUR = 3600 * 1000
VARM_MAKS_PAUSE = 900  # seconds a background fetch may wait when Energinet or Energy-Charts asks for a pause


def _esc(x) -> str:
    return html.escape("" if x is None else str(x), quote=True)


def _tal(x) -> str:
    return f"{round(float(x or 0)):,}".replace(",", ".")


class EopsServer:
    def __init__(self, env=None):
        env = env if env is not None else os.environ
        self.env = env
        self.data = os.path.abspath(env.get("EOPS_DATA_DIR") or "eops-data")
        os.environ["EOPS_DATA_DIR"] = self.data  # energi.py keeps the history here
        os.makedirs(self.data, exist_ok=True)
        self.key = env.get("EOPS_API_NOEGLE") or ""
        self.kal_fil = os.path.join(self.data, "kalibrering-bc.json")
        self.seneste_fil = os.path.join(self.data, "seneste-bc.json")
        self.public_url = (env.get("EOPS_PUBLIC_URL") or "").rstrip("/")
        self.claude_pw = env.get("EOPS_CLAUDE_ADGANGSKODE") or ""
        self.claude_on = bool(self.public_url) and len(self.claude_pw) >= 12
        self.status = {"startet": iso(now_ms()), "sidste_kald": None, "sidste_svar": None, "kald": 0, "historik": None}
        self.monitor_cfg = monitor_fra_miljoe(env)
        self.plan_pw = env.get("EOPS_PLANLAEGGER_ADGANGSKODE") or ""
        self.hent_kl = re.match(r"^(\d{1,2}):(\d{2})$", env.get("EOPS_MONITOR_HENT_KL") or "")
        self.mon_indst_fil = os.path.abspath(env.get("MONITOR_INDSTILLINGER") or os.path.join(self.data, "monitor-indstillinger.json"))
        self.mon_forslag_fil = os.path.join(self.data, "monitor-forslag.json")
        mc = self.monitor_cfg
        self.problems = [p for p in [
            None if len(self.key) >= 32 else "EOPS_API_NOEGLE mangler eller er kortere end 32 tegn. Lav en med: eops-server --ny-noegle",
            "EOPS_CLAUDE_ADGANGSKODE mangler eller er kortere end 12 tegn, så Claude-connectoren er slået fra." if self.public_url and len(self.claude_pw) < 12 else None,
            "Monitor: MONITOR_FIRMA, MONITOR_BRUGER og MONITOR_KODE skal sættes sammen med MONITOR_URL." if mc and not (mc.get("firma") and mc.get("bruger") and mc.get("kode")) else None,
            "Monitor: EOPS_PLANLAEGGER_ADGANGSKODE mangler eller er kortere end 12 tegn, så planlæggerens side er slået fra." if mc and len(self.plan_pw) < 12 else None,
        ] if p]
        self.seneste = self._read(self.seneste_fil)
        self.busy = threading.Lock()
        self.monitor = monitor_klient(mc) if mc and mc.get("firma") and mc.get("bruger") and mc.get("kode") else None
        self.mon_forslag = self._read(self.mon_forslag_fil)
        self.csrf = secrets.token_urlsafe(24)
        self.besked = ""
        self.opvarmning = None
        self._varm_done = threading.Event()

    # --- helpers -----------------------------------------------------------
    @staticmethod
    def _read(f):
        try:
            with open(f, encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return None

    @staticmethod
    def _write(f, v):
        with open(f + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(v, fh, ensure_ascii=False, indent=2)
        os.replace(f + ".tmp", f)

    def key_ok(self, given) -> bool:
        return len(self.key) >= 32 and hmac.compare_digest(str(given or "").encode(), self.key.encode())

    def _bearer(self, request: Request):
        m = re.match(r"^Bearer (.+)$", request.headers.get("authorization") or "")
        return m[1] if m else None

    def _maaler(self):
        tok = os.environ.get("ELOVERBLIK_TOKEN")
        return eloverblik_maaler(tok) if tok else None

    # --- the price history at startup ------------------------------------------
    def omraader_at_varme(self) -> list:
        ind = ((self.seneste or {}).get("body") or {}).get("indstillinger") or (self.monitor_indstillinger() if self.monitor else {})
        kendt = str(self.env.get("EOPS_OMRAADE") or ind.get("omraade") or "").upper().replace("_", "-")
        if kendt:
            return [kendt] if kendt in AREAS else []
        m = re.search(r"\b(\d{4})\b(?!.*\b\d{4}\b)", ind.get("adresse") or "")
        return [omraade_fra_postnummer(m[1])] if m else ["DK1", "DK2"]

    def opvarm(self, omr=None):
        """The history for the forecast after tomorrow: about two years back, fetched once when the server starts and
        kept in the data folder; after that a call takes seconds and a restart only fetches the hours since. A failed
        fetch is tried again every 10 minutes. omr: the areas (default the server's own)."""
        omr = omr or self.omraader_at_varme()
        if not omr or self.opvarmning:
            return
        t0 = time.time()
        to = now_ms()
        frm = to - (2 * 364 + 110) * 24 * HOUR
        done = threading.Event()
        self.opvarmning = {"områder": omr, "startet": t0, "færdig": done}

        def run():
            try:
                for area in omr:
                    history_spot(area, frm, to, None, VARM_MAKS_PAUSE)
                    history_co2(area, frm, to, None, VARM_MAKS_PAUSE)
                self.status["historik"] = f"{' og '.join(omr)}, hentet {iso(now_ms())}"
                print(f"Prishistorik for {' og '.join(omr)} klar på {round(time.time() - t0)} s.", flush=True)
            except Exception as err:  # noqa: BLE001
                self.status["historik"] = f"fejl: {err}"
                print(f"OBS: prishistorikken for {' og '.join(omr)} kunne ikke hentes nu ({err}). Prøver igen om 10 minutter.", flush=True)
                threading.Timer(600, lambda: self.opvarm(omr)).start()
            finally:
                self.opvarmning = None
                done.set()
        threading.Thread(target=run, daemon=True).start()

    def har_historik(self, area) -> bool:
        return os.path.exists(os.path.join(self.data, "historik", f"spot-{area}.json"))

    def omraade_i(self, body) -> str | None:
        """The price area a request is for, as bcforslag.py reads it."""
        ind = (body or {}).get("indstillinger") or {}
        if ind.get("omraade"):
            a = str(ind["omraade"]).upper().replace("_", "-")
            return a if a in AREAS else None
        m = re.search(r"\b(\d{4})\b(?!.*\b\d{4}\b)", ind.get("adresse") or "")
        return omraade_fra_postnummer(m[1]) if m else "DK1"

    def varm_omraade(self, body):
        """A request for an area whose history the server does not have yet starts fetching it in the background, so
        the request does not hang for minutes (longer than the ERP waits); it is then told to try again."""
        area = self.omraade_i(body)
        if area and not self.har_historik(area) and not self.opvarmning:
            self.opvarm([area])

    def vent_paa_historik(self, s=None):
        """Waits up to s seconds for the history being fetched. Gives None when it is ready, else what to tell the caller."""
        s = s if s is not None else float(self.env.get("EOPS_HISTORIK_VENT_S") or 60)
        o = self.opvarmning
        if not o:
            return None
        o["færdig"].wait(s)
        if not self.opvarmning:
            return None
        mn = round((time.time() - o["startet"]) / 60)
        return (f"EOPS-serveren henter elpriser og CO₂ for de seneste to år ({' og '.join(o['områder'])}) første gang. Det tager typisk 5–10 minutter og "
                f"{f'startede for {mn} min. siden' if mn else 'er lige startet'}. Prøv igen om et par minutter.")

    # --- routes ------------------------------------------------------------
    async def healthz(self, _request):
        body = {"status": "fejl" if self.problems else "ok", "version": __version__}
        if self.problems:
            body["problemer"] = self.problems
        return JSONResponse(body, status_code=503 if self.problems else 200)

    async def forside(self, _request):
        kal = self._read(self.kal_fil)

        def row(k, v):
            return f"<tr><th>{_esc(k)}</th><td>{_esc(v)}</td></tr>"
        s = self.seneste
        erp = (f"Monitor ERP ({self.monitor_cfg['url']}, firma {self.monitor_cfg['firma']}), planlæggerens side: {'/planlaegger' if len(self.plan_pw) >= 12 else 'slået fra'}"
               if self.monitor else "Business Central eller Odoo")
        hist = f"hentes nu ({' og '.join(self.opvarmning['områder'])})" if self.opvarmning else (self.status["historik"] or "ikke hentet endnu")
        lin = ", ".join(f"{k} {x.get('faktor')}" for k, x in (kal or {}).get("linjer", {}).items()) if (kal or {}).get("linjer") else "ingen endnu"
        top = f'<p class="bad">{"<br>".join(_esc(p) for p in self.problems)}</p>' if self.problems else f"<p>Klar til {'Monitor ERP' if self.monitor else 'Business Central og Odoo'}.</p>"
        rows = "".join([
            row("Version", __version__), row("Licens", "Gratis at bruge (PolyForm Shield 1.0.0)"), row("Startet", self.status["startet"]),
            row("Hentninger af forslag", self.status["kald"]), row("Sidste kald", self.status["sidste_kald"] or "ingen endnu"), row("Sidste svar", self.status["sidste_svar"] or "-"),
            row("ERP", erp), row("Elmåler", "forbundet" if os.environ.get("ELOVERBLIK_TOKEN") else "ikke forbundet"),
            row("Claude-connector", f"{self.public_url}/mcp" if self.claude_on else "slået fra"),
            row("Seneste data fra ERP", f"{s.get('kilde') or 'Business Central'}, {s['modtaget']}, {len(s['body'].get('productionOrders') or [])} produktionsordrer" if s else "ingen endnu"),
            row("Lærte linjefaktorer", lin), row("Prishistorik", hist), row("Data", self.data)])
        return HTMLResponse(
            '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>EOPS-server</title>'
            "<style>body{font:15px/1.5 system-ui,sans-serif;max-width:640px;margin:6vh auto;padding:0 16px;color:#14201d;background:#f3f5f4}h1{font-size:28px}"
            "table{border-collapse:collapse;width:100%;background:#fff;border:1px solid #d9e0dd}th,td{text-align:left;padding:8px 12px;border-bottom:1px solid #d9e0dd;"
            "vertical-align:top}th{width:40%;color:#5a6763;font-weight:500}.bad{color:#b5650f}</style>"
            f"<h1>EOPS-server</h1>{top}<table>{rows}</table>")

    async def bc_flytteforslag(self, request: Request):
        if not self.key_ok(self._bearer(request)):
            return JSONResponse({"status": "fejl", "besked": "Forkert API-nøgle. Den skal være den samme som EOPS_API_NOEGLE på serveren."}, status_code=401)
        try:
            body = await request.json()
        except ValueError:
            return JSONResponse({"status": "fejl", "besked": "Indholdet skal være et JSON-objekt."}, status_code=400)
        if not self.busy.acquire(blocking=False):
            return JSONResponse({"status": "fejl", "besked": "Forslagene er ved at blive beregnet. Prøv igen om et øjeblik."}, status_code=429)
        try:
            self.varm_omraade(body)
            venter = await anyio.to_thread.run_sync(self.vent_paa_historik)
            if venter:
                return JSONResponse({"status": "fejl", "kode": "henter_historik", "besked": venter}, status_code=503, headers={"Retry-After": "300"})
            t0 = time.time()
            try:
                r = await anyio.to_thread.run_sync(lambda: forslag_fra_bc(body, maaler_fn=self._maaler(), kalibrering=self._read(self.kal_fil)))
            except Exception as err:  # noqa: BLE001
                print(f"flytteforslag: {err}", file=sys.stderr, flush=True)
                self.status["sidste_svar"] = f"fejl: {err}"
                return JSONResponse({"status": "fejl", "besked": f"Forslagene kunne ikke beregnes: {err}"}, status_code=502)
            if (r.get("kalibrering") or {}).get("status") == "lært":
                self._write(self.kal_fil, r["kalibrering"]["gemt"])
            if r.get("status") == "ok":
                self.seneste = {"modtaget": iso(now_ms()), "kilde": str(body.get("kilde") or "Business Central")[:40], "body": body}
                self._write(self.seneste_fil, self.seneste)
            if (r.get("kalibrering") or {}).get("gemt"):
                g = r["kalibrering"]["gemt"]
                r["kalibrering"]["gemt"] = {"linjer": g.get("linjer"), "grundlast_kw": g.get("grundlast_kw"), "r2": g.get("r2")}
            self.status["kald"] += 1
            self.status["sidste_kald"] = iso(now_ms())
            self.status["sidste_svar"] = f"{r.get('status')}, {len(r.get('forslag') or [])} forslag, {time.time() - t0:.1f} s"
            print(f"flytteforslag: {self.status['sidste_svar']}", flush=True)
            return JSONResponse(r, status_code=400 if r.get("status") == "fejl" else 200)
        finally:
            self.busy.release()

    # --- Monitor ERP ---------------------------------------------------------
    def monitor_indstillinger(self) -> dict:
        return self._read(self.mon_indst_fil) or {}

    def hent_monitor_forslag(self) -> dict:
        if not self.monitor:
            raise RuntimeError("Monitor er ikke sat op.")
        if not self.busy.acquire(blocking=False):
            e = RuntimeError("Forslagene er ved at blive beregnet. Prøv igen om et øjeblik.")
            e.status = 429
            raise e
        try:
            venter = self.vent_paa_historik()
            if venter:
                e = RuntimeError(venter)
                e.status = 503
                raise e
            t0 = time.time()
            try:
                h = hent_fra_monitor(self.monitor, self.monitor_indstillinger(), firma="Monitor ERP")
                r = forslag_fra_bc(h["body"], typer=MONITOR_TYPER, maaler_fn=self._maaler(), kalibrering=self._read(self.kal_fil))
            except Exception as err:
                self.status["sidste_svar"] = f"Monitor-fejl: {err}"
                raise
            if (r.get("kalibrering") or {}).get("status") == "lært":
                self._write(self.kal_fil, r["kalibrering"]["gemt"])
            if (r.get("kalibrering") or {}).get("gemt"):
                g = r["kalibrering"]["gemt"]
                r["kalibrering"]["gemt"] = {"linjer": g.get("linjer"), "grundlast_kw": g.get("grundlast_kw"), "r2": g.get("r2")}
            if r.get("status") == "ok":
                self.seneste = {"modtaget": h["hentet"], "kilde": "Monitor ERP", "body": h["body"]}
                self._write(self.seneste_fil, self.seneste)
            self.mon_forslag = {"hentet": h["hentet"], "svar": r, "kort": h["kort"], "behandlet": {}}
            self._write(self.mon_forslag_fil, self.mon_forslag)
            self.status["kald"] += 1
            self.status["sidste_kald"] = iso(now_ms())
            self.status["sidste_svar"] = f"Monitor: {r.get('status')}, {len(r.get('forslag') or [])} forslag, {time.time() - t0:.1f} s"
            print(f"flytteforslag: {self.status['sidste_svar']}", flush=True)
            return r
        finally:
            self.busy.release()

    async def monitor_api(self, request: Request):
        if not self.key_ok(self._bearer(request)):
            return JSONResponse({"status": "fejl", "besked": "Forkert API-nøgle."}, status_code=401)
        if not self.monitor:
            return JSONResponse({"status": "fejl", "besked": "Monitor er ikke sat op på serveren (MONITOR_URL m.fl.)."}, status_code=404)
        try:
            r = await anyio.to_thread.run_sync(self.hent_monitor_forslag)
            return JSONResponse(r, status_code=400 if r.get("status") == "fejl" else 200)
        except Exception as err:  # noqa: BLE001
            return JSONResponse({"status": "fejl", "besked": str(err)}, status_code=getattr(err, "status", 502))

    def _plan_ok(self, request: Request) -> bool:
        m = re.match(r"^Basic (.+)$", request.headers.get("authorization") or "")
        try:
            pw = ":".join(base64.b64decode(m[1]).decode("utf-8").split(":")[1:]) if m else ""
        except (ValueError, UnicodeDecodeError):
            pw = ""
        return len(self.plan_pw) >= 12 and hmac.compare_digest(pw.encode(), self.plan_pw.encode())

    async def _plan_guard(self, request: Request, post=False):
        if not self.monitor or len(self.plan_pw) < 12:
            return PlainTextResponse("Planlæggerens side er ikke slået til (MONITOR_URL og EOPS_PLANLAEGGER_ADGANGSKODE).", status_code=404)
        if not self._plan_ok(request):
            return PlainTextResponse("Log ind med planlæggerens adgangskode.", status_code=401, headers={"WWW-Authenticate": 'Basic realm="EOPS", charset="UTF-8"'})
        if post:
            form = await request.form()
            if form.get("t") != self.csrf:
                return PlainTextResponse("Siden er for gammel. Gå tilbage og prøv igen.", status_code=403)
        return None

    async def planlaegger(self, request: Request):
        g = await self._plan_guard(request)
        if g:
            return g
        mf = self.mon_forslag or {}
        r = mf.get("svar") or {}
        valuta, behandlet = r.get("valuta") or "DKK", mf.get("behandlet") or {}
        tz = _zone(omraade_tz(r.get("område") or "DK1"))

        def tid(s):
            if not s:
                return ""
            from .tid import parse_iso
            d = datetime.fromtimestamp(parse_iso(s) / 1000, tz)
            return f"{['man', 'tir', 'ons', 'tor', 'fre', 'lør', 'søn'][d.weekday()]}. {d.day:02d}.{d.month:02d} {d.hour:02d}.{d.minute:02d}"

        def form(action, label, cls=""):
            return f'<form method="post" action="{action}"><input type="hidden" name="t" value="{self.csrf}"><button class="{cls}">{label}</button></form>'

        rows = []
        aabne = [f for f in r.get("forslag") or [] if str(f["nr"]) not in behandlet]
        for f in r.get("forslag") or []:
            st = behandlet.get(str(f["nr"]))
            ordrer = "".join(f"<div><b>{_esc(c.get('produktionsordre'))}</b> {_esc(c.get('varenavn'))} på {_esc(c.get('linje'))}: {_esc(tid(c.get('oprindelig_start')))} → "
                             f"<b>{_esc(tid(c.get('ny_start')))}</b></div>" for c in f.get("ændringer") or [])
            if st:
                txt = "Accepteret, flyttet i Monitor" if st["status"] == "accepteret" else "Afvist" if st["status"] == "afvist" else f"Fejl: {st.get('besked')}"
                knapper = f'<span class="st {st["status"]}">{_esc(txt)}</span>'
            else:
                knapper = form(f"/planlaegger/forslag/{f['nr']}/accepter", "Accepter", "pri") + form(f"/planlaegger/forslag/{f['nr']}/afvis", "Afvis")
            rows.append(f"<tr><td>{f['nr']}</td><td>{_esc(f['type'])}</td><td>{ordrer}<div class=\"why\">{_esc(f.get('begrundelse'))}</div></td>"
                        f"<td class=\"n\">{_tal(f.get('sparer_kr'))}</td><td class=\"n\">{_tal(f.get('sparer_co2_kg'))}</td>"
                        f"<td>{'ja' if f.get('gyldig_alene') else 'kun med de forrige'}</td><td class=\"act\">{knapper}</td></tr>")
        mangler = "".join(f"<li>{_esc(x)}</li>" for x in (r.get("mangler") or []) + (r.get("noter") or [])[:5])
        besked, self.besked = self.besked, ""
        hentet_txt = f" · hentet {_esc(tid(mf.get('hentet')))}" if mf else ""
        fejl_txt = r.get("besked") or r.get("status")
        status_txt = f"<div class=msg>{_esc(fejl_txt)}</div>" if r.get("status") and r.get("status") != "ok" else ""
        page = (
            '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>EOPS – flytteforslag</title>'
            "<style>body{font:14px/1.5 system-ui,sans-serif;max-width:1100px;margin:4vh auto;padding:0 16px;color:#14201d;background:#f3f5f4}h1{font-size:24px;margin:0 0 4px}"
            ".sub{color:#5a6763;margin:0 0 16px}.cards{display:flex;gap:12px;margin:12px 0}.card{background:#fff;border:1px solid #d9e0dd;border-radius:8px;padding:10px 14px;"
            "min-width:150px}.card b{display:block;font-size:22px;font-weight:500}table{border-collapse:collapse;width:100%;background:#fff;border:1px solid #d9e0dd}"
            "th,td{text-align:left;padding:8px 10px;border-bottom:1px solid #d9e0dd;vertical-align:top}th{color:#5a6763;font-weight:500}.n{text-align:right;white-space:nowrap}"
            ".why{color:#5a6763;font-size:12px;margin-top:4px}form{display:inline}button{font:inherit;padding:4px 12px;border:1px solid #9aa8a3;border-radius:6px;"
            "background:#fff;cursor:pointer;margin:0 4px 4px 0}button.pri{background:#14532d;color:#fff;border-color:#14532d}.st.accepteret{color:#14532d}.st.fejl{color:#b5650f}"
            ".st.afvist{color:#5a6763}.msg{background:#fff7e6;border:1px solid #f0c36d;border-radius:6px;padding:8px 12px;margin:8px 0}.act{white-space:nowrap}</style>"
            f"<h1>Flytteforslag</h1><p class=\"sub\">Monitor ERP{hentet_txt}</p>"
            f"{f'<div class=msg>{_esc(besked)}</div>' if besked else ''}"
            f"<div class=\"cards\"><div class=\"card\">Åbne forslag<b>{len(aabne)}</b></div><div class=\"card\">Kan spare ({_esc(valuta)})<b>{_tal(sum(f.get('sparer_kr') or 0 for f in aabne))}</b></div>"
            f"<div class=\"card\">Kan spare CO₂ (kg)<b>{_tal(sum(f.get('sparer_co2_kg') or 0 for f in aabne))}</b></div></div>"
            f"<p>{form('/planlaegger/hent', 'Hent forslag', 'pri')} {'Beregner …' if self.busy.locked() else ''}</p>"
            f"{status_txt}"
            + (f"<table><tr><th>Nr.</th><th>Slags</th><th>Ordrer: nu → foreslået</th><th class=\"n\">{_esc(valuta)}</th><th class=\"n\">kg CO₂</th><th>Gyldig alene</th><th></th></tr>{''.join(rows)}</table>"
               if rows else f"<p>{'Ingen forslag lige nu.' if mf else 'Ingen forslag endnu. Tryk på Hent forslag.'}</p>")
            + (f"<h3>Det, EOPS mangler eller har bemærket</h3><ul>{mangler}</ul>" if mangler else "")
            + "<p class=\"sub\">Forslag nr. 2 er regnet med nr. 1 taget. Accepter flytter ordren i Monitor fra den nye start, og Monitor regner sluttiden. Startede ordrer flyttes ikke.</p>")
        return HTMLResponse(page)

    async def planlaegger_hent(self, request: Request):
        g = await self._plan_guard(request, post=True)
        if g:
            return g
        try:
            r = await anyio.to_thread.run_sync(self.hent_monitor_forslag)
            self.besked = f"{len(r.get('forslag') or [])} forslag hentet." if r.get("status") == "ok" else (r.get("besked") or r.get("status"))
        except Exception as err:  # noqa: BLE001
            self.besked = f"Forslagene kunne ikke hentes: {err}"
        return RedirectResponse("/planlaegger", status_code=303)

    async def planlaegger_handling(self, request: Request):
        g = await self._plan_guard(request, post=True)
        if g:
            return g
        handling, nr = request.path_params["handling"], request.path_params["nr"]
        if handling not in ("accepter", "afvis"):
            return Response(status_code=404)
        mf = self.mon_forslag or {}
        f = next((x for x in (mf.get("svar") or {}).get("forslag") or [] if str(x["nr"]) == str(nr)), None)
        if not f or str(nr) in (mf.get("behandlet") or {}):
            self.besked = "Forslaget findes ikke eller er allerede behandlet."
            return RedirectResponse("/planlaegger", status_code=303)
        if handling == "afvis":
            mf["behandlet"][str(nr)] = {"status": "afvist", "tid": iso(now_ms())}
        else:
            try:
                w = await anyio.to_thread.run_sync(lambda: skriv_forslag(self.monitor, f, mf["kort"]))
                mf["behandlet"][str(nr)] = ({"status": "accepteret", "tid": iso(now_ms()), "ordrer": w["ordrer"]} if w["ok"]
                                            else {"status": "fejl", "besked": w["besked"], "tid": iso(now_ms())})
                self.besked = f"Forslag {nr} er flyttet i Monitor." if w["ok"] else w["besked"]
            except Exception as err:  # noqa: BLE001
                mf["behandlet"][str(nr)] = {"status": "fejl", "besked": str(err), "tid": iso(now_ms())}
                self.besked = f"Monitor afviste flytningen: {err}"
        self._write(self.mon_forslag_fil, mf)
        print(f"planlægger: forslag {nr} {mf['behandlet'][str(nr)]['status']}", flush=True)
        return RedirectResponse("/planlaegger", status_code=303)

    def start_monitor_planlaegning(self):
        """Every weekday at EOPS_MONITOR_HENT_KL (the factory's local time), so the suggestions are ready when the planner looks."""
        if not (self.monitor and self.hent_kl):
            return
        target = f"{int(self.hent_kl[1]):02d}:{self.hent_kl[2]}"

        def loop():
            sidst = ""
            while True:
                time.sleep(30)
                tz = _zone(omraade_tz(self.monitor_indstillinger().get("omraade") or "DK1"))
                nu = datetime.now(tz)
                if nu.weekday() >= 5 or nu.strftime("%H:%M") != target or sidst == nu.strftime("%Y-%m-%d"):
                    continue
                sidst = nu.strftime("%Y-%m-%d")
                try:
                    self.hent_monitor_forslag()
                except Exception as err:  # noqa: BLE001
                    print(f"Daglig hentning fra Monitor fejlede: {err}", flush=True)
        threading.Thread(target=loop, daemon=True).start()

    # --- the app -------------------------------------------------------------
    def routes(self) -> list:
        return [
            Route("/healthz", self.healthz, methods=["GET"]),
            Route("/", self.forside, methods=["GET"]),
            Route("/api/bc/flytteforslag", self.bc_flytteforslag, methods=["POST"]),
            Route("/api/monitor/flytteforslag", self.monitor_api, methods=["POST"]),
            Route("/planlaegger", self.planlaegger, methods=["GET"]),
            Route("/planlaegger/hent", self.planlaegger_hent, methods=["POST"]),
            Route("/planlaegger/forslag/{nr}/{handling}", self.planlaegger_handling, methods=["POST"]),
        ]

    def app(self):
        if not self.claude_on:
            return Starlette(routes=self.routes())
        from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
        from mcp.server.mcpserver import MCPServer
        from mcp.server.transport_security import TransportSecuritySettings

        from .login import EnkeltLogin
        from .mcp_tools import INSTRUCTIONS, register_tools

        login = EnkeltLogin(os.path.join(self.data, "claude-login.json"), self.claude_pw)
        mcp = MCPServer(name="eops", title="EOPS", instructions=INSTRUCTIONS, version=__version__, auth_server_provider=login,
                        auth=AuthSettings(issuer_url=self.public_url, resource_server_url=f"{self.public_url}/mcp",
                                          client_registration_options=ClientRegistrationOptions(enabled=True, valid_scopes=["eops"], default_scopes=["eops"]),
                                          revocation_options=RevocationOptions(enabled=True)))
        register_tools(mcp, hent_seneste=lambda: self.seneste, hent_kalibrering=lambda: self._read(self.kal_fil),
                       status=lambda: {"version": __version__, "elmåler": "forbundet" if os.environ.get("ELOVERBLIK_TOKEN") else "ikke forbundet",
                                       "kald_fra_erp": self.status["kald"], "sidste_kald": self.status["sidste_kald"]})
        for r in self.routes():
            mcp.custom_route(r.path, list(r.methods - {"HEAD"}) or ["GET"])(r.endpoint)
        mcp.custom_route("/login", ["GET"])(login.login_get)
        mcp.custom_route("/login", ["POST"])(login.login_post)
        host = re.sub(r"^https?://", "", self.public_url).split("/")[0]
        return mcp.streamable_http_app(stateless_http=True, json_response=True,
                                       transport_security=TransportSecuritySettings(allowed_hosts=[host, "localhost", "127.0.0.1", f"localhost:{self.env.get('PORT') or 8080}"],
                                                                                    allowed_origins=[self.public_url, "https://claude.ai"]))


def main(argv=None):
    p = argparse.ArgumentParser(prog="eops-server", description="EOPS: moves production orders to the cheapest and greenest hours.")
    p.add_argument("--ny-noegle", action="store_true", help="make a new API key for EOPS_API_NOEGLE and exit")
    p.add_argument("--port", type=int, default=None)
    a = p.parse_args(argv)
    if a.ny_noegle:
        print(secrets.token_urlsafe(36))
        return
    import logging

    import uvicorn
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per outside call is noise in the server's log
    s = EopsServer()
    port = a.port or int(os.environ.get("PORT") or 8080)
    print(f"EOPS-server {__version__} på port {port}. Data i {s.data}.", flush=True)
    for x in s.problems:
        print(f"OBS: {x}", flush=True)
    print(f"Claude-connector: {s.public_url}/mcp" if s.claude_on else "Claude-connector: slået fra (sæt EOPS_PUBLIC_URL og EOPS_CLAUDE_ADGANGSKODE).", flush=True)
    s.opvarm()
    s.start_monitor_planlaegning()
    uvicorn.run(s.app(), host=os.environ.get("HOST") or "0.0.0.0", port=port, proxy_headers=True, forwarded_allow_ips="*", log_level="warning")


if __name__ == "__main__":
    main()
