# SuperApp

**A Windows chat app for friends and small communities.** Send a private message, invite a few people to a group chat, or create a server with separate text channels for each topic.

There is also an [iPhone and iPad preview](https://vps-5510.onecom-cloud.one/app/) for Safari. It installs from the browser and is built to work [without a PC](docs/mobile-login.md). Phone sign-in stays closed until the operator opens it. See [mobile status](ios/README.md).

This repository also contains the [Python backend](server4/) and a separate [Windows control panel](#server-4-control-panel) for running the service, managing accounts and shipping updates. [Read the development log](blog/30-12-2026.md).

[**Download SuperApp 0.6.5 for Windows x64**](https://github.com/TonzN/Server-project/releases/download/v0.6.5/SuperApp-0.6.5.exe) · [Release notes](https://github.com/TonzN/Server-project/releases/tag/v0.6.5) · [System architecture](docs/architecture.md) · [Report a bug](https://github.com/TonzN/Server-project/issues)

![SuperApp demo showing friend requests, a server channel, live replies and the member list](docs/media/superapp.gif)

*Three test accounts planning a night hike. Captured in the desktop app against an isolated Server 4 instance.* [View a still image](docs/media/channels.png)

## Try it with a friend

1. Open **SuperApp-0.6.5.exe**. No installer or Python setup is needed. Choose **Create account** or **Log in**.
2. Choose **Friends → Add friend** and enter your friend's exact username. They can choose **Requests → Accept**.
3. Select **Message** to chat privately. Both of you must have signed in once with 0.5.0 or newer. Your friend can read the message when they come back online.
4. Use **Group chats** for a single shared conversation. For several topics, click **+** on the far left to create a server. Open **Members → Invite by username** to bring people in.

**Upgrading?** From 0.2.1 onward, choose **Update and restart** at launch. Server 4 requires 0.6.0. Version 0.2.0 needs one manual download.

**Test release.** The app connects to a shared development server. Use a test password you don't use elsewhere and keep sensitive information out of chats. Windows may warn about the unsigned executable. The app checks GitHub at startup and asks before downloading updates.

## Find your way around

| Home | Invitations |
| --- | --- |
| [![Online friends and private messages](docs/media/friends.png)](docs/media/friends.png) | [![Incoming friend requests](docs/media/requests.png)](docs/media/requests.png) |
| Select **S4** for friends, direct messages, global chat and settings. | Accept or decline requests and invitations. Pending requests survive sign-out. |

| Channels | Members |
| --- | --- |
| [![A conversation in the routes channel](docs/media/channels.png)](docs/media/channels.png) | [![Server members and role controls](docs/media/members.png)](docs/media/members.png) |
| Select a server's initials to see its channels. Each channel keeps its own history. | Owners and admins can invite members. Owners can promote and demote admins. |

## From a notification to a conversation

Unread counts follow your account across sessions. When the app is active and you reach the bottom of a conversation, the client marks the latest loaded message as read. Optional Windows notifications leave out the message text and work while the app is running.

Right-click your own message to edit, copy or delete it. A preview lets you check the message before confirming deletion. Deleted messages disappear from the conversation for everyone.

## Voice and privacy

Servers can have voice channels for up to eight people. You join muted, and choose microphone and speakers under **Settings → Voice settings**.

Since **0.5.0**, new direct messages between friends are [encrypted on the two PCs](docs/signal-dms.md). Compare the **Safety number** with your friend to confirm who you are talking to. Use one Windows profile per account. The keys cannot be recovered if that profile is lost. The encryption has not had an independent security review. The server can still read group chats, channels, global chat and older direct messages.

## How it works

[![SuperApp architecture showing the chat path through Nginx to Server 4 and PostgreSQL, the SSH operator path and the GitHub update path](docs/media/architecture.svg)](docs/media/architecture.svg)

The PyQt6 client talks to a Python WebSocket service over TLS. PostgreSQL stores friendships, invitations, memberships and messages. The service keeps active connections in memory. A **server** in the interface is a private community hosted by that service.

Login replaces the short-lived connection token with a session token bound to that socket. The client renews it before expiry for up to 24 hours. Server 4 limits requests per account and applies a higher shared limit per IP. Read positions are encrypted at rest.

[**Read the system guide**](docs/architecture.md) for diagrams, the login sequence, a complete message trace, permission checks, database tables and the update process.

## Global chat benchmarks

**5,000 WebSocket sessions** shared one global room in a 35-second test on a 2 vCPU, 4 GiB Ubuntu VPS. The server stored 105 posts and the test clients verified all 524,895 expected deliveries. A separate run with **2,500 sessions** and 10 posts per second verified **874,650 deliveries** in 35 scheduled seconds.

[![Host CPU and delivery p95 for 2,500 sessions at 10 posts per second and 5,000 sessions at 3 posts per second](benchmarks/workloads.svg)](benchmarks/README.md)

Both tests used synthetic credentials and a temporary PostgreSQL database. The generator ran on the same host over loopback. Public TLS, password verification and durable disk flushes were outside these two runs. The service configuration still caps connections at 100.

[**Read the benchmark report**](benchmarks/README.md) for the four runs, queue measurements, latency and original exports.

## Server 4 control panel

The operator opens a separate Windows app with an authorized SSH key. The overview puts service health, the WebSocket listener, PostgreSQL connections and online users side by side. A client can reach the listener and still fail login, so the panel separates connection events from authentication results.

[![Control panel overview with four example users, five database connections and a filtered event log](docs/media/panel-overview.png)](docs/media/panel-overview.png)

*Captured in the PyQt6 panel with simulated accounts, events, file changes and traffic. Click any screenshot to enlarge it.*

| Accounts and sessions | VPS traffic |
| --- | --- |
| [![Account roles, bans and session controls](docs/media/panel-users.png)](docs/media/panel-users.png) | [![Received and sent traffic with host resource usage](docs/media/panel-traffic.png)](docs/media/panel-traffic.png) |
| Change a role, ban or unban an account, or end one session. Community admins have no SSH privileges through the app. | Compare incoming and outgoing traffic with CPU, RAM and disk usage. These counters include every service on the Ubuntu host. |

| Git review | Windows releases |
| --- | --- |
| [![Selecting files and reviewing a diff before committing](docs/media/panel-git.png)](docs/media/panel-git.png) | [![Preparing a test release with a version, title and notes](docs/media/panel-releases.png)](docs/media/panel-releases.png) |
| Review a diff, select files and write a local commit. A separate push review lists every outgoing commit on `dev-build`. | Choose a version, name, notes and test or stable status. Build the client and sign its update manifest before reviewing publication. |

**Server deployment** tests a snapshot of the local checkout against disposable PostgreSQL on Ubuntu. If migrations or grants are missing, the panel offers to create and verify an encrypted backup, apply the SQL and recheck the result before installation. If startup fails, the installer attempts to restore the previous code. **Backups** creates encrypted database archives on the host and verifies existing copies.

**Client publication** builds from the latest pushed `dev-build` commit. Migration differences trigger an extra confirmation. Users choose whether to download the update. A required minimum version prevents login until they upgrade.

[Operator setup](server4/README.md#windows-control-panel) · [How deployments and releases differ](docs/architecture.md#operator-workflows) · [Development log](blog/30-12-2026.md)

## Work on SuperApp

The default branch is `dev-build`. The current application lives in [client/](client/) and [server4/](server4/). The older `main` and `lab` branches remain available for reference.

To set up the desktop client from a checkout, use Windows PowerShell and Python 3.10 or newer from the repository root.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r client/requirements.txt
.\.venv\Scripts\python.exe -m unittest client.test_auth client.test_updates client.test_voice -v
```

`python -m client` opens the app, but the shared service only accepts official builds and refuses login from source. For testing against a server with synthetic data, see the [isolated test setup](server4/README.md#full-suite).

| I want to… | Start here |
| --- | --- |
| Build, test or sign the Windows client | [Desktop guide](client/README.md) |
| Work on the iPhone and iPad app | [Mobile guide](ios/README.md) · [Phone sign-in](docs/mobile-login.md) |
| Run the backend or integration suite | [Server 4 guide](server4/README.md) |
| Measure WebSocket performance | [Run a load test](server4/README.md#chat-load-test) · [Results and methodology](benchmarks/README.md) |
| Trace a WebSocket request | [Protocol](server4/docs/data-contracts.md) · [Social actions](server4/docs/phase4.md) |
| See what's still in progress | [Status](AGENTSNOTES.md) · [Backlog](TODO.md) · [CI runs](https://github.com/TonzN/Server-project/actions/workflows/server4.yml) |
| Follow the maintainer workflow in Norwegian | [Arbeidsflyt](ARBEIDSFLYT.md) · [Drift](server4/docs/drift.md) |
