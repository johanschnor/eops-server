# EOPS til Odoo

`eops_planning` er Odoo-modulet til EOPS. Det svarer til Business Central-udvidelsen. Modulet læser planlæggerens produktionsordrer, styklister, operationer og arbejdscentre i Odoo og sender dem til virksomhedens egen EOPS-server. Planlæggeren får konkrete flytteforslag tilbage under *Manufacturing → Operations → Move Suggestions (EOPS)*. *Accept* flytter produktionsordren og planlægger dens arbejdsordrer igen fra den nye start.

Modulet sender samme slags kald som BC-udvidelsen (`POST /api/bc/flytteforslag`), så serveren er den samme. Den eneste forskel er, at Odoo ikke får delinger: kaldet siger `typer: ["flyt", "byt"]`, fordi modulet ikke opretter restordren.

**Testet i et rigtigt Odoo 18 (Docker, 2. december 2026):** modulet installerer, testene består på engelsk og dansk, og en dansk demo-fabrik fik flytteforslag fra en lokal EOPS-server, som blev accepteret og afvist i brugerfladen. Feltnavnene er tjekket mod Odoo 18's kildekode. Kortlægningen ([payload.py](eops_planning/payload.py)) er testet uden Odoo i `test/odoo.test.mjs`, og den giver samme forslag og besparelse som via Business Central. Odoo-delen (læsning med ORM'en, visninger, *Accept*) har sin egen test i [tests/test_eops.py](eops_planning/tests/test_eops.py), som kun kan køre inde i Odoo:

```bash
odoo-bin -d test_eops -i eops_planning --test-enable --test-tags eops_planning --stop-after-init
```

Odoo 17 og 19 er ikke afprøvet. Visningerne bruger `<list>`, som kom med Odoo 18.

## Installation

1. Læg mappen `eops_planning` i en addons-mappe, og opdatér app-listen.
2. Installér *EOPS: Energy-Optimized Production Scheduling*. Modulet kræver kun Fremstilling (`mrp`). Har virksomheden Salg og Indkøb installeret, læses åbne salgs- og indkøbslinjer med.
3. Start EOPS-serveren. Den er gratis og kræver ingen licens: `pip install eops-server` og `eops-server`, eller `docker run -d -p 8080:8080 -v eops-data:/data -e EOPS_API_NOEGLE=<nøgle> ghcr.io/johanschnor/eops-server` (se repoets README).
4. Gå til *Manufacturing → Configuration → EOPS Setup*. Udfyld EOPS-serverens adresse og API-nøgle, prisområde, skift, løn og elaftale. Uden for Danmark kan nettariffen fra virksomhedens kontrakt skrives under *Own grid tariff*.
5. Skriv *Running kW* på hvert arbejdscenter (gruppen *Energy (EOPS)*). Er det målt, skrives *kWh per Unit* på operationen i styklisten, dvs. pr. vare og maskine.
6. Under *Manufacturing → Operations → Move Suggestions (EOPS)* henter *Get Suggestions* forslagene.

Den daglige hentning er en planlagt handling (*EOPS: get move suggestions*). Den er slået fra fra starten og slås til under *Settings → Technical → Scheduled Actions*.

## Det, modulet læser i Odoo

| EOPS | Odoo |
|---|---|
| Planlæggerens plan | `mrp.production` i kladde, bekræftet og i gang, og deres `mrp.workorder` |
| Rute | Stykliste-operationer (`mrp.routing.workcenter`). Tid pr. stk. = varighed × 100 / effektivitet / kapacitet. Opstilling = arbejdscentrets opstillings- og oprydningstid |
| Stykliste | `mrp.bom.line` omregnet til pr. stk. |
| Lager og kostpris | `qty_available` og `standard_price` |
| Sikkerhedslager | Genbestillingsreglernes min. antal |
| Det, der faktisk blev kørt | Arbejdscentrenes tidsregistreringer (`mrp.workcenter.productivity`) de seneste 30 dage |
| Efterspørgsel og indkøb | Åbne salgs- og indkøbslinjer, hvis Salg og Indkøb er installeret |
| Energi | De nye felter på arbejdscentre og operationer |
| Valuta | Firmaets valuta og Odoos EUR-kurs |

## Accept

En ordre i kladde eller bekræftet flyttes til den nye start. Odoo afplanlægger en planlagt ordre, når dens start ændres, så modulet planlægger den igen med `button_plan`. Odoo lægger så arbejdsordrerne i arbejdscentrenes kalender fra den nye start. Ordrer i gang flyttes ikke. Et byt flytter begge ordrer. *Reject* bliver husket, så samme flytning ikke foreslås igen.

## Til Odoo Apps

Modulet er gratis at bruge under PolyForm Shield 1.0.0 som resten af EOPS (se `LICENSE` i repoets rod).

## Sprog

Teksterne er skrevet på engelsk. Den danske oversættelse ligger i `i18n/da.po`, og skabelonen til andre sprog ligger i `i18n/eops_planning.pot`. Odoo indlæser oversættelsen, når dansk er aktiveret under *Indstillinger > Sprog*. Hvis dansk aktiveres efter installationen, opdateres oversættelsen fra samme sted.

Forslagenes beskrivelse, begrundelse og tidspunkter kommer fra EOPS-serveren. Modulet sender brugerens sprog med. En bruger med dansk får teksterne på dansk, og alle andre sprog får engelsk. Den daglige hentning bruger firmaets sprog. Serverens fejlbeskeder er altid på dansk.

