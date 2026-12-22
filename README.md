# EOPS – Energy-Optimized Production Scheduling

<!-- mcp-name: io.github.johanschnor/eops-server -->

[![EOPS MCP server](https://mcprush.com/badge/eops-mcp/card.svg)](https://mcprush.com/to/eops-mcp?ref=badge)

**EOPS moves production orders to the cheapest and greenest hours, without a single delivery slipping.** It reads the planner's own production orders from the ERP system (Business Central, Odoo or Monitor ERP), prices every hour of the next 14 days with the real day-ahead electricity price and CO₂ intensity, and suggests a few concrete changes: move this order, swap these two, split that one. The planner accepts or rejects them in the ERP.

**Hourly day-ahead price and CO₂ for every EU price zone.** EOPS fetches the day-ahead spot price and the grid's CO₂ intensity hour by hour for **40 price areas**: Denmark (DK1, DK2), every EU country with a coupled day-ahead market (every bidding zone, including Italy's seven and Sweden's four), Norway (NO1–NO5) and Switzerland. Hours that are not published yet are forecast from earlier years and recent weeks, and the forecast's own error is carried into every decision.

Free to use, also commercially in your own production. See [License](#license).

## What it does

- **Move suggestions on your own production orders.** Three kinds: *flyt* (move one order), *byt* (two orders on the same work center swap places) and *del* (split a long order). Each one saves money or CO₂ without costing on the other side, adds no overtime, and keeps every delivery, safety stock, pallet place, crew limit and shelf life the plan already kept.
- **Respects how production really works.** Released (started) orders are never moved. An order with several operations moves only between the operations before and after it in its routing, and never into hours another operation holds (finite scheduling). An optional frozen zone keeps the next hours stable.
- **Honest about uncertainty.** A move into hours that are only forecast must save at least 1.28 times its own standard deviation, from the forecast's measured error (RMSE in a rolling backtest), so about 90 % of the suggestions really save. Forecast models are chosen by backtest and checked for bias with a tracking signal.
- **Learns your lines' real power** from the electricity meter (Eloverblik in Denmark, or readings the ERP sends), each line's factor with its own confidence interval.
- **Grid tariffs:** Danish business tariffs (A and B levels) from the address or the metering point, or your own time-of-use tariff anywhere.
- **Your currency**, from the ERP's exchange rate or the ECB's.
- **Claude and other MCP clients** can ask EOPS directly: when power is cheap or green anywhere in Europe, and what to move in your own plan.

## Price areas

| Areas | Source | Key |
|---|---|---|
| DK1, DK2 (Denmark) | Energinet, Energi Data Service | none |
| DE (with LU), NL, BE, FR, AT, CH, PL, CZ, SK, HU, SI, HR, RO, BG | Energy-Charts (Fraunhofer ISE) | none |
| IT (North), IT-CNOR, IT-CSUD, IT-SUD, IT-CALA, IT-SICI, IT-SARD | Energy-Charts | none |
| SE1–SE4, NO1–NO5, FI, EE, LV, LT, ES, PT, GR | Energy-Charts | none |
| IE (Ireland and Northern Ireland, SEM) | ENTSO-E Transparency Platform | free ENTSO-E key |

Spot prices are without grid tariff, taxes and VAT, in DKK for Denmark and EUR elsewhere, and converted to the company's currency in plans. CO₂ is the measured intensity (g CO₂e/kWh) where published, the source's forecast where it is plausible, and EOPS's own forecast otherwise. The `omraader` tool and `eops.energi.AREAS` list them all. Cyprus and Malta have no coupled day-ahead market and are not included; Great Britain has no ENTSO-E data since Brexit. Only Ireland needs a key: the ENTSO-E key is free at [transparency.entsoe.eu](https://transparency.entsoe.eu) and is set as `ENTSOE_API_TOKEN`.

## Install

```bash
pip install eops-server
```

Python 3.10 or newer. Or with Docker:

```bash
docker run -d -p 8080:8080 -v eops-data:/data -e EOPS_DATA_DIR=/data -e EOPS_API_NOEGLE=<your key> ghcr.io/johanschnor/eops-server
```

### Use it from Claude (MCP)

The local MCP server needs no setup for the energy tools:

```json
{
  "mcpServers": {
    "eops": { "command": "uvx", "args": ["--from", "eops-server", "eops-mcp"] }
  }
}
```

Tools: `omraader` (the 40 areas), `energi_naeste_dogn` (hourly price and CO₂ from now as far as published, with the cheapest and greenest hours) and `bedste_tidsrum` (the cheapest or greenest block of N hours). With `EOPS_DATA_DIR` pointing at an EOPS server's data folder, it also has `flytteforslag`, `procesprofil` and `eops_status` on your own production orders. All tools are read-only.

### Run the server for your ERP

```bash
export EOPS_API_NOEGLE=$(eops-server --ny-noegle)
eops-server
```

The server listens on port 8080 and must be reachable over HTTPS from the ERP (Business Central in the cloud runs at Microsoft). Then install the ERP side:

- **Business Central:** download `EOPS_BusinessCentral_<version>.zip` from [Releases](https://github.com/johanschnor/eops-server/releases/latest), unzip it and upload the `.app` under *Extension Management* (try it in a sandbox first). The source is in [`erp/business-central`](erp/business-central). Its setup page takes the server's address and the key.
- **Odoo 18:** download `eops_planning-<version>.zip` from [Releases](https://github.com/johanschnor/eops-server/releases/latest) and unpack it into your addons path, or use [`erp/odoo`](erp/odoo).
- **Monitor ERP:** no extension. Set `MONITOR_URL`, `MONITOR_FIRMA`, `MONITOR_BRUGER`, `MONITOR_KODE` (and `MONITOR_CA_FIL` for Monitor's own certificate); the planner uses `/planlaegger` on the server.

Settings (environment variables):

| Variable | |
|---|---|
| `EOPS_API_NOEGLE` | the key the ERP sends, at least 32 characters |
| `EOPS_DATA_DIR` | where the price history and the learned line factors are kept (default `./eops-data`) |
| `EOPS_OMRAADE` | the price area, so its two-year price history is fetched at startup (a request for an area without history starts fetching it and is told to try again in 5 minutes) |
| `ENTSOE_API_TOKEN` | only for Ireland (IE) |
| `ELOVERBLIK_TOKEN` | Denmark: the company's Eloverblik key, to learn each line's real power |
| `EOPS_FRYS_TIMER` | frozen zone: the first 0–72 hours of the plan that no move may touch (default 0) |
| `EOPS_PUBLIC_URL`, `EOPS_CLAUDE_ADGANGSKODE` | turn on the Claude connector at `<url>/mcp`, behind a login with this password |
| `MONITOR_*`, `EOPS_PLANLAEGGER_ADGANGSKODE`, `EOPS_MONITOR_HENT_KL` | Monitor ERP, its planner page and a daily fetch time |

API: `POST /api/bc/flytteforslag` with `Authorization: Bearer <key>` and the ERP's data as JSON (the extensions build it). `GET /healthz` for monitoring, `GET /` for a status page.

## How the suggestions are made

The planner's own production orders are the baseline. EOPS builds a model of the factory from the ERP (routings, work centers, BOMs, stock, open sales and purchase lines), prices every hour, and evaluates the whole plan hour by hour: electricity, extra wages outside the staffed hours, holding cost, start-ups, CO₂, shortages, pallet places, crew and shelf life. It then searches for the single change that saves the most and breaks nothing the plan kept, takes it, and repeats. Each suggestion also says whether it holds on its own, so the planner can accept them one at a time.

The method follows the planning literature where it applies: finite scheduling and time fences (Vollmann et al., *Manufacturing Planning and Control Systems for Supply Chain Management*), forecast error and bias monitoring (Silver, Pyke & Thomas, *Inventory and Production Management in Supply Chains*; Stevenson, *Operations Management*), and coefficient uncertainty under multicollinearity (Render et al., *Quantitative Analysis for Management*).

## Development

```bash
python -m venv .venv && .venv/bin/pip install -e . pytest
.venv/bin/pytest
```

The tests compare the Python engine field by field with the earlier JavaScript EOPS on recorded data (`tests/fixtures`), and run the HTTP server, the OAuth login of the Claude connector and the Monitor ERP client.

## License

[PolyForm Shield License 1.0.0](LICENSE). In short: anyone may use, change and share EOPS for free, including companies in their own production. Nobody may use it to provide a product that competes with EOPS, for example by selling it or a service built on it. This summary is not the license; the license text decides.

## På dansk

EOPS flytter produktionsordrer til de billigste og grønneste timer, uden at en levering glipper. Den henter spotpris og CO₂ time for time for alle EU's prisområder samt Norge, Schweiz og Danmark (40 i alt), læser planlæggerens egne ordrer i Business Central, Odoo eller Monitor ERP og foreslår konkrete flytninger, som planlæggeren accepterer i ERP-systemet. Gratis at bruge, også i virksomhedens egen produktion. Man må ikke bruge koden til et konkurrerende produkt.
