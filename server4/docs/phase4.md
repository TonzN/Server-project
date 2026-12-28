# Fase 4 – venner, gruppechatter og servere

## Ny kontrakt på dev-build

Den nye [klienten](../../client/README.md) bruker samme WSS-tilkobling,
token, innloggingsrekkefølge og meldingsramme som tidligere. Etter innlogging
bruker den `action="social"` med en unik `tag` og et JSON-objekt i `data`.
Serveren kontrollerer at økten tilhører forbindelsen. Aktøren kommer fra
økten. `user` er eksakt brukernavn til den andre personen.

| data.op | Andre felt i data | Virkning |
| --- | --- | --- |
| sync | Ingen | Egne links, invites og spaces med medlemmer og kanaler |
| request, accept, reject, cancel, unfriend | user | Send, godta, avslå, trekk tilbake eller avslutt vennskap |
| create | name, kind = group eller server | Opprett privat rom med eier og general-kanal |
| channel | space, name | Eier eller admin legger til tekstkanal i en server |
| invite, revoke, remove | space, user | Inviter, trekk invitasjon eller fjern medlem |
| promote, demote | space, user | Eier endrer administratorrolle innenfor rommet |
| join, decline, leave | space | Godta, avslå eller forlat som medlem eller admin |
| send | channel eller user, body | Lagre inntil 4000 tegn i en kanal eller mellom venner |
| history | channel eller user, valgfri before | Inntil 50 meldinger før oppgitt meldings-ID |
| global_history | valgfri before | Les global chat etter join_group_chat |

Eksempel på svar etter at en invitasjon er sendt:

```json
{"data":[{"ok":true,"result":{}},"desktop-7"]}
```

Ved avslag inneholder objektet `ok=false` og en stabil `error`, for eksempel
`forbidden` eller `conflict`. Historikk gir `posts` i stigende ID-rekkefølge
og `more`. En oppdatering sender `{"event":"refresh"}` med tag `social_event`
etter at transaksjonen er bekreftet. Kun klienter som har tatt i bruk
`social` mottar slike varsler. Klienten henter gjeldende data på nytt og
oppdaterer også hvert 20. sekund. Global sending bruker fortsatt `message_group`.

En gruppechat har én kanal. En server kan ha flere. Alle medlemmene kan se
hele historikken i alle kanalene. Invitasjon alene gir ingen tilgang.
Admin kan fjerne medlemmer. Eier kan i tillegg endre eller fjerne admin.
Eier kan foreløpig ikke forlate eller overføre eierskap. Avsluttet vennskap
stenger den nye direktemeldingshistorikken. Ved nytt vennskap er den synlig igjen.
Denne modellen endrer ikke eldre DM-handlinger.

## Utgangspunkt før fase 4

Server 4 håndterer WSS, registrering, innlogging, aktive økter, global chat
og direktemeldinger. [Rommodulen](room-refactor.md) tømmer medlemskap og
midlertidige rominvitasjoner ved frakobling. PostgreSQL hadde opprinnelig bare
`users` og `messages`. Meldinger identifiserer mottakeren med et navn.
En frakoblet mottaker får ingen ny direktemelding i dagens protokoll.

Klienten i `super server app` kobler sammen PyQt, køer og WebSocket-kall.
Den behandler enkelte svar som tekstlige Python-objekter og viser egen
melding straks den er sendt. En vellykket sending alene bekrefter ikke
at serveren har lagret meldingen.

## Akseptansetester for neste versjon

Bruk tre separate testkontoer i en isolert database.

1. Ada sender Bo en venneforespørsel mens Bo er frakoblet. Bo ser den
   ved innlogging. Bare Bo kan godta. Begge ser vennskapet etter ny innlogging.
2. Test avslag, tilbaketrekking, doble forespørsler og fjerning av en venn.
   To samtidige forespørsler skal ikke gi to vennskap.
3. Ada inviterer Bo til en privat gruppechat. Ingen meldinger eller historikk
   er tilgjengelig før Bo godtar. En tredje bruker får ikke tilgang ved å
   oppgi samme samtale-ID eller et annet brukernavn i forespørselen.
4. Opprett to servere med samme visningsnavn. Opprett to kanaler i den ene.
   Kontroller at historikk og nye meldinger havner i riktig kanal, også når
   to personer bytter kanal samtidig.
5. Start serverprosessen på nytt. Vennskap, ventende invitasjoner, medlemskap
   og meldinger skal fortsatt finnes. Lukkede forbindelser skal være borte.
6. Fjern Bo mens chatten er åpen. Kontroller at sending, lesing og varsler
   stopper. En forsinket klientrespons skal ikke vise historikk i feil kanal.
7. Kjør eksisterende klient mot samme server. Kontroller registrering,
   innlogging, global chat og frakobling uten nye, ukjente meldinger.
8. Test den nye klienten med tomme lister, flere ventende forespørsler,
   nettverksbrudd, lange meldinger og en avvist handling.

Se [produksjonsoppgaver](../../TODO.md) for øvrige driftsbehov.
