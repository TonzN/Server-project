# SuperApp desktop client

[Download 0.2.4 for Windows x64](https://github.com/TonzN/Server-project/releases/tag/v0.2.4) · [See the demo](../README.md) · [Understand the system](../docs/architecture.md)

Open `SuperApp-0.2.4.exe`. Close older windows before signing in with the same account. Builds up to 0.2.0 cannot sign in or update themselves. Download 0.2.4 manually once to move to the new update flow.

## First session

1. Choose **Log in** or **Create account**. Registration requires matching passwords. Enter advances through the fields and submits from the last field. **Back** clears the form.
2. Under **Friends**, select **Add friend** and enter an exact username. The recipient opens **Requests → Accept**. Select **Message** to start a private conversation. Friends can retrieve messages sent while they were offline.
3. Select **Group chats → New group chat** for a single shared conversation. Select **+** on the left rail for a server with multiple channels.
4. Open **Members → Invite by username**. The recipient chooses **Requests → Join**. Owners and admins can add channels to servers.
5. Click a server's initials to switch communities. Select **S4** to return to friends, requests, global chat and settings. **Settings** includes logout, compact messages and timestamps. Display preferences are saved locally.

Use two windows and two different accounts to try both sides of an invitation. If the connection drops or the session expires, log in again. Check history before resending an unconfirmed message. Legacy direct messages remain separate from the friend inbox.

## Edit and delete

Right-click your own message to **Edit message**, **Copy text** or **Delete message**. Edits support up to 4,000 characters. The delete dialog previews the post and defaults to Cancel. Confirming removes the message from chat and future history pages. A deletion audit records the time and encrypted references. Existing backups and copies made by other people may still contain earlier text.

## Unread messages and notifications

Open a conversation and scroll to the bottom in the active window to mark the loaded messages as read. A dot on S4 or a server indicates unread conversations. The sidebar shows counts. The initial sync restores badges silently. New messages, friend requests and invitations trigger in-app notices. Enable desktop notifications in **Settings** for generic notifications while the app is running in the background. Windows notification settings also apply.

The client renews its token automatically during a connected session. Log in again after 24 hours. If a request is rate limited, wait before retrying.

## Updates

On 0.2.1–0.2.3, restart and select **Update and restart**. Declining exits the client. The server requires 0.2.4.

The packaged app checks public GitHub Releases when it starts, including prereleases. It retrieves metadata first. **Update and restart** approves the executable download. **Not now** skips an optional update. **Exit** declines a required update. If GitHub is unreachable, restart to retry. The server enforces the minimum version independently.

The updater checks an Ed25519 signature on the release metadata and verifies the file length and SHA-256. Windows may display a warning because the EXE itself has no Authenticode signature. Accepted versions are cached under `%LOCALAPPDATA%\SuperApp\releases`. Opening the original desktop file starts the highest verified cached version. Check the window title for the active version.

## Run and test from source

Use PowerShell in the repository root with Python 3.10 or newer.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r client/requirements.txt
.\.venv\Scripts\python.exe -m unittest client.test_auth client.test_updates -v
.\.venv\Scripts\python.exe -m client
```

The tests use simulated network calls and temporary files. Running the app from source bypasses the packaged updater and connects to the development endpoint configured in [transport.py](transport.py).

## Build and publish on Windows

Use **Releases** in the local Server 4 Control Panel. Select the project under **Deployment** first. Enter a unique increasing numeric version, optional title and notes. The test-release checkbox defaults to on. Both test and stable releases can trigger update offers.

**Build & sign** stages the latest pushed dev-build commit available locally, overrides the version only in staging, runs desktop tests, builds the EXE and signs the update manifest. The minimum version comes from the staged server configuration. **Review & publish** checks migration status, prompts for approval and validates both uploads before publishing the GitHub draft. Rebuild if dev-build moves. See the [operator workflow](../ARBEIDSFLYT.md).

### Manual alternative

Set the version in [__init__.py](__init__.py). Close any running copy of the executable you intend to replace.

```powershell
.\.venv\Scripts\python.exe -m pip install "pyinstaller>=6.11,<7" "pywin32>=308"
.\.venv\Scripts\python.exe -m tools.build_client
```

The [builder](../tools/build_client.py) writes `dist/SuperApp-<version>.exe`. Keep generated artifacts out of Git. To publish an update, the release maintainer runs the following on the signing machine.

```powershell
.\.venv\Scripts\python.exe -m tools.sign_client
```

The [signing tool](../tools/sign_client.py) requires the publisher's existing Windows account and DPAPI-protected private key outside Git. Upload the EXE and `dist/SuperApp-Windows.json` together to a GitHub release tagged `v<version>`. Do not modify the files after signing.

The default minimum comes from `server4/config.json`. Leave it unchanged for an optional release. For a mandatory upgrade, verify the new public download and signature before restarting Server 4 with the new minimum. See [the release and verification guide](../docs/architecture.md#releases-and-verification).
