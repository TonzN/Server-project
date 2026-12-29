# SuperApp 0.2.1 for Windows

Last ned [SuperApp 0.2.1](https://github.com/TonzN/Server-project/releases/tag/v0.2.1)
og åpne `SuperApp-0.2.1.exe`. Windows-filen er frittstående og kobler til
utviklingsserveren på one.com. Lukk gamle vinduer først. 0.2.0 og eldre
mangler oppdateringsfunksjonen og må byttes ut manuelt én gang.

## Oppdateringer

Ved start sjekker Windows-appen offentlige GitHub Releases, også testversjoner.
Bare versjonsinformasjon hentes før du har valgt **Update and restart**.
**Not now** fortsetter uten nedlasting. Ved en obligatorisk oppdatering kan
du velge **Exit** i stedet. Serveren avviser gamle versjoner selv om GitHub
er utilgjengelig. Ved nettverksfeil kan du starte appen på nytt for å sjekke igjen.

Appen kontrollerer Ed25519-signaturen på versjonsfilen, filstørrelsen og
SHA-256 før den starter et godkjent bygg. Windows Authenticode-signering er
ikke satt opp. Nye versjoner lagres i `%LOCALAPPDATA%\SuperApp\releases`.
Den opprinnelige EXE-filen fungerer som startfil og velger høyeste godkjente
versjon etter ny kontroll. Filnavnet på skrivebordet endres derfor ikke.
Den aktive versjonen står i vindustittelen.

## Første test

1. Velg **Log in** for en eksisterende konto eller **Create account** for en
   ny konto. Ved registrering må du gjenta passordet i **Confirm password**.
   Enter går til neste felt og sender skjemaet fra siste felt. **Back** tar
   deg tilbake til start. Bruk to vinduer med ulike kontoer hvis du tester alene.
2. Under **Friends** velger du **Add friend** og skriver nøyaktig brukernavn.
   Den andre brukeren velger **Requests → Accept**. Velg **Message** for å
   skrive privat. Nye vennemeldinger lagres også når mottakeren er frakoblet.
3. Velg **Group chats → New group chat** for én privat samtale, eller **+**
   i feltet helt til venstre for å opprette en server med flere kanaler.
   Åpne samtalen og velg **Members → Invite by username**.
   Mottakeren velger **Requests → Join**.
4. I en server kan eier eller administrator velge **+ Channel**. Bruk initialene
   til venstre for å bytte server. Sidefeltet viser kanalene til serveren
   eller medlemmene i gruppechatten. **S4** viser hjemmemenyen igjen.
5. **Global chat** deles med den gamle klienten. **Settings** har utlogging,
   kompakt visning og klokkeslett. Disse visningsvalgene lagres lokalt.

Du må logge inn igjen etter nettverksbrudd eller utløpt økt. Ingen automatisk
videresending av meldinger etter et brudd. En privat samtale med en venn
bruker den nye innboksen. Gamle direktemeldinger er fortsatt i det gamle
systemet. Begge må bruke den nye klienten for å se de nye samtalene.

## Utvikling fra prosjektroten

```powershell
.\.venv\Scripts\python.exe -m pip install -r client/requirements.txt
.\.venv\Scripts\python.exe -m unittest client.test_auth client.test_updates -v
.\.venv\Scripts\python.exe -m client
```

For å bygge en ny Windows-fil, sett versjonen i `client/__init__.py`.
Lukk eventuelle kjørende kopier av filen du skal erstatte.

```powershell
.\.venv\Scripts\python.exe -m pip install "pyinstaller>=6.11,<7" "pywin32>=308"
.\.venv\Scripts\python.exe -m tools.build_client
.\.venv\Scripts\python.exe -m tools.sign_client
```

Byggeskriptet legger `SuperApp-<versjon>.exe` i `dist` og skriver ut filbanen.
Kopier EXE-filen dit du ønsker. Python trengs bare ved kjøring fra kildekoden
eller bygging. Byggefiler og kjørbare filer er utelatt fra Git.

Signering krever utgiverens Windows-konto og DPAPI-beskyttede nøkkel
utenfor Git på byggemaskinen. Ikke kopier nøkkelen inn i prosjektet.
Publiser EXE-filen og `dist/SuperApp-Windows.json` sammen i samme GitHub
Release med taggen `v<versjon>`. Ikke endre filene etter signering.
Signeringen leser `minimum_client_version` i `server4/config.json`.
La grensen stå ved valgfrie oppdateringer. Ved obligatoriske oppdateringer
må ny release bekreftes tilgjengelig før serveren startes med høyere grense.
Start fra Python bruker verken oppdateringskontroll eller lagrede EXE-filer.

| Modul | Ansvar |
| --- | --- |
| contracts.py | Pakker, svar og feilkoder |
| transport.py | WSS, innlogging, tidsavbrudd, svar og varsler |
| worker.py | Overføring mellom Qt-tråden og asyncio |
| updates.py | Versjonssjekk, signaturkontroll og godkjente nedlastinger |
| state.py | Navigasjon, medlemskap og ordnet historikk |
| window.py | Visninger og brukerhandlinger |
| widgets.py | Felles komponenter og visuell stil |

Se [serverkontrakten](../server4/docs/phase4.md) og [arbeidsflyten](../ARBEIDSFLYT.md).
