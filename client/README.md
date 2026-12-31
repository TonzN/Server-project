# SuperApp desktop client

[Download 0.5.0 for Windows x64](https://github.com/TonzN/Server-project/releases/tag/v0.5.0) · [See the demo](../README.md) · [Understand the system](../docs/architecture.md)

Open `SuperApp-0.5.0.exe`. Close older windows before signing in with the same account. Server 4 requires 0.5.0 or newer. Builds up to 0.2.0 cannot update themselves, so download the current version once. The source is at 0.6.0, the next release.

## First session

[Encrypted direct messages](../docs/signal-dms.md) arrived in 0.5.0. Both friends must have signed in once with that version. Use **Safety number** to compare identities. One Windows profile per account is supported, without key recovery.

1. Choose **Log in** or **Create account**. Registration requires matching passwords. Enter advances through the fields and submits from the last field. **Back** clears the form.
2. Under **Friends**, select **Add friend** and enter an exact username. The recipient opens **Requests → Accept**. Select **Message** to start a private conversation. Friends can retrieve messages sent while they were offline.
3. Select **Group chats → New group chat** for a single shared conversation. Select **+** on the left rail for a server with multiple channels.
4. Open **Members → Invite by username**. The recipient chooses **Requests → Join**. Owners and admins can add channels to servers.
5. Click a server's initials to switch communities. Select **S4** to return to friends, requests, global chat and settings. **Settings** includes logout, compact messages and timestamps. Display preferences are saved locally.

Use two windows and two different accounts to try both sides of an invitation. If the connection drops or the session expires, log in again. Check history before resending an unconfirmed message. Legacy direct messages remain separate from the friend inbox.

## Message appearance

The message under the pointer is lightly highlighted. **Settings → Message box theme** switches between **Clean** (the default, same color as the chat), **Filled** and **Outlined**. The choice is stored on this PC. The iPhone app has the same setting.

## Edit and delete

Edit directly in the message row. **Enter** saves, **Shift+Enter** inserts a line and **Esc** cancels. The normal chat row and deletion preview share the same initials, author and local timestamp. The editor keeps your draft during a refresh or a rejected save. Switching conversations closes the editor.

Right-click your own message to **Edit message**, **Copy text** or **Delete message**. Edits support up to 4,000 characters. The delete dialog previews the post and defaults to Cancel. Confirming removes the message from chat and future history pages. A deletion audit records the time and encrypted references. Existing backups and copies made by other people may still contain earlier text.

## Emoji and communities

Use the smiley inside the message field or beside the edit controls. Search by English name and click a result. Typing the final colon in `:smile:`, `:heart:` or `:thumbsup:` inserts the Unicode character at the cursor. Unknown codes stay as text. Windows supplies the glyphs, so some newer characters and flags may display differently across devices. Install the updated [client dependencies](requirements.txt) before running or packaging the client.

Click **Members** at the top of the chat to hide or show the panel on the right and resize the chat. The panel opens directly inside the chat, flush with the right edge. Servers list the owner first, then administrators and members. Within each role, online users come first, then names in alphabetical order. Group chats keep one list. Each group or server remembers its own choice until logout. A green dot on the avatar means online, gray means offline. Hover for the status. Presence updates on sync, normally within 20 seconds. Use **Manage members** at the bottom of that panel for invitations and roles, or **Member details** as a regular member.

Use **Settings → Choose picture** to preview and share a profile picture. **Remove** restores your initials. Friends and people in your groups and servers can see your picture, including beside your messages. Other users see initials. Only a cropped 48 × 48 image is uploaded. Previously downloaded copies cannot be recalled.

Owners can rename a server or group under **Server settings** or **Group settings**. Server owners can also preview, replace or remove a square image. Choose a PNG, JPEG or WebP up to 24 megapixels. The client sends only the cropped 48 × 48 pixels. Owners and admins can use **Server settings → Rename channel**.

## Unread messages and notifications

Open a conversation and scroll to the bottom in the active window to mark the loaded messages as read. A dot on S4 or a server indicates unread conversations. The sidebar shows counts. The initial sync restores badges silently. New messages, friend requests and invitations trigger in-app notices. Enable desktop notifications in **Settings** for generic notifications while the app is running in the background. Windows notification settings also apply.

The client renews its token automatically during a connected session. Log in again after 24 hours. If a request is rate limited, wait before retrying.

## Updates

When a release is required, declining it exits the client. Version 0.5.0 was required for everyone.

The packaged app checks public GitHub Releases when it starts, including prereleases. It retrieves metadata first. **Update and restart** approves the executable download. **Not now** skips an optional update. **Exit** declines a required update. If GitHub is unreachable, restart to retry. The server enforces the minimum version independently.

The updater checks an Ed25519 signature on the release metadata and verifies the file length and SHA-256. Windows may display a warning because the EXE itself has no Authenticode signature. Accepted versions are cached under `%LOCALAPPDATA%\SuperApp\releases`. Opening the original desktop file starts the highest verified cached version. Check the window title for the active version.

## Run and test from source

Use PowerShell in the repository root with Python 3.10 or newer.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r client/requirements.txt
.\.venv\Scripts\python.exe -m unittest client.test_auth client.test_updates client.test_voice -v
```

The tests use simulated network calls and temporary files. `client.test_secure_dm` also needs the [native Signal extension](../docs/signal-dms.md#build-and-isolated-checks).

`python -m client` starts the app from source without the packaged updater. It uses the endpoint in [transport.py](transport.py). The live service refuses login from source since 0.5.0, so point it at an isolated server.

## Build and publish on Windows

Use **Releases** in the local Server 4 Control Panel. Select the project under **Deployment** first. Enter a unique increasing numeric version, optional title and notes. The test-release checkbox defaults to on. Both test and stable releases can trigger update offers.

**Build & sign** stages the latest pushed dev-build commit available locally, overrides the version only in staging, runs desktop tests, builds the EXE and signs the update manifest. Set **Minimum** before building to include a minimum client version in the signed update. For example, version 0.6.0 with minimum 0.5.0 keeps the update optional for 0.5.0. With minimum 0.6.0, older clients must update to continue. A blank field uses the live minimum. Changing either field invalidates the previous build selection. The minimum must be at least the staged server configuration floor and at most the release version. **Review & publish** checks migration status, prompts for approval and validates both uploads before publishing the GitHub draft. Rebuild if dev-build moves. See the [operator workflow](../ARBEIDSFLYT.md).

### Manual alternative

Set the version in [__init__.py](__init__.py). The panel ignores this value and uses its own **Version** field. Close any running copy of the executable you intend to replace.

```powershell
.\.venv\Scripts\python.exe -m pip install "pyinstaller>=6.11,<7" "pywin32>=308"
.\.venv\Scripts\python.exe -m tools.build_client
```

The [builder](../tools/build_client.py) writes `dist/SuperApp-<version>.exe`. Keep generated artifacts out of Git. To publish an update, the release maintainer runs the following on the signing machine.

```powershell
.\.venv\Scripts\python.exe -m tools.sign_client
```

Without `--minimum`, the tool signs the floor from `server4/config.json`. Pass the live minimum instead, for example `--minimum 0.5.0`. The [signing tool](../tools/sign_client.py) requires the publisher's existing Windows account and DPAPI-protected private key outside Git. Upload the EXE and `dist/SuperApp-Windows.json` together to a GitHub release tagged `v<version>`. Do not modify the files after signing.

Leave **Minimum** blank to keep the current login requirement. After publication the panel verifies the public signed manifest and executable, then activates the minimum over SSH for new logins without restarting. If activation fails, retry in the same panel session. See [release verification](../docs/architecture.md#releases-and-verification).

## Release admission

Release 0.5.0 turned on file verification. Registration and login on the live service need an official Windows build from 0.5.0 onward. No manual device approval is required. If a published build is rejected, check the panel activation result before publishing again. See [file verification and limitations](../server4/docs/websocket-access.md).

## Voice and profiles

Choose or remove a profile picture in Settings. Your avatar also appears beside your name at the bottom left. Server owners and admins can choose **+ Voice channel**. Select a channel to join muted. **Unmute** enables your microphone with noise suppression and echo cancellation. Choose input and output devices under **Settings → Voice settings**. **Test speakers** plays a short local tone on the selected output. Mute your microphone first. If that device is disconnected, the test reports it instead of playing elsewhere. Calls use the Windows default when a saved device is missing. Changes apply on the next join. During a call, **Reconnect muted** briefly leaves and rejoins the same channel with your microphone off. If deafened, select **Listen** first. Rejoining depends on channel capacity and membership. **Deafen** also mutes your microphone. **Listen** restores playback only. Browse chat and use **Voice connected** or select the active channel to return to the grid. A green border marks speakers. The compact call panel shows the channel and server above your profile. Hover over the microphone and headphones for their current actions. The red phone ends the call. Up to eight people can join per channel. See [LiveKit setup](../ops/livekit/README.md).
