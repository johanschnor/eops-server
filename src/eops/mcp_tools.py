"""EOPS's tools for Claude and other MCP clients, shared by the server's own connector (/mcp, behind the company's
login) and the local stdio server (eops-mcp).

Energy tools, for every price area, need no ERP and no key (except Ireland, from ENTSO-E):
  omraader             the price areas EOPS knows, with country, source and whether a key is needed
  energi_naeste_dogn   hourly day-ahead price and CO₂ as far as published, with the cheapest and greenest hours
  bedste_tidsrum       the cheapest or greenest block of N hours in the published hours
Planning tools, from the latest data the company's ERP sent the EOPS server (kept in its data folder):
  eops_status, flytteforslag, procesprofil
All read only: suggestions are accepted by the planner in the ERP.
"""
from __future__ import annotations

import json
from typing import Annotated, Literal

from pydantic import Field

from ._js import jsround, roundn
from .bcforslag import fabrik_fra_bc, forslag_fra_bc
from .energi import AREAS, DK_AREAS, energy_per_hour
from .europa import OMRAADER, omraade_tz
from .procesprofil import procesprofil
from .tid import _zone, iso, now_ms, parse_iso

HOUR = 3600 * 1000
INGEN_DATA = {"status": "ingen_data", "besked": "EOPS-serveren har endnu ingen data fra ERP-systemet. Vælg Hent forslag i Business Central, Odoo eller "
              "Monitor (eller vent på den daglige hentning), så svarer EOPS ud fra jeres egne produktionsordrer."}
DAGE = ["man", "tir", "ons", "tor", "fre", "lør", "søn"]

AreaCode = Literal[tuple(AREAS)]  # type: ignore[valid-type]


def _json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2)


def omraade_liste() -> list:
    out = [{"område": a, "land": "DK", "navn": "Danmark vest for Storebælt" if a == "DK1" else "Danmark øst for Storebælt",
            "kilde": "Energinet", "nøgle": None, "valuta": "DKK", "tidszone": "Europe/Copenhagen"} for a in DK_AREAS]
    for a, o in OMRAADER.items():
        out.append({"område": a, "land": o["land"], "navn": o["navn"], "kilde": "Energy-Charts" if o["kilde"] == "energy-charts" else "ENTSO-E",
                    "nøgle": "ENTSOE_API_TOKEN" if o["kilde"] == "entsoe" else None, "valuta": "EUR", "tidszone": o["tz"]})
    return out


def _hours(area, fetch, timer=36):
    """Every published hour from now with its price; CO₂ where measured or forecast by the source (else None)."""
    from datetime import datetime
    now = now_ms()
    frm = now - (now % HOUR)
    e = energy_per_hour(area, frm, frm + timer * HOUR, fetch)
    tz = _zone(omraade_tz(area))
    rows = []
    for t in sorted(k for k in e["spot"] if frm <= k < frm + timer * HOUR):
        d = datetime.fromtimestamp(t / 1000, tz)
        c = e["co2"].get(t)
        rows.append({"time": f"{DAGE[d.weekday()]} {d.day:02d}.{d.month:02d} kl. {d.hour:02d}", "start_utc": iso(t),
                     "pris_pr_kwh": roundn(e["spot"][t], 3), "co2_g_pr_kwh": jsround(c["co2"]) if c else None, "co2_kilde": c["source"] if c else None})
    return e, rows


def _co2_raekke(rows):
    """The first unbroken run of hours that all have CO₂ (a block must not jump over a missing hour)."""
    out = []
    for r in rows:
        if r["co2_g_pr_kwh"] is None:
            if out:
                break
            continue
        out.append(r)
    return out


def register_tools(server, hent_seneste=lambda: None, hent_kalibrering=lambda: None, status=lambda: {}, fetch=None, planlaegning=True):
    """Adds EOPS's tools to an MCPServer. hent_seneste() → { body, modtaget } or None: the latest ERP request."""
    from mcp.types import ToolAnnotations

    ro = ToolAnnotations(readOnlyHint=True, openWorldHint=True)

    @server.tool(name="omraader", title="Price areas", annotations=ro, structured_output=False,
                 description="Every electricity price area EOPS covers: Denmark (DK1, DK2), every EU day-ahead price zone, Norway (NO1–NO5) and Switzerland. "
                             "Gives the country, the data source (Energinet, Energy-Charts or ENTSO-E), whether a free ENTSO-E key is needed, the currency and the time zone.")
    def omraader() -> str:
        return _json({"områder": omraade_liste(), "antal": len(AREAS),
                      "note": "Kun Irland (IE) kræver en gratis ENTSO-E-nøgle (ENTSOE_API_TOKEN, transparency.entsoe.eu). Alle andre virker uden nøgle."})

    @server.tool(name="energi_naeste_dogn", title="Electricity in the next day", annotations=ro, structured_output=False,
                 description="Hourly day-ahead spot price and CO₂ intensity (g/kWh) for a price area, from now as far as published (usually to midnight "
                             "tomorrow), with the cheapest and greenest hours. Any EU price zone, Norway, Switzerland or Denmark. Spot price without grid "
                             "tariff, taxes and VAT, in the area's currency (DKK in Denmark, else EUR). Times in the area's local time.")
    def energi_naeste_dogn(omraade: Annotated[AreaCode | None, Field(description="Price area, e.g. DK1, DE, FR, SE3, IT-SUD (see omraader). Default: the company's area, else DK1.")] = None) -> str:
        try:
            s = hent_seneste()
            area = omraade or str(((s or {}).get("body") or {}).get("indstillinger", {}).get("omraade") or "DK1").upper().replace("_", "-")
            e, rows = _hours(area, fetch)
            def top(k, n=5):
                return sorted((r for r in rows if r[k] is not None), key=lambda r: r[k])[:n]
            uden_co2 = sum(1 for r in rows if r["co2_g_pr_kwh"] is None)
            return _json({"område": area, "valuta": e["valuta"], "timer": len(rows), "billigste": top("pris_pr_kwh"), "grønneste": top("co2_g_pr_kwh"),
                          "alle": rows, "kilde": e["source"], "timer_uden_co2": uden_co2,
                          "note": f"Spotpris i {e['valuta']} pr. kWh uden nettarif, afgifter og moms. CO₂ for timer, der ikke er målt endnu, er kildens prognose, "
                                  "hvor den findes og ser rimelig ud (ikke fra ENTSO-E); ellers er den null. Tider i områdets lokale tid."})
        except Exception as e:  # noqa: BLE001
            return _json({"fejl": str(e)})

    @server.tool(name="bedste_tidsrum", title="Best block of hours", annotations=ro, structured_output=False,
                 description="The cheapest or greenest block of consecutive hours in the published hours of a price area, e.g. when to run a 4-hour batch. "
                             "Compares it with the average of the published hours.")
    def bedste_tidsrum(omraade: Annotated[AreaCode, Field(description="Price area, e.g. DK1, DE, NL, PL, ES (see omraader).")],
                       timer: Annotated[int, Field(ge=1, le=24, description="Length of the block in hours.")] = 4,
                       efter: Annotated[Literal["pris", "co2"], Field(description="pris: cheapest; co2: greenest.")] = "pris") -> str:
        try:
            e, rows = _hours(omraade, fetch)
            if len(rows) < timer:
                return _json({"fejl": f"Kun {len(rows)} offentliggjorte timer for {omraade}."})
            k = "pris_pr_kwh" if efter == "pris" else "co2_g_pr_kwh"
            rows = [r for r in rows if r[k] is not None] if efter == "pris" else _co2_raekke(rows)
            if len(rows) < timer:
                return _json({"fejl": f"Kun {len(rows)} timer med {'pris' if efter == 'pris' else 'CO₂'} for {omraade} lige nu."})
            best = min(range(len(rows) - timer + 1), key=lambda i: sum(r[k] for r in rows[i:i + timer]))
            blok = rows[best:best + timer]
            snit = sum(r[k] for r in blok) / timer
            alle = sum(r[k] for r in rows) / len(rows)
            return _json({"område": omraade, "fra": blok[0]["time"], "til_og_med": blok[-1]["time"], "timer": blok,
                          "gennemsnit_i_blokken": roundn(snit, 3), "gennemsnit_alle_timer": roundn(alle, 3),
                          "enhed": f"{e['valuta']}/kWh" if efter == "pris" else "g CO₂/kWh", "kilde": e["source"]})
        except Exception as ex:  # noqa: BLE001
            return _json({"fejl": str(ex)})

    if not planlaegning:
        return server

    @server.tool(name="eops_status", title="EOPS status", annotations=ro, structured_output=False,
                 description="The EOPS server's version, when the ERP last sent data (and how many production orders), and the line factors the server has learned from the electricity meter.")
    def eops_status() -> str:
        try:
            s = hent_seneste()
            return _json({**status(), "seneste_data_fra_erp": {"modtaget": s["modtaget"], "kilde": s.get("kilde"), "firma": s["body"].get("firma"),
                                                              "produktionsordrer": len(s["body"].get("productionOrders") or []),
                                                              "salgslinjer": len(s["body"].get("salesLines") or [])} if s else None,
                          "lærte_linjefaktorer": (hent_kalibrering() or {}).get("linjer")})
        except Exception as e:  # noqa: BLE001
            return _json({"fejl": str(e)})

    @server.tool(name="flytteforslag", title="Move suggestions", annotations=ro, structured_output=False,
                 description="Concrete changes of the company's own production orders: flyt (one order to another start), byt (two orders on the same work "
                             "center swap places) and del (a long order is split). Each saves money or CO₂ without costing on the other side, without new "
                             "overtime, and every delivery still holds. From the latest data the ERP sent. The planner accepts them in the ERP.")
    def flytteforslag_tool(prioritet: Annotated[Literal["co2", "pris"] | None, Field(description="co2: each saves CO₂ without costing more. pris: money without more CO₂. Default: the ERP settings.")] = None,
                           maks: Annotated[int | None, Field(ge=1, le=20, description="At most this many suggestions.")] = None,
                           typer: Annotated[list[Literal["flyt", "byt", "del"]] | None, Field(description="Which kinds (default all three).")] = None,
                           vindue_timer: Annotated[int | None, Field(ge=1, le=168, description="How far an order may move, in hours.")] = None) -> str:
        try:
            s = hent_seneste()
            if not s:
                return _json(INGEN_DATA)
            ind = {**(s["body"].get("indstillinger") or {}), **({"prioritet": prioritet} if prioritet else {}), **({"maks": maks} if maks else {}),
                   **({"vindue_timer": vindue_timer} if vindue_timer else {})}
            r = forslag_fra_bc({**s["body"], "indstillinger": ind}, typer=typer or None, fetch=fetch, kalibrering=hent_kalibrering(), laer=False)
            out = {"data_fra_erp": s["modtaget"], **r}
            if (r.get("kalibrering") or {}).get("anvendt"):
                out["kalibrering"] = {"anvendt": r["kalibrering"]["anvendt"]}
            else:
                out.pop("kalibrering", None)
            out["næste_skridt"] = "Planlæggeren accepterer eller afviser forslagene i ERP-systemet (siden Flytteforslag i Business Central, EOPS-forslag i Odoo, /planlaegger for Monitor)."
            return _json(out)
        except Exception as e:  # noqa: BLE001
            return _json({"fejl": str(e)})

    @server.tool(name="procesprofil", title="Heavy and mild processes", annotations=ro, structured_output=False,
                 description="Which of the company's processes are heavy and mild in energy: running kW, what one running hour is worth moving from dear to cheap "
                             "hours (money and kg CO₂), and each one's share of the plan's electricity. From the latest data the ERP sent.")
    def procesprofil_tool() -> str:
        try:
            s = hent_seneste()
            if not s:
                return _json(INGEN_DATA)
            f = fabrik_fra_bc(s["body"], fetch=fetch, kalibrering=hent_kalibrering(), laer=False)
            if "fejl" in f:
                return _json(f["fejl"])
            return _json({"data_fra_erp": s["modtaget"], **procesprofil(f["real"], f["bp"]["plan"])})
        except Exception as e:  # noqa: BLE001
            return _json({"fejl": str(e)})

    return server


INSTRUCTIONS = (
    "EOPS (Energy-Optimized Production Scheduling) moves production orders to the cheapest and greenest hours without a single delivery slipping. "
    "It knows hourly day-ahead prices and CO₂ for Denmark, every EU price zone, Norway and Switzerland (omraader lists them). "
    "\"When is power cheap or green?\" is answered with energi_naeste_dogn or bedste_tidsrum; \"What should we move?\" with flytteforslag; "
    "which processes are heavy with procesprofil; whether the server and data are fresh with eops_status. "
    "Suggestions are accepted by the planner in the ERP, not here. Savings are estimates; prices after tomorrow are a forecast. "
    "Answer in the user's language with order numbers, times, money and kg CO₂."
)
