# EOPS (Business Central-udvidelse)

EOPS står for Energy-Optimized Production Scheduling.

**Klar til AppSource i 19 lande bortset fra ID-området, ikke installeret.** Koden er på engelsk med dansk oversættelse (`Translations/EOPS.da-DK.xlf`), består AppSourceCop bortset fra ID-området (se [azure/SAELGER.md](../azure/SAELGER.md)). Alle filer kompilerer uden fejl og advarsler mod Business Central 29's symboler med Microsofts analysatorer (CodeCop, PerTenantExtensionCop, UICop). Udvidelsen er endnu ikke installeret i et sandbox, så adfærden, især *Accepter*, er ikke afprøvet mod rigtige data.

## Flytteforslag i Business Central

Planlæggeren søger efter **Flytteforslag** og vælger **Hent forslag**. Udvidelsen kalder virksomhedens egen EOPS-server (se [azure/README.md](../azure/README.md)), hvis adresse står i *Tjenestens adresse* på opsætningssiden. Udvidelsen samler produktionsordrer, varer, ruter, styklister, arbejdscentre og åbne salgs- og indkøbslinjer og sender dem med virksomhedens nøgle til EOPS-tjenesten (`POST /api/bc/flytteforslag`). Tjenesten bygger fabrikken, sætter rigtige elpriser og CO₂ på og svarer med flytninger af de ordrer, der ligger der. Tjenesten gemmer intet af det, den får. Kunden skal ikke oprette en Entra-app.

| Objekt | Hvad det gør |
|---|---|
| `EOPS Planning Setup` (side 50110, *EOPS-opsætning*) | Tjenestens adresse, API-nøgle (gemt krypteret i isolated storage), prisområde, adresse til nettariffen, skift, løn, pallepladser, mandskab, prisaftale og prioritet. Udvidelsen sender også regnskabsvalutaen (*RV-kode* i Finansopsætning) og BC's egen EUR-kurs, så alle beløb kommer tilbage i virksomhedens valuta |
| `EOPS Meter Readings` (side 50115) og tabellen `EOPS Meter Reading` (50104) | Fabrikkens elmåler time for time eller pr. kvarter, indlæst med *Indlæs CSV* fra netselskabets eller målerens fil (tid og kWh på hver linje, `;`, `,` eller tabulator). De sidste 35 dage sendes med forslagene, så tjenesten lærer arbejdscentrenes rigtige effekt. I Danmark kan EOPS-serveren læse Eloverblik i stedet |
| `EOPS Grid Tariff Periods` (side 50114) og tabellen `EOPS Grid Tariff Period` (50103) | *Egen nettarif* på opsætningssiden: en grundpris pr. kWh og perioder med tillæg (fra kl., til kl., kun hverdage, fra og til måned). Til fabrikker uden for Danmark, hvor der ikke er et opslag ud fra adressen, eller til at overstyre det danske |
| `EOPS Work Center` og `EOPS Work Center Card` | *kW i drift*, grundlast, operatører, *mindste driftstid* og *mindste pause* pr. arbejdscenter. *kW i drift* er nok til at starte: kWh pr. stk. regnes ud fra den og rutens takt |
| `EOPS Routing Line` og `EOPS Routing Lines` | *kWh pr. stk.* og *kWh pr. opstilling* på rutelinjen, dvs. pr. vare og maskine. Udfyldt bruges det før elmålerens skøn og *kW i drift*. Tomt eller 0 betyder ukendt |
| `EOPS Move Suggestions` (side 50111, *Flytteforslag*) | Dagens forslag: ordre, vare, fra, til, sparer kr. og CO₂, gyldig alene, begrundelse. **Hent forslag**, **Accepter** og **Afvis** |
| `EOPS Daily Fetch` (codeunit 50101) | *Fetch Daily* og *Fetch At* på opsætningen lægger en opgave i BC's opgavekø, der henter forslag hver hverdag (standard kl. 13.45, når Energinet har offentliggjort næste dags priser). Tre forsøg med 10 minutter imellem, hvis serveren ikke svarer |
| `EOPS Activities` (side 50113) og `EOPS Production Planner RC` | Boksen øverst på produktionsplanlæggerens rollecenter: antal åbne forslag, hvad de kan spare i kroner og CO₂, hvad der er accepteret de sidste 30 dage, og knapperne *Hent forslag* og *Opsætning*. Tallene kommer fra tabellen `EOPS Cue` |
| `EOPS Move Suggestion History` (side 50112) | Accepterede og afviste forslag, hvem og hvornår |
| `EOPS Planning Client` (codeunit 50100) | Samler data i samme form som API-siderne plus de sidste 30 dages kapacitetsposter (hvad der faktisk blev kørt, så tjenesten kan lære af elmåleren), kalder tjenesten, gemmer forslagene og accepterer |
| `EOPS PLANNING USER` (rettighedssæt 50101) | Til planlæggeren |

**Accepter** ændrer kun planlagte og fastlagte produktionsordrer. Den tjekker, at ordren stadig starter, hvor den gjorde, da forslaget blev hentet. Så sætter den ny startdato og starttid og kører *Genberegn produktionsordre* fremad med linjer, ruter og komponenter. Frigivne ordrer ændres ikke automatisk, fordi der kan være bogført forbrug eller afgang. Dem retter planlæggeren selv. Et afvist forslag foreslås ikke igen. Et bytte (to ordrer på samme arbejdscenter bytter plads) vises som to linjer med samme nummer og slags *byt*. De accepteres eller afvises samlet, og begge ordrer tjekkes, før nogen af dem ændres. En deling (*del*) vises også som to linjer: ordren, der afkortes, og en *ny ordre* til resten, hver med sin *andel af antal*. *Accepter* afkorter den oprindelige ordre, opretter en ny produktionsordre med samme vare, status og lokation fra den foreslåede start, og genberegner begge fremad. Det samlede antal er det samme.

**Nøglen** laves i Claude: bed om *datakilder*, åbn linket, og vælg *Lav en nøgle* under Business Central. Den vises én gang. En ny nøgle stopper den gamle med det samme.

I et sandbox skal udvidelsen have lov til at kalde tjenesten: *Udvidelsesstyring* → udvidelsen → *Konfigurer* → *Tillad HttpClient-anmodninger*.

## API-sider (til den lokale motor)

Business Centrals standard-API v2.0 har varer, lager, salgs- og indkøbsordrer, men ikke de produktionsdata, planlægningsmotoren skal bruge. Udvidelsen lægger seks skrivebeskyttede API-sider på dem:

| Side | URL (efter `…/api/eops/planning/v1.0/companies(<id>)/`) | Indhold |
|---|---|---|
| `EOPS Item Planning API` | `itemPlanning` | Varens stykliste, rute, sikkerhedslager, leveringstid, mindste ordrestørrelse, leverandør |
| `EOPS Production BOM Lines API` | `productionBomLines` | Styklistelinjer: komponent og mængde pr. stk. |
| `EOPS Routing Lines API` | `routingLines` | Rutelinjer: arbejdscenter, opstillingstid og bearbejdningstid pr. stk. |
| `EOPS Work Centers API` | `workCenters` | Arbejdscentre (linjerne): kapacitet, effektivitet, kalender |
| `EOPS Production Orders API` | `productionOrders` | Planlæggerens produktionsordrer (planlagt, fastlagt, frigivet): vare, antal, start, slut, forfaldsdato |
| `EOPS Prod. Order Routing API` | `prodOrderRoutingLines` | Produktionsordrernes rutelinjer: arbejdscenter, start og slut pr. operation |

Alle sider er `Editable = false` og `DataAccessIntent = ReadOnly`. Rettighedssættet `EOPS PLANNING READ` gives til Entra ID-appen sammen med læserettigheder til standard-API'et.

`lib/bc.js` (`planningExtension`) læser siderne og svarer `null` for en side, der ikke findes, så `lib/erpdata.js` kan sige, hvad der mangler.

## Oversættelse

Koden er på engelsk. `Translations/EOPS.da-DK.xlf` er den danske oversættelse og bygges af `scripts/bc-oversaet.mjs` ud fra ordbogen `Translations/da-DK.ordbog.json` (engelsk → dansk). `scripts/bc-kompiler.sh` kører den efter hver kompilering og stopper med en liste, hvis en ny tekst mangler dansk. Så tilføjer du den i ordbogen.

## Kompilér uden VS Code

```bash
scripts/bc-kompiler.sh
```

Scriptet kræver .NET 8 i `~/.dotnet`, AL-værktøjet (`dotnet tool install --global Microsoft.Dynamics.BusinessCentral.Development.Tools --version 18.1.43.24897`) og BC's symbolpakker i `bc-extension/.alpackages`. Symbolerne hentes fra Microsofts offentlige feed `MSSymbols` (Application, Base Application, System Application, Business Foundation og Platform). Hverken symbolerne eller `.app`-filen er i git.

## Byg og installér i et sandbox

1. Sæt `BC_TENANT` og `BC_ENVIRONMENT=sandbox` i repoets `.env`, og kør `node --env-file=.env scripts/bc-forbered.mjs`. Det skriver `.vscode/launch.json`, som ikke er i git.
2. Åbn denne mappe i VS Code med udvidelsen *AL Language* (virker på Mac).
3. *AL: Download symbols*. Log ind med en Business Central-bruger i sandboxens tenant.
4. *AL: Publish* (F5). Fejler kompileringen på et feltnavn, så ret det her efter den tabel, fejlen nævner.
5. Giv Entra-appen rettighedssættet `EOPS PLANNING READ` under *Microsoft Entra-applikationer*.
6. Kør `node --env-file=.env scripts/bc-tjek.mjs` fra repoets rod. De seks udvidelsestrin skal stå som OK.

`app.json` sigter mod platform og application 24.0. Det virker også på nyere versioner af Business Central.
