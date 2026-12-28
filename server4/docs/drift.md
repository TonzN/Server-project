# Server 4 på one.com

## Hva skjer ved neste oppstart?

`python run_server.py` tester og starter den lokale versjonen på Ubuntu.
Den nye versjonen bruker databasen `server4_dev` med rollen `server4_app`.
Databasen er opprettet tom fra [SQL-filen](../../tools/server4_schema.sql).
Den inneholder ingen kopier av eksisterende kontoer eller meldinger.
Den første registrerte brukeren får rollen basic. Ingen får admin automatisk.
Kjør bare SQL-filen ved opprettelse av en tom database.

Ved bytte av JWT-nøkkel må klientene logge inn på nytt. Stopp gammel
instans med Ctrl+C før oppstart. Server 3 og Server 4 deler fortsatt port 8765.

## Status på one.com 28. desember 2026

Oppsettet er ferdig. Ved vanlig bruk holder det å kjøre `python run_server.py`.
En midlertidig kopi hentet alle seks verdiene, koblet til riktig database med
riktig rolle og validerte et nytt JWT. Overgangsfilen er fjernet. Se
[endringsloggen](2026-12-28.md) for testene og hva som gjenstår.

Importidentiteten har `No Access`. Leseidentiteten har `Viewer` i hele prosjektet.
Koden henter fra `dev` i `/`. Hold produksjonsverdier utenfor dette prosjektet.
Ved lesefeil må du kontrollere EU-tilkoblingen, leseidentiteten og rettighetene
til konfigurasjonsfilen. Unngå å skrive ut filinnhold eller verdier.

## Engangsimport på en ny maskin med overgangsfil

1. Åpne [Infisical EU](https://eu.infisical.com) og velg et eget Secret Manager-prosjekt for Server 4.
   Bruk miljøet `dev` og rotmappen `/`. Finn prosjekt-ID i prosjektinnstillingene.
2. Opprett en maskinidentitet med Universal Auth og lesetilgang til verdier i dette miljøet.
   Opprett en separat midlertidig identitet med tilgang til å opprette verdier.
   Begrens begge til Server 4-prosjektet.
3. Kjør `python run_server.py --connect-infisical` i en interaktiv PowerShell-terminal.
   Oppgi prosjekt-ID og identitetenes klient-ID og klienthemmelighet i SSH-terminalen.
   Feltene for hemmeligheter er skjult. Ikke lim dem inn i chatten eller kommandolinjen.
4. Oppsettet overfører bare de seks verdiene nedenfor fra Ubuntu. Det avbryter ved
   konflikt, leser tilbake verdiene med leseidentiteten og sammenligner dem.
   Etter bekreftelse erstattes den midlertidige filen med leseidentitetens
   tilgangsopplysninger. Fjern skrivetilgangen i Infisical og tilbakekall
   eventuelle aktive importnøkler.
5. Ved neste ordinære oppstart henter serveren innstillingene én gang fra EU.
   Endringer i Infisical krever ny oppstart. Testene bruker egne verdier.

| Innstilling | Formål |
| --- | --- |
| SERVER4_DB_HOST, SERVER4_DB_PORT | PostgreSQL på Ubuntu |
| SERVER4_DB_NAME, SERVER4_DB_USER | Separat database og rolle |
| SERVER4_DB_PASSWORD | Passord for applikasjonsrollen |
| SERVER4_JWT_SECRET | Tilfeldig JWT-nøkkel på minst 32 byte |

Før aktivering ligger de seks verdiene i `~/.config/server4/runtime.json` på
Ubuntu, med tilgang kun for eieren (0600). Etter aktivering ligger kun
leseidentitetens klient-ID, klienthemmelighet og prosjekt-ID i
`~/.config/server4/infisical.json` (0600). Denne filen må også beskyttes.
Dersom Infisical er konfigurert, stopper oppstart ved feil. Uten Infisical
kan alle seks miljøvariabler brukes samlet, ellers brukes den private
overgangsfilen. Ingen nøkler skal ligge i repoet eller i GitHub Actions.

## Drift og tilgang

Applikasjonsloggen viser tidspunkt, nivå, modul og hendelse. Se etter
`event=server_ready`, `event=login_denied` og `event=shutdown_requested`.
Klientdata, tag, passord og rå feilmeldinger skal ikke skrives til loggen.

`kill_server` krever aktiv økt på samme WebSocket og rollen admin i PostgreSQL.
Ved godkjent stopp lukkes lytteren og klientene før databasepoolen.
Gamle `users.json` ignoreres av Server 4.

Historikken i Git og den stabile Ubuntu-kopien av Server 3 er ikke omskrevet.
Gamle nøkler og databasepassord må roteres separat før produksjon.
