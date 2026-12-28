# SuperApp 0.2.0 for Windows

Start `SuperApp-0.2.0.exe` fra skrivebordet eller `dist` i prosjektmappen.
Windows-filen er frittstående og usignert. Den kobler til utviklingsserveren
på one.com. Den gamle SuperApp-filen kan fortsatt brukes mot Server 4.
Lukk den før du logger inn med samme konto i et nytt vindu.

## Første test

1. Velg **Log in** for en eksisterende konto eller **Create account** for en
   ny konto. Ved registrering må du gjenta passordet i **Confirm password**.
   Enter går til neste felt og sender skjemaet fra siste felt. **Back** tar
   deg tilbake til start. Bruk to vinduer med ulike kontoer hvis du tester alene.
2. Under **Friends** velger du **Add friend** og skriver nøyaktig brukernavn.
   Den andre brukeren velger **Requests → Accept**. Velg **Message** for å
   skrive privat. Nye vennemeldinger lagres også når mottakeren er frakoblet.
3. **Group chats** gir én privat samtale. **Servers** gir flere kanaler.
   Opprett og åpne en av dem. Velg **Members → Invite by username**.
   Mottakeren velger **Requests → Join**.
4. I en server kan eier eller administrator velge **+ Channel**. Bruk initialene
   til venstre for å bytte server. **S4** tar deg tilbake til venner.
5. **Global chat** deles med den gamle klienten. **Settings** har utlogging,
   kompakt visning og klokkeslett. Disse visningsvalgene lagres lokalt.

Du må logge inn igjen etter nettverksbrudd eller utløpt økt. Ingen automatisk
videresending av meldinger etter et brudd. En privat samtale med en venn
bruker den nye innboksen. Gamle direktemeldinger er fortsatt i det gamle
systemet. Begge må bruke den nye klienten for å se de nye samtalene.

## Utvikling fra prosjektroten

```powershell
.\.venv\Scripts\python.exe -m pip install -r client/requirements.txt
.\.venv\Scripts\python.exe -m unittest client.test_auth -v
.\.venv\Scripts\python.exe -m client
```

For å bygge en ny Windows-fil, sett versjonen i `client/__init__.py`.
Lukk eventuelle kjørende kopier av filen du skal erstatte.

```powershell
.\.venv\Scripts\python.exe -m pip install "pyinstaller>=6.11,<7"
.\.venv\Scripts\python.exe -m tools.build_client
```

Byggeskriptet legger `SuperApp-<versjon>.exe` i `dist` og skriver ut filbanen.
Kopier EXE-filen dit du ønsker. Python trengs bare ved kjøring fra kildekoden
eller bygging. Byggefiler og kjørbare filer er utelatt fra Git.

| Modul | Ansvar |
| --- | --- |
| contracts.py | Pakker, svar og feilkoder |
| transport.py | WSS, innlogging, tidsavbrudd, svar og varsler |
| worker.py | Overføring mellom Qt-tråden og asyncio |
| state.py | Navigasjon, medlemskap og ordnet historikk |
| window.py | Visninger og brukerhandlinger |
| widgets.py | Felles komponenter og visuell stil |

Se [serverkontrakten](../server4/docs/phase4.md) og [arbeidsflyten](../ARBEIDSFLYT.md).
