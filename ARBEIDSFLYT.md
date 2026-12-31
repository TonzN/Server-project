# Utvikling og egen testing av Server 4

## Daglig drift uten terminal

Åpne **Server 4 Control Panel** på skrivebordet. **Start server** kjører den installerte
versjonen på Ubuntu. **Stop server** ber om bekreftelse og kobler fra klientene.
Panelet åpner først når SSH har godkjent nøkkelen din.
Under **Overview** ser du hvem som er pålogget. Samme referanse i **Connections**
og **Login** lar deg følge en forbindelse. **Messages** viser meldingshendelser
uten innhold. **VPS traffic** viser trafikk for hele Ubuntu-maskinen fra andre måling.
Du kan lukke panelet uten å stoppe serveren. Ubuntu starter tjenesten ved oppstart
og forsøker å starte den på nytt ved krasj.

Sjekk **Active**, **Listening** og antall databaseforbindelser ved problemer.
**Sessions** teller alle klientforbindelser til databasen. **Server 4** teller de som
bruker rollen `server4_app`. Dette er ikke antall innloggede personer.
Panelet viser tabellnavn og filtrerte logghendelser i UTC. **Refresh** oppdaterer
med én gang. Ved SSH-feil betyr **Unknown** at statusen ikke kunne kontrolleres.

## Belastningstest og rapporter

Velg prosjektmappen i **Deployment** og åpne **Load Testing**. Testen bruker
lokal kode og en midlertidig database på samme VPS som tjenesten. Start med
lav belastning. Velg **Traffic only** for å måle chat uten Argon2, eller la
feltet stå tomt for å ta med full passordkontroll.

Velg en kjøring i **History** og trykk **Export report**. Lagre rapporter du
vil dele i [benchmarks/](benchmarks/README.md) med et nytt filnavn. Rådataene
blir liggende lokalt. Se [testoppsettet](server4/README.md#chat-load-test)
for grenser, sikkerhetsstopp og målemetode.

## Commit og push fra Git-fanen

1. Velg **Git → Choose folder** og prosjektroten. Mappen deles med Deployment og Releases.
   **Refresh files** oppdaterer listen over lokale endringer i `dev-build`.
2. Klikk en fil for å se forskjellen fra siste commit. Kryss av hele filer som skal
   med. Ved flytting velger du både gammel og ny sti. Delvis klargjorte filer,
   konflikter og enkelte sensitive filtyper er låst. Sjekk alltid diffen for hemmeligheter.
3. Skriv en commit-melding og velg **Commit selected**. Kontroller listen før du
   bekrefter. Andre filer som allerede er klargjort i Git, blir liggende urørt.
4. Velg **Push to dev-build** for å hente status fra GitHub og se alle upushede
   commits. Godkjenn listen for å sende dem til `origin/dev-build`. Hvis GitHub
   har endringer du mangler, må du integrere dem før du prøver igjen.
5. Gå til **Releases** eller **Deployment** når du vil publisere eller installere.
   Ingen av disse skjer automatisk ved push.

## Sikkerhetskopier

Åpne **Backups** og velg **Create backup**. Panelet tar en full kopi av
`server4_dev`, krypterer den og kontrollerer arkivet. **Verify selected** kontrollerer
en eksisterende fil uten å gjenopprette databasen. Eldre `.dump`-filer beholder
opprinnelig format.

Velg aldersgrense i **Backups** (standard 30 dager). **Preview cleanup**
viser hvilke krypterte kopier som kan slettes. De tre nyeste beholdes alltid,
og eldre .dump-filer er unntatt. Panelet verifiserer den nyeste kopien og
sjekker listen på nytt etter bekreftelse. Endret liste krever ny gjennomgang.
Det finnes ingen planlagt automatisk sletting.

Arkivene ligger i `~/.local/state/server4/backups` på Ubuntu. Første backup
oppretter `~/.config/server4/backup.key`. Ta også vare på `positions.key` for
leseposisjoner, sperringer og revisjonslogg. Oppbevar nøklene separat fra kopiene,
utenfor Git og VPS-en. En filsjekk erstatter ikke en gjenopprettingstest.
`tools.test_panel_database` stopper en migrering halvveis, sletter radene og
gjenoppretter arkivet i en ny database på en isolert Linux-klynge. Panelet har
ingen egen knapp for gjenoppretting av `server4_dev`.

## Databaseoppdateringer

Den enkleste veien når både server og klient er endret, er **Deployment → Run tests →
Deploy tested build** først. **Releases → Review & publish** gjør samme databasesjekk.
Du trenger ikke innom Migrations separat. Deployment bruker SQL fra den testede
pakken. Releases bruker SQL fra den pushede commiten klienten ble bygget fra.

1. Ved manglende migreringer eller rettigheter viser panelet kilden og hva som skal
   kjøres på server4_dev. Bruk **Show Details** for å lese SQL før du godkjenner.
2. **Back up and apply** tar en ny kryptert kopi og verifiserer den før noen
   databaseendringer. Panelet kjører manglende migreringer og grants i én
   transaksjon og kontrollerer resultatet. Feil stopper flyten.
3. Installasjon og publisering krever egen bekreftelse. Hvis du avbryter der,
   blir godkjente databaseendringer stående. Hvis tilkoblingen ryker, sjekk
   **Migrations → Check database** og **Backups** før du prøver igjen.

For å oppdatere databasen alene, velg **Migrations → Choose folder** og
**Check database**. **Review and apply** bruker lagrede lokale filer, også
endringer som ikke er committet. **Reapply grants** kjører rettighetsfilen
på nytt med samme backupkrav. Bruk kun prosjektkode du stoler på.

## Publiser klienten

**Filsjekken er på.** Fra 0.5.0 godtar serveren bare innlogging fra publiserte Windows-bygg.
`python -m client` kommer derfor ikke inn. Bruk et isolert testmiljø for kildekodeklienten.
Senere valgfrie oppdateringer beholder godkjente bygg fra og med minsteversjonen.
Du kan ikke senke minsteversjonen etter aktivering. Ved feil i aktiveringen må du
beholde paneløkten åpen og trykke **Retry minimum**. Kontroller ny innlogging med EXE-en.

1. Push ønsket kode til `dev-build`. Velg prosjektmappen i **Deployment**.
   Klienten bygges fra siste pushede commit. Denne må også finnes lokalt.
2. Under **Releases** velger du versjon (høyere enn `0.6.5`), valgfritt navn og notater.
   **Minimum** angir eldste klient som får fortsette. La feltet stå tomt for å beholde dagens krav, som er `0.6.0` i de publiserte versjonene. Bruk samme nummer som den nye versjonen for å kreve oppdateringen. Da stenges eldre klienter ute. Endrer du kravet, må du bygge og signere på nytt.
   **Test release** er på som standard. Testutgaver vises også i oppdateringsdialogen.
3. **Build & sign** tester og bygger i en midlertidig kopi. Versjonen endres bare i kopien.
   Windows-nøkkelen signerer oppdateringsfilen. **Open build** viser resultatet lokalt.
   Fullfør gjennomgangen i samme paneløkt.
4. **Review & publish** sammenligner registrerte migreringer i PostgreSQL og
   SQL-filer i utgivelsen, på Ubuntu og i arbeidsmappen. Ved avvik må du bekrefte
   en ekstra advarsel. Ved behov får du tilbud om databaseoppdatering først.
5. Bekreft publisering til GitHub. Panelet sjekker begge opplastede filer før utkastet
   blir offentlig. Ved feil, sjekk GitHub Releases og utkast før nytt forsøk.
   Publisering installerer ikke serverkode og endrer ikke Git-grenen.
6. Panelet kontrollerer signaturen og laster ned den offentlige klienten for å sjekke filen.
   Deretter aktiverer det minsteversjonen via SSH for nye innlogginger uten omstart.
   Ved feil kan du prøve aktiveringen på nytt i samme paneløkt.

## Oppdater serveren fra panelet

1. Åpne **Deployment → Choose folder** og velg prosjektmappen som inneholder `run_server.py`.
2. Velg **Run tests**. Koden i mappen kjøres på Ubuntu med isolerte testdata. Velg bare kode du stoler på.
3. Kontroller resultatet. **Deploy tested build** tester den samme pakken på nytt og kontrollerer migreringene før tjenesten stoppes. Endringer etter testen krever en ny test.
4. Bekreft frakobling av klientene. Ved oppstartsfeil forsøker panelet å gjenopprette forrige kode. Tilbakeføring av kode angrer ikke SQL som er godkjent og kjørt.
5. Kontroller **Listening**, databaseforbindelser og innlogging i klienten.

## Legg ut iPhone-appen

Serverinstallasjonen tar ikke med `ios/`. Appen legges ut for seg nederst i **Deployment**.

1. Velg prosjektmappen og trykk **Review & deploy app**. Panelet sammenligner de lagrede
   filene med det som ligger ute, også endringer som ikke er committet. Er Node.js
   installert, kjøres apptestene først.
2. Les listen over filer og godkjenn. Panelet tar først en kopi i
   `/root/superapp-ios-<tidspunkt>` på Ubuntu og bytter så filene.
3. Panelet henter siden fra den offentlige adressen og sjekker hver fil. Stemmer de ikke,
   legges forrige versjon tilbake. Serveren kjører hele tiden.

Lukk appen på telefonen og åpne den igjen for å få ny versjon. Adressen leses fra
`mobile_origin` i konfigurasjonen som er installert på serveren. Etter et domenebytte
advarer panelet hvis appen fortsatt kobler til en annen adresse.

## Oppdater selve panelet

Fanen **Panel** viser hvilken commit panelet er bygget fra. En prikk i fanenavnet betyr
at prosjektmappen har annen panelkode enn den som kjører.

1. Velg prosjektmappen under **Deployment** og trykk **Panel → Build newest**. Panelet
   testes, bygges og startsjekkes fra de lagrede filene, også endringer som ikke er
   committet. Ingenting hentes fra Git.
2. Godkjenn byttet, eller velg **Switch & restart** senere. Panelet starter på nytt.
   Serveren fortsetter å kjøre.

Hvis bygget feiler, beholder du panelet du har. Detaljene ligger i `build.log` under
**Open build folder**. Etter et bytte ligger forrige versjon i
`%LOCALAPPDATA%\SuperAppOperator` som `Server 4 Control Panel.previous.exe`. Start den
hvis det nye panelet ikke virker. Windows-klienten bygges fortsatt under **Releases**.

## Administrer kontoer

Velg **Users**, søk etter brukernavn eller ID og velg en konto. **Set admin** og **Set basic** endrer kontorollen. De gir ingen SSH-tilgang. **End session** avslutter bare valgt økt. **Ban** avslutter aktiv økt og blokkerer innlogging til du velger **Unban**.

Nederst åpner og stenger du mobil med **Open phone sign-in** og **Open phone registration**. Begge er av til du slår dem på. Å stenge innlogging stenger også registrering, men mobiler som allerede er logget inn, må avsluttes med **End session**. De står som **Online · Phone** i listen.

## Utvikling

Åpne PowerShell i prosjektmappen på Windows. På denne PC-en kan du bruke

```powershell
cd "$HOME\OneDrive\Dokumenter\ChatGPT\Super-server"
git status -sb
```

Sjekk at første linje viser `dev-build`. Hvis du ser en annen gren eller ukjente
endringer, sjekk `git diff` før du fortsetter.

## Hvilken kommando trenger jeg?

| Jeg vil | Kjør i PowerShell | Hva skjer på Ubuntu? |
| --- | --- | --- |
| Åpne klienten | Start den publiserte `SuperApp-0.6.5.exe` | Kobler til ved innlogging. Klienten fra kildekode avvises. Se [klientguiden](client/README.md). |
| Teste en liten endring raskt | `.\.venv\Scripts\python.exe tests/server4_report.py` | Ingenting. Testene som krever Ubuntu hoppes over. |
| Teste alt, inkludert database og innlogging | `python run_server.py --test` | Tester en midlertidig kopi. Den installerte serveren kan kjøre samtidig. |
| Sjekke SSH og installerte Python-moduler | `python run_server.py --check` | Leser installert kode. Sjekker verken nye lokale endringer, database eller om serveren kjører. |
| Prøve de siste endringene med egen klient | `python run_server.py` | Tester, installerer og starter Server 4 via systemd. Stopp forrige instans først. |
| Dele commiter på GitHub | `git push origin dev-build` | Ingenting. GitHub kjører testene på sin egen maskin. |

**Vanlig arbeidsflyt** er å lagre endringene i editoren og kjøre
`python run_server.py --test`. Hvis du vil prøve dem med egen klient,
kjør `python run_server.py` etterpå. Du kan også gå direkte til oppstart.
Den kjører hele testpakken uansett.

## 1. Endre og teste lokalt

Rediger filene i `server4\` på PC-en. Hvis du for eksempel endrer ping,
kan du kjøre bare testen for den funksjonen med

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -k test_ping_through_dispatch -v
```

Hvis Python-filen i `.venv` mangler, følg [lokalt oppsett](server4/README.md#local-setup-and-offline-tests).
Legg raske tester i `tests/test_server4.py`. Tester som trenger en ekte database
eller WebSocket hører hjemme i `tests/test_integration.py`. Bruk syntetiske data.

## 2. Teste mot en tom database

```powershell
python run_server.py --test
```

Skriptet sender de lagrede Python-filene fra `server4/` og `tests/`, samt
`server4/config.json` og oppstartshjelperne, til en midlertidig mappe over SSH.
Det inkluderer nye og endrede Python-filer selv om de ikke er med i Git.
Ulagrede endringer i editoren blir ikke med. Lokale `users.json`, `.env` og
`.venv` blir ikke overført. Nye avhengigheter installeres ikke automatisk.

Testene starter en egen PostgreSQL-instans og kobler testklienter til en
midlertidig WebSocket-server på en ledig lokal port på Ubuntu. De prøver
blant annet registrering, feil passord, innlogging, ping, direktemeldinger,
gruppechat og lagring. Testkontoene og databasen fjernes etter kjøringen.
Testene bruker tabellene i [grunnskjemaet](server4/migrations/base/000_users_messages.sql) og alle migreringene. De sjekker ikke den faktiske
databasen eller klientappen din.

### Slik leser du rapporten

Hver seksjon viser antall beståtte tester av antall kjørte, for eksempel
`Chatrom og ny tilkobling   6/6`. Tiden til høyre gjelder én test. Totalen
inkluderer også oppsett og opprydding av databasen.

- `[OK]` betyr at testen besto. På Windows oppsummeres integrasjonstestene
  under «Hoppet over». Kjør `python run_server.py --test` for å ta dem med.
- `[FEIL]` står først i sin seksjon. Finn testnavnet og feildetaljene under
  seksjonene. Rett feilen lokalt og kjør samme kommando igjen.
- «Merknader» samler advarsler. En advarsel alene stopper ikke oppstarten.

For rå testutskrift kan du fortsatt kjøre
`.\.venv\Scripts\python.exe -m unittest discover -s tests -v`.

## 3. Starte og prøve med egen klient

**Server 4 bruker den separate databasen `server4_dev`.**
Gamle testkontoer og meldinger er ikke kopiert. Registrer en ny testkonto.
Ny JWT-nøkkel betyr ny innlogging. Bruk `--test` for midlertidige data.

Infisical EU er satt opp på one.com. Hopp over `--connect-infisical` ved vanlig
utvikling. Se [driftsguiden](server4/docs/drift.md) for tilgang og feilsøking.

1. Velg **Stop server** i kontrollpanelet.
2. Kjør `python run_server.py` for å teste og installere lokale endringer.
3. Vent på **Listening** i panelet. Du kan lukke terminalen når kommandoen er ferdig.
4. Gjenta når du vil installere nye endringer. **Start server** alene synkroniserer ikke kode.

Bruk [SuperApp 0.6.0 eller nyere](client/README.md) mot
`wss://vps-5510.onecom-cloud.one/ws`. Du trenger ingen tunnel.
Eldre klienter kan koble til, men serveren avviser innlogging og registrering.

### Følg serverloggen

Kjør `python run_server.py --logs` fra prosjektmappen. På Windows åpnes
et eget terminalvindu med de 40 siste hendelsene og nye hendelser fortløpende.
Bruk `python run_server.py --follow-logs` for å bli i samme vindu.
Begge kommandoene leser loggen over SSH uten å synkronisere eller starte
serveren. Ctrl+C i loggvinduet stopper bare visningen.

| Hendelse | Hva betyr den? |
| --- | --- |
| `connection_opened` | WebSocket er tilkoblet. Brukeren er ennå ikke logget inn. |
| `registration_created` | Kontoen er opprettet. Se etter `login_accepted` etterpå. |
| `registration_duplicate` | Brukernavnet finnes allerede. Velg innlogging. |
| `registration_denied` | Tilkoblingens token ble avvist. Åpne klienten på nytt. |
| `registration_failed` | Serveren fikk ikke lagret kontoen. |
| `login_denied` | Innlogging ble avvist. Kontoer fra Server 3 finnes ikke automatisk på Server 4. |
| `login_accepted` | Serveren har godkjent økten. |
| `connection_closed` | Forbindelsen er avsluttet. |

### Valgfri SSH-tunnel for andre klienter

Adressen 127.0.0.1 i serverloggen viser til Ubuntu. For å bruke en lokal
klient som støtter en valgfri WebSocket-adresse, åpne et annet PowerShell-vindu
og opprett en SSH-tunnel mens serveren kjører.

```powershell
ssh -N -o ExitOnForwardFailure=yes -o StrictHostKeyChecking=yes -i "$HOME\.ssh\id_ed25519" -L 127.0.0.1:18765:127.0.0.1:8765 administrator@85.190.97.54
```

La tunnelen stå åpen og bruk `ws://127.0.0.1:18765` i klienten på PC-en.
Stopp tunnelen med Ctrl+C i det andre vinduet. For en egen klientimplementasjon,
se [innloggingsrekkefølge](server4/docs/data-flow.md#connectionlogin-sequence).

### Sjekke ID, historikk og ny innlogging

Etter innlogging kan en testklient sende disse handlingene. Bruk øktens token
og en egen tag per forespørsel. Eksemplene viser bare innholdet i `data`.

| Handling | Data | Forventet resultat |
| --- | --- | --- |
| `get_id` | `[]` | Din ID med # foran |
| `join_group_chat` | `["global"]` | `join_group_chat->success` |
| `social` | `{"op":"global_history"}` | `posts` i stigende rekkefølge og `more`, eventuelt en tom liste |

Lukk klienten uten å melde deg ut av gruppen. Logg inn igjen og bli med i
global på nytt. Du skal få samme suksessvar og kunne sende og motta meldinger.
For en automatisk test uten varige data, kjør `python run_server.py --test`.
Testen `test_aborted_disconnect_and_delayed_cleanup` simulerer også at den
vanlige utloggingsrutinen aldri ble kjørt.

### Hva erstattes ved oppstart?

Når testene består og porten er ledig, erstattes `~/Server-project-dev/server4`
på Ubuntu med den testede koden. Serveren beholder eventuell gammel `users.json`. Andre endringer du gjør direkte i den
mappen kan gå tapt. Forrige mappe ligger i `server4.previous` frem til neste
installasjon. Dette er ingen sikkerhetskopi av PostgreSQL.

Hvis testene feiler eller porten er opptatt, stoppes installasjonen. Sjekk om
Server 3 eller Server 4 allerede bruker porten. Hvis oppstart feiler **etter**
installasjonen, ligger den nye koden fortsatt på Ubuntu. Kjør `--check` for å
sjekke SSH og importene, og les oppstartsfeilen for detaljer om databasen.

## 4. Lagre en versjon på GitHub

Eksempel etter en endring i ping og tilhørende test. Bytt filnavn og tekst
til det du faktisk har endret.

```powershell
git status -sb
git diff
git add server4/request_manager.py tests/test_server4.py
git diff --cached
git commit -m "Oppdater ping og tilhørende test"
git push origin dev-build
```

Sjekk [GitHub Actions](https://github.com/TonzN/Server-project/actions/workflows/server4.yml).
Her blir bare filene som er pushet testet. Hvis testene består på Ubuntu og
feiler på GitHub, sjekk først om du glemte å ta med nye filer i commiten.
En push starter aldri serveren på one.com. En serverstart pusher aldri til GitHub.
