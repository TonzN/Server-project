# Server 4 på one.com

Driftsguide for utviklingsserveren. Daglig bruk av panelet står i [arbeidsflyten](../../ARBEIDSFLYT.md).
Hva som er installert akkurat nå, står i [AGENTSNOTES.md](../../AGENTSNOTES.md).

## Oppsettet

| Del | Hvor |
| --- | --- |
| Klientadresse | `wss://nord-chat.no/ws` fra klient 0.6.0. Eldre klienter bruker `wss://vps-5510.onecom-cloud.one/ws`, så begge må virke |
| TLS | Nginx med ett Let's Encrypt-sertifikat per adresse. `myapp` er one.com-adressen, `nord-chat` er nord-chat.no og `www`, begge i `/etc/nginx/sites-available/`. Sender `/ws` til `127.0.0.1:8765` og `/rtc` til LiveKit |
| Mobilappen | Statiske filer i `/var/www/superapp-ios/`, vist på `/app/` |
| Server 4 | systemd-tjenesten `server4.service`, kode i `~/Server-project-dev/server4` |
| Database | PostgreSQL `server4_dev` med rollen `server4_app` |
| Tale | [LiveKit og TURN](../../ops/livekit/README.md) |
| Hemmeligheter | Infisical EU, miljøet `dev` i `/` |
| Private filer | `~/.config/server4/`: `positions.key`, `backup.key`, `voice.json`, `infisical.json`, `client-policy.json`, `mobile-policy.json` |
| Sikkerhetskopier | `~/.local/state/server4/backups/` |

HTTP på `/` gir 301 til HTTPS. En vanlig HTTPS-forespørsel på `/` gir 426 fordi
tjenesten forventer WebSocket. Server 3 og Server 4 deler port 8765, så bare én kan kjøre.

## Hva skjer ved oppstart?

`python run_server.py` tester den lokale koden på Ubuntu, installerer den og starter tjenesten.
Panelets **Deployment** gjør det samme etter bekreftelse. Vanlig serverstart endrer aldri databasen.
Migreringer kjøres fra [panelet](../../ARBEIDSFLYT.md#databaseoppdateringer) etter en verifisert kopi.

For en ny, tom database opprettes først [basistabellene](../migrations/base/000_users_messages.sql),
deretter [migreringene](../migrations/) i stigende rekkefølge og til sist
[rettighetene](../../tools/social_grants.sql). Tabellen `server4_migrations` viser hva som er kjørt.
Ikke kjør en registrert migrering på nytt.

Nye kontoer får rollen basic. Ingen får admin automatisk.
Ved bytte av JWT-nøkkel må klientene logge inn på nytt.

## Infisical EU

Oppsettet er ferdig på one.com. Hopp over `--connect-infisical` ved vanlig bruk.
Importidentiteten har `No Access`. Leseidentiteten har `Viewer` i hele prosjektet.
Hold produksjonsverdier utenfor dette prosjektet.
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
`event=server_ready`, `event=login_denied` og `event=server_stopped`.
Klientdata, tag, passord og rå feilmeldinger skal ikke skrives til loggen.

Fra 0.2.4 avvises `kill_server` og `change_permission_level` over WebSocket, også for admin.
Bruk SSH-panelet til å stoppe tjenesten og administrere kontoer.
Gamle `users.json` ignoreres av Server 4.

Historikken i Git og den stabile Ubuntu-kopien av Server 3 er ikke omskrevet.
Gamle nøkler og databasepassord må roteres separat før produksjon.

## Historikk

- **28. desember 2026.** Infisical EU ble verifisert fra en midlertidig kopi. Se [loggen](2026-12-28.md).
- **29. desember 2026.** Ekstern WSS med TLS 1.3 ble bekreftet fra Windows. En klient som ble brutt av, logget
  inn igjen og fikk hver melding én gang. Migrering 001 ble kjørt etter en kontrollert kopi. To klienter prøvde
  vennskap, meldinger, kanaler og invitasjoner. Testkontoene ble fjernet.
- **30. desember 2026.** `5d611ad` ble installert med migrering 001–009 etter en verifisert, kryptert kopi.

Gjenoppretting av et ekte arkiv fra `server4_dev` er ikke prøvd.
