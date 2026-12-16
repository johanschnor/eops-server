# EOPS: hjælp

**Hvad er EOPS?** EOPS foreslår, hvordan jeres produktionsordrer kan flyttes, byttes eller deles, så de kører i de billigste og grønneste timer, uden at en levering glipper. Planlæggeren accepterer eller afviser hvert forslag.

**Kom i gang**
1. Få jeres EOPS-server op at køre i jeres egen Azure (vejledningen fra EOPS).
2. Søg efter **EOPS Setup** (*EOPS-opsætning*). Sæt **Service Address** til serverens adresse, og indsæt API-nøglen.
3. Skriv **Running kW** (*kW i drift*) på jeres arbejdscentre. Et skøn er nok til at starte.
4. Åbn **Move Suggestions** (*Flytteforslag*), eller brug EOPS-boksen på produktionsplanlæggerens rollecenter, og vælg **Get Suggestions** (*Hent forslag*).

**Forslagene**
- **move/flyt:** én ordre får en anden start.
- **swap/byt:** to ordrer på samme arbejdscenter bytter plads. Begge rækker accepteres samlet.
- **split/del:** ordren afkortes, og en ny ordre laver resten. Det samlede antal er det samme.

Hvert forslag er tjekket på hele fabrikken: leveringer, lager, mandskab, holdbarhed og mindste driftstid holder. Frigivne ordrer ændres aldrig automatisk.

**Når noget går galt**
- *The service did not answer*: tjek adressen på EOPS Setup og at serveren svarer på `/healthz`.
- *Wrong API key / 401*: nøglen i BC skal være den samme som EOPS_API_NOEGLE på serveren.
- *Order has changed since the suggestion was fetched*: hent nye forslag.
