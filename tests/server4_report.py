"""Run unittest discovery and present the results by Server 4 feature."""
from collections import Counter, defaultdict
from contextlib import redirect_stderr, redirect_stdout
import io
import os
import sys
from time import perf_counter
import unittest
import warnings


SECTIONS = {
    "Venner og private samtaler": {
        "signal_dm": "Krypterte direktemeldinger, enhetsnøkler og avvist klartekst",
        "desktop_transport": "Klientens nettverkslag og global historikk",
        "older_server": "Ny klient kan sende globalt via en eldre server",
        "social_pages": "Samtidige forespørsler og sideinndeling",
        "client_state": "Sene svar og trukket tilgang ryddes fra klienten",
        "friend_flow": "Venneforespørsler, varsler og meldinger uten nett",
        "space_settings": "Serverbilder, navn, kanalroller og tilstedeværelse",
        "profile_images": "Profilbilder og tilgang ved endret vennskap og medlemskap",
        "voice_channels": "Taletilgang, mikrofonrettigheter, utkastelse og maks åtte deltakere",
        "space_access": "Invitasjoner, roller og tilgang til kanalhistorikk",
        "social_identity": "Økt, inndata og varig gruppemedlemskap",
    },
    "Konto og innlogging": {
        "build_gate": "Filsjekk ved registrering og innlogging",
        "release_enforcement": "Obligatorisk release og senere valgfrie oppdateringer",
        "login_minimum": "Minsteversjon etter omstart",
        "client_version": "Utdaterte klienter stoppes før registrering og innlogging",
        "profile_crud": "Opprett, les, endre og slett en bruker i PostgreSQL",
        "registration": "Registrering lagrer riktig sikkerhetsmodus",
        "failed_registration": "Databasefeil avviser registreringen",
        "unique_username": "Samtidig registrering av samme navn gir én konto",
        "phone_login": "Registrering og innlogging på mobil uten PC",
        "phone_limits": "Serveren stenger direktemeldinger, tale og alt annet mobilen ikke har tilgang til",
        "phone_gate": "Nettsted, versjon og brytere sjekkes før passordet",
        "phone_and_windows": "Kravet til Windows-klienten står, og klienttypen kan ikke byttes underveis",
        "phone_registration": "Registreringsgrense per nett og avviste brukernavn",
        "windows_registration": "Registreringsgrense per nett også på Windows",
        "password_length": "Nye kontoer krever fire tegn, gamle passord virker fortsatt",
        "daily_guesses": "Døgngrense for passordgjetting fra ukjente nett",
        "login_lockout": "Fremmede kan ikke låse en konto ute fra sitt vanlige nett",
        "phone_switches": "Mobilbryterne er av fra start og huskes etter omstart",
        "phone_events": "Private samtaler varsles ikke til mobil",
        "phone_database": "Mobilkontoer, vennskap og kanaler i PostgreSQL",
        "hash_thread": "Passordsjekk stopper ikke andre klienter",
        "login": "Feil passord avvises og riktig passord gir tilgang",
        "get_id": "get_id returnerer egen bruker-ID",
        "async_identity": "Tilgangsnivå hentes for riktig bruker",
        "unknown_user": "Ukjent brukernavn gir samme svar og ventetid som feil passord",
        "duplicate_login_keeps_current_member": "Ekstra innlogging forstyrrer ikke aktiv økt",
    },
    "Økter og WebSocket": {
        "action_guards": "Alle handlinger avviser ugyldige økter",
        "socket_boundaries": "Tilkobling og identitet kan ikke byttes under innlogging",
        "social_guards": "Alle sosiale handlinger krever riktig tilkobling",
        "denied_mutations": "Avviste handlinger endrer ikke private samtaler eller roller",
        "session_is_private": "Brukere har separate økter",
        "server_supplies_socket": "Økten bruker serverens WebSocket",
        "set_user_socket": "set_user ignorerer socket fra klienten",
        "registered_contracts": "Alle handlinger har riktig async-oppsett",
        "invalid_packet": "Ufullstendig forespørsel avvises",
        "limits": "Innloggingsgrense og absolutt utløp håndheves",
        "session_traffic": "Travel konto blokkerer ikke ping og fornyelse",
        "consecutive_requests": "Forespørsler på rad behandles uten fast pause",
        "token_cache": "Signaturen sjekkes én gang, utløp hver gang",
        "traffic": "IP-grenser, proxy, samtidige tilkoblinger og kontokvoter",
        "rotation": "Gamle JWT og feil tilkobling avvises etter fornyelse",
        "auto_renew": "Klienten fornyer JWT automatisk før utløp",
        "token_errors": "Manglende og ugyldige token gir riktig feilsvar",
        "denied_ping": "Ugyldig ping forlenger ikke økten",
        "ping_through_dispatch": "Ping gir pong med riktig tag",
    },
    "Meldinger og historikk": {
        "message_changes": "Bare eieren kan redigere og slette private meldinger",
        "global_changes": "Global sletting fjerner tekst og lagrer kryptert revisjon",
        "unread": "Krypterte leseposisjoner for global, gruppe og direktechat",
        "chat": "Global chat leveres og lagres",
        "known_messages": "Klienten henter historikk bare når den mangler meldinger",
        "retired_actions": "Gamle handlinger er stengt og tilstedeværelse er begrenset",
        "dm_send_failure": "Direktemelding er lagret selv om utsendingen feiler",
        "global_send": "Global sending returnerer lagret ID og når gamle klienter",
        "legacy_global_limit": "Gammel global sending har samme lengdegrense som den nye",
        "push_failure": "Varslingsfeil etter lagring melder ikke mislykket sending",
        "database_failure": "Databasefeil gir aldri Sent, og ingen mottar meldingen",
        "group_push_order": "Gruppemelding lagres før utsending",
        "slow_client": "Treg klient forsinker ingen og kobles fra ved full kø",
        "orphaned_group_recipient": "Frakoblet mottaker blokkerer ikke gruppen",
        "group_history": "Bare medlemmer får historikk i riktig rekkefølge",
        "history_name_collision": "Historikk avvises ved like bruker- og gruppenavn",
    },
    "Chatrom og ny tilkobling": {
        "group_membership": "Brukeren kan bli med i og forlate en gruppe",
        "missing_group_keeps_subscription": "Ukjent gruppe endrer ikke aktivt rom",
        "global_reconnect": "Global chat virker etter ny innlogging",
        "aborted_disconnect_and_delayed_cleanup": "Avbrutt utlogging og forsinket opprydding håndteres",
        "cleanup_before_close_failure": "Feil ved lukking av socket etterlater ingen aktive rom",
        "listener_shutdown": "Nedstenging rydder opp i aktive økter",
    },
    "Drift og tilgang": {
        "admin_shutdown": "App-admin kan ikke stoppe serveren",
        "revoked_shutdown": "Fjernet adminrettighet gjelder umiddelbart",
        "role_permissions": "WebSocket-klienter kan ikke endre kontoroller",
        "operator_controls": "Privat panel styrer roller, sperringer og riktig sesjon",
        "private_logs": "Loggene utelater innhold, token og passord",
        "event_file": "Loggfilen roteres og filtrerer bort andre meldinger",
        "parallel_clients": "Samtidige klienter får svar og rydder opp etter seg",
    },
    "Infisical og konfigurasjon": {
        "required_settings": "Ugyldige innstillinger stopper oppstart",
        "no_fallback": "Infisical-feil aktiverer ikke gamle verdier",
        "eu_source": "EU-endepunktet brukes ved oppstart",
        "secret_import": "Import krever bekreftet lesetilgang",
        "secret_conflict": "Eksisterende verdier overskrives ikke",
    },
    "Testrapport": {
        "report_failure": "Feil vises med testnavn og stopper oppstart",
        "report_skip": "Tester som hoppes over telles separat",
    },
    "Oppstart og synkronisering": {
        "presence": "Online-listen krever privat Unix-sokkel",
        "panel_auth": "Panelet krever verifisert SSH-nøkkel",
        "panel_package": "Installerer kun testet pakke og viser migreringsfeil",
        "panel_control": "Kontrollpanelet styrer bare Server 4",
        "panel_log": "Loggvisningen utelater fritekst og sensitive verdier",
        "panel_catalog": "Tabellfeil holdes adskilt fra aktive forbindelser",
        "deploy_rollback": "Manglende migrering stopper installasjon og oppstartsfeil rulles tilbake",
        "bundle": "Lokale brukerdata holdes utenfor opplastingen",
        "install": "Installasjon bevarer serverens brukerdata",
        "no_launch_after_failure": "Feil stopper oppstarten",
        "start_after_sync": "Serveren starter etter vellykket synkronisering",
        "follow_logs": "Loggvisning starter ikke serveren",
        "logs_window": "Windows åpner loggen i egen terminal",
        "pool_failure_prevents_listening": "Databasefeil hindrer oppstart",
        "pool_closed_on_server_error": "Databasepoolen lukkes ved serverfeil",
    },
}


class ReportResult(unittest.TestResult):
    """Retain each test once, including tests with several failing subtests."""

    def __init__(self) -> None:
        super().__init__()
        self.times = {}
        self.passed = set()

    def startTest(self, test: unittest.TestCase) -> None:
        super().startTest(test)
        self.started = perf_counter()

    def stopTest(self, test: unittest.TestCase) -> None:
        self.times[test.id()] = perf_counter() - self.started
        super().stopTest(test)

    def addSuccess(self, test: unittest.TestCase) -> None:
        super().addSuccess(test)
        self.passed.add(test.id())

    def display(self, elapsed: float) -> None:
        """Print feature groups, individual failures and a final status line."""
        labels = {f"test_{key}": (group, title) for group, cases in SECTIONS.items()
                  for key, title in cases.items()}
        groups = defaultdict(list)
        skipped = {test.id(): reason for test, reason in self.skipped}
        expected = {test.id() for test, _ in self.expectedFailures}
        failed = 0
        for test_id, duration in self.times.items():
            name = test_id.split(".")[-1]
            group, title = labels.get(name, ("Andre tester", name))
            if test_id in skipped:
                continue
            status = "OK" if test_id in self.passed else "FEIL"
            if test_id in expected:
                status = "FORVENTET FEIL"
            if status == "FEIL":
                failed += 1
            groups[group].append((status, title, duration))

        for group in [*SECTIONS, "Andre tester"]:
            rows = groups[group]
            if not rows:
                continue
            passed = sum(status == "OK" for status, _, _ in rows)
            print(f"\n{group}   {passed}/{len(rows)}")
            print("-" * 76)
            for status, title, duration in sorted(rows, key=lambda row: row[0] == "OK"):
                print(f"  [{status}]  {title:<56} {duration * 1000:6.0f} ms")

        for reason, count in Counter(skipped.values()).items():
            print(f"\nHoppet over {count} tester. {reason}")
        for test, trace in self.failures + self.errors:
            print(f"\n[FEIL] {test.id()}\n{trace.rstrip()}")
        for test in self.unexpectedSuccesses:
            print(f"\n[FEIL] Uventet suksess i {test.id()}")
        summary = [f"{len(self.passed)} bestått"]
        if failed:
            summary.append(f"{failed} feilet")
        if self.errors and not failed:
            summary.append(f"{len(self.errors)} feil under oppsett eller opprydding")
        if expected:
            summary.append(f"{len(expected)} forventede feil")
        if skipped:
            summary.append(f"{len(skipped)} hoppet over")
        if not self.testsRun:
            summary.append("ingen tester kjørt")
        outcome = "OK" if self.testsRun and self.wasSuccessful() else "FEIL"
        print("\n" + "=" * 76)
        print(f"[{outcome}]  {'  |  '.join(summary)}  |  {elapsed:.2f} s\n")


def main() -> int:
    """Keep application output separate from the report and propagate failures."""
    mode = "PostgreSQL og WebSocket + lokale tester" if os.getenv("SERVER4_INTEGRATION") == "1" else "Lokale tester"
    result = ReportResult()
    start = perf_counter()
    print(f"\nSERVER 4   /   {mode}", flush=True)
    diagnostics = io.StringIO()
    with redirect_stdout(io.StringIO()), redirect_stderr(diagnostics), warnings.catch_warnings(record=True) as notices:
        suite = unittest.defaultTestLoader.discover("tests")
        suite.run(result)
    elapsed = perf_counter() - start
    lines = diagnostics.getvalue().splitlines()
    slow = [line for line in lines if line.startswith("Executing <") and " took " in line]
    if notices or lines:
        print("\nMerknader")
        for message in dict.fromkeys(f"{w.category.__name__} - {w.message}" for w in notices):
            print(f"  {message}")
        if slow:
            print(f"  asyncio rapporterte {len(slow)} langsomme operasjoner.")
        for line in lines:
            if line not in slow:
                print(f"  {line}")
    result.display(elapsed)
    return 0 if result.testsRun and result.wasSuccessful() else 1


if __name__ == "__main__":
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
