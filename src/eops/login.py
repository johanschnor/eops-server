"""Login for the EOPS server's Claude connector: OAuth 2.1 (PKCE, dynamic client registration, as Claude expects) with
one password the company sets itself (EOPS_CLAUDE_ADGANGSKODE). There is one company per server, so there are no user
accounts. Clients, codes and tokens are kept in one file in the server's data folder; tokens and codes only as SHA-256
hashes. Ten wrong passwords from one address within 15 minutes lock that address out for the rest of the 15.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import os
import secrets
import threading
import time
from urllib.parse import urlencode

from mcp.server.auth.provider import AccessToken, AuthorizationCode, AuthorizationParams, RefreshToken, construct_redirect_uri
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse

ACCESS_TTL, REFRESH_TTL, CODE_TTL, WINDOW = 3600, 30 * 24 * 3600, 600, 900


def _hash(s) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(str(s).encode()).digest()).rstrip(b"=").decode()


def _new_id() -> str:
    return secrets.token_urlsafe(24)


class EnkeltLogin:
    """The OAuth provider (mcp.server.auth.provider.OAuthAuthorizationServerProvider) and the login page."""

    def __init__(self, fil: str, adgangskode: str, firma: str = "virksomheden"):
        self.fil, self._pw, self.firma = fil, adgangskode, firma
        self._lock = threading.Lock()
        self.db = {"clients": {}, "pending": {}, "codes": {}, "access": {}, "refresh": {}}
        try:
            with open(fil, encoding="utf-8") as fh:
                self.db.update(json.load(fh))
        except (OSError, ValueError):
            pass
        self.attempts: dict = {}

    def _save(self):
        now = time.time()
        for k in ("pending", "codes", "access", "refresh"):
            for i in [i for i, v in self.db[k].items() if v["expiresAt"] < now]:
                del self.db[k][i]
        os.makedirs(os.path.dirname(self.fil) or ".", exist_ok=True)
        with open(self.fil + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(self.db, fh)
        os.replace(self.fil + ".tmp", self.fil)

    # --- The provider ------------------------------------------------------
    async def get_client(self, client_id: str):
        c = self.db["clients"].get(client_id)
        return OAuthClientInformationFull.model_validate(c) if c else None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        with self._lock:
            self.db["clients"][client_info.client_id] = client_info.model_dump(mode="json", exclude_none=True)
            self._save()

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        i = _new_id()
        with self._lock:
            self.db["pending"][_hash(i)] = {"clientId": client.client_id, "params": params.model_dump(mode="json"), "expiresAt": time.time() + CODE_TTL}
            self._save()
        return f"/login?{urlencode({'r': i})}"

    async def load_authorization_code(self, client, authorization_code: str):
        c = self.db["codes"].get(_hash(authorization_code))
        if not c or c["clientId"] != client.client_id or c["expiresAt"] < time.time():
            return None
        p = c["params"]
        return AuthorizationCode(code=authorization_code, scopes=p.get("scopes") or [], expires_at=c["expiresAt"], client_id=c["clientId"],
                                 code_challenge=p["code_challenge"], redirect_uri=p["redirect_uri"],
                                 redirect_uri_provided_explicitly=p["redirect_uri_provided_explicitly"], resource=p.get("resource"))

    def _issue(self, client_id, scopes, resource) -> OAuthToken:
        access, refresh, now = _new_id(), _new_id(), time.time()
        self.db["access"][_hash(access)] = {"clientId": client_id, "scopes": scopes, "resource": resource, "expiresAt": now + ACCESS_TTL}
        self.db["refresh"][_hash(refresh)] = {"clientId": client_id, "scopes": scopes, "resource": resource, "expiresAt": now + REFRESH_TTL}
        self._save()
        return OAuthToken(access_token=access, token_type="Bearer", expires_in=ACCESS_TTL, refresh_token=refresh, scope=" ".join(scopes) or None)

    async def exchange_authorization_code(self, client, authorization_code: AuthorizationCode) -> OAuthToken:
        with self._lock:
            self.db["codes"].pop(_hash(authorization_code.code), None)
            return self._issue(client.client_id, authorization_code.scopes, authorization_code.resource)

    async def load_refresh_token(self, client, refresh_token: str):
        r = self.db["refresh"].get(_hash(refresh_token))
        if not r or r["clientId"] != client.client_id or r["expiresAt"] < time.time():
            return None
        return RefreshToken(token=refresh_token, client_id=r["clientId"], scopes=r["scopes"], expires_at=int(r["expiresAt"]), resource=r.get("resource"))

    async def exchange_refresh_token(self, client, refresh_token: RefreshToken, scopes: list[str]) -> OAuthToken:
        with self._lock:
            self.db["refresh"].pop(_hash(refresh_token.token), None)  # a refresh token works once
            return self._issue(client.client_id, scopes or refresh_token.scopes, refresh_token.resource)

    async def load_access_token(self, token: str):
        t = self.db["access"].get(_hash(token))
        if not t or t["expiresAt"] < time.time():
            return None
        return AccessToken(token=token, client_id=t["clientId"], scopes=t["scopes"], expires_at=int(t["expiresAt"]), resource=t.get("resource"))

    async def revoke_token(self, token) -> None:
        with self._lock:
            self.db["access"].pop(_hash(token.token), None)
            self.db["refresh"].pop(_hash(token.token), None)
            self._save()

    # --- The login page ----------------------------------------------------
    def _page(self, status: int, body: str) -> HTMLResponse:
        return HTMLResponse(
            '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>EOPS · log ind</title>'
            "<style>body{font:16px/1.5 system-ui,sans-serif;max-width:420px;margin:12vh auto;padding:0 16px;color:#14201d;background:#f3f5f4}"
            "h1{font-size:26px;margin:0 0 6px}p{color:#5a6763}form{display:grid;gap:10px;margin-top:18px}input{font:inherit;padding:10px 12px;"
            "border:1px solid #d9e0dd;border-radius:10px}button{font:inherit;padding:10px 12px;border:0;border-radius:10px;background:#0e7a63;"
            "color:#fff;cursor:pointer}.err{color:#b5650f}</style>" f"<h1>EOPS</h1>{body}", status_code=status)

    def _form(self, r: str) -> str:
        return (f'<form method="post" action="/login"><input type="hidden" name="r" value="{html.escape(r)}"><label for="pw">Adgangskode</label>'
                '<input id="pw" name="adgangskode" type="password" autocomplete="current-password" required autofocus><button>Log ind</button></form>')

    async def login_get(self, request: Request):
        r = request.query_params.get("r", "")
        if _hash(r) not in self.db["pending"]:
            return self._page(400, "<p>Login-forsøget er for gammelt. Gå tilbage til Claude, og forbind igen.</p>")
        return self._page(200, f"<p>Giv Claude adgang til {html.escape(self.firma)}s EOPS-server.</p>{self._form(r)}")

    async def login_post(self, request: Request):
        form = await request.form()
        r = str(form.get("r") or "")
        p = self.db["pending"].get(_hash(r))
        if not p or p["expiresAt"] < time.time():
            return self._page(400, "<p>Login-forsøget er for gammelt. Gå tilbage til Claude, og forbind igen.</p>")
        ip, now = (request.client.host if request.client else "?"), time.time()
        tries = [t for t in self.attempts.get(ip, []) if now - t < WINDOW]
        if len(tries) >= 10:
            return self._page(429, '<p class="err">For mange forkerte forsøg. Prøv igen om et kvarter.</p>')
        if not hmac.compare_digest(_hash(form.get("adgangskode") or ""), _hash(self._pw)):
            self.attempts[ip] = tries + [now]
            return self._page(401, f'<p class="err">Forkert adgangskode.</p>{self._form(r)}')
        with self._lock:
            self.db["pending"].pop(_hash(r), None)
            code = _new_id()
            self.db["codes"][_hash(code)] = {"clientId": p["clientId"], "params": p["params"], "expiresAt": now + CODE_TTL}
            self._save()
        return RedirectResponse(construct_redirect_uri(p["params"]["redirect_uri"], code=code, state=p["params"].get("state")), status_code=302)
