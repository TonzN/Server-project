# Server 4 på one.com

## Sosiale funksjoner 29. desember 2026

Etter isolerte tester tok vi en privat PostgreSQL-kopi i
`~/.local/state/server4/backups/` med `pg_dump -Fc`. Vi kontrollerte
innholdslisten og leste arkivet med `pg_restore -f /dev/null`.
Full tilbakelegging i en separat database gjenstår.

Skjemaeieren kjørte [001](../migrations/001_social.sql) og
[tilgangene](../../tools/social_grants.sql) i samme transaksjon på
`server4_dev`. Tabellen `server4_migrations` har versjon 1. Ikke kjør
001 på nytt. For en ny, tom utviklingsdatabase opprettes først basistabellene,
deretter migreringene i stigende rekkefølge og til sist rettighetene til
applikasjonsrollen. Vanlig serverstart migrerer kun den isolerte testdatabasen.

Alle 53 tester besto på Ubuntu. To nye PyQt-klienter fra kildekoden prøvde
vennskap, meldinger, kanaltilgang, invitasjoner og fjerning av medlemmer over
ekstern WSS. De to testkontoene og tilhørende testdata ble fjernet. Ved
tilbakerulling av kode kan gammel Server 4 kjøre med de nye tabellene urørt.

## Tidligere klienttest 29. desember 2026

Server 4 startet via `python run_server.py` etter 44 beståtte tester på Ubuntu.
Fra Windows fikk vi TLS 1.3 med gyldig Let's Encrypt-sertifikat og HTTP 101
ved oppgradering til WebSocket på `wss://vps-5510.onecom-cloud.one/ws`.
Nginx håndterer TLS og sender trafikken videre til `127.0.0.1:8765` på Ubuntu.
HTTP på `/` gir 301 til HTTPS. En vanlig HTTPS-forespørsel (GET) på `/` gir
426 fordi tjenesten forventer WebSocket. Nginx ble beholdt uendret.

Vi kjørte den lokale PyQt-klienten uten synlig vindu med separat konfigurasjon.
Klienten registrerte en testkonto, ble med i global chat og sendte en melding.
Etter brå avslutning logget en ny klientprosess inn med samme konto, viste den
første meldingen én gang, sendte en ny melding og koblet fra kontrollert.
Menyen bruker fortsatt `pull_all_chat_history`. Testen sendte også `get_id` og
`pull_chat_history` via klientens forespørselskø og bekreftet ID-format og
meldingsrekkefølge. Testkontoen og begge meldingene ble fjernet etterpå.

## Hva skjer ved oppstart?

`python run_server.py` tester og starter den lokale versjonen på Ubuntu.
Den nye versjonen bruker databasen `server4_dev` med rollen `server4_app`.
Databasen er opprettet tom fra [SQL-filen](../migrations/base/000_users_messages.sql).
Den inneholder ingen kopier av eksisterende kontoer eller meldinger.
Den første registrerte brukeren får rollen basic. Ingen får admin automatisk.
Kjør bare SQL-filen ved opprettelse av en tom database.

Ved bytte av JWT-nøkkel må klientene logge inn på nytt. Stopp gammel
instans med **Stop server** i [kontrollpanelet](../README.md#windows-control-panel) før oppstart. Server 3 og Server 4 deler fortsatt port 8765.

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

Kjør `python run_server.py --logs` på Windows for et separat loggvindu.
Ubuntu lagrer hendelsene i `~/Server-project-dev/.logs/server4.log` utenfor
synkroniseringsmappen. Mappen er privat (0700). Loggen roteres ved omtrent
1 MB og beholder to tidligere filer. Se [hendelsene i arbeidsflyten](../../ARBEIDSFLYT.md).

Applikasjonsloggen viser tidspunkt, nivå, modul og hendelse. Se etter
`event=server_ready`, `event=login_denied` og `event=shutdown_requested`.
Klientdata, tag, passord og rå feilmeldinger skal ikke skrives til loggen.

Fra 0.2.4 avvises `kill_server` og `change_permission_level` over WebSocket, også for admin.
Bruk SSH-panelet til å stoppe tjenesten og administrere kontoer.
Gamle `users.json` ignoreres av Server 4.

Historikken i Git og den stabile Ubuntu-kopien av Server 3 er ikke omskrevet.
Gamle nøkler og databasepassord må roteres separat før produksjon.
