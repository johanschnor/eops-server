# EOPS: privatlivspolitik (udkast)

**Udkast. Skal gennemgås af en jurist, før det bruges.**

**Kort sagt:** EOPS sender ingen data til os. Alt kører hos jer.

- **Hvad udvidelsen sender, og hvorhen.** Når en bruger vælger *Hent forslag*, sender EOPS-udvidelsen produktionsordrer, varer, ruter, styklister, arbejdscentre, åbne salgs- og indkøbslinjer og de sidste 30 dages kapacitetsposter til **jeres egen EOPS-server**, på den adresse I har sat på EOPS-opsætning. Salgslinjerne indeholder kundenavne.
- **Hvad serveren gemmer.** I sin egen datamappe, på jeres egen server: den seneste hentning fra Business Central (så Claude-connectoren kan svare mellem hentningerne), prishistorik fra Energinet og de linjefaktorer, den har lært af elmåleren. Ved næste hentning overskrives den forrige.
- **Claude-connectoren (valgfri).** Slår I den til, kan jeres egne brugere logge ind med jeres adgangskode og spørge Claude. Svarene fra EOPS, fx ordrenumre, varer, tider og besparelser, sendes så til Claude (Anthropic) som en del af samtalen, efter de vilkår, I har med Anthropic. Uden connectoren sender EOPS intet til Claude.
- **Tredjeparter, serveren selv kalder.** Energinets Energi Data Service (offentlige elpriser og CO₂, uden data om jer). Energinets DataHub-prisliste (jeres adresse, for at finde netselskabets tarif). Eloverblik (jeres elmåler), kun hvis I selv har sat jeres Eloverblik-nøgle på serveren.
- **I Business Central.** Udvidelsen gemmer forslag, hvem der accepterede eller afviste dem, og opsætningen i jeres eget BC. API-nøglen gemmes krypteret i BC's isolated storage.
- **Ingen telemetri.** Hverken udvidelsen eller serveren sender brugsdata til EOPS.
