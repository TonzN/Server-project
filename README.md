# SuperApp

**A Windows chat app for friends and small communities.** Send a private message, invite a few people to a group chat, or create a server with separate text channels for each topic.

[**Download SuperApp 0.2.3 for Windows x64**](https://github.com/TonzN/Server-project/releases/download/v0.2.3/SuperApp-0.2.3.exe) · [Release notes](https://github.com/TonzN/Server-project/releases/tag/v0.2.3) · [System architecture](docs/architecture.md) · [Report a bug](https://github.com/TonzN/Server-project/issues)

![SuperApp demo showing friend requests, a server channel, live replies and the member list](docs/media/superapp.gif)

*Three test accounts planning a night hike. Captured in the desktop app against an isolated Server 4 instance.* [View a still image](docs/media/channels.png)

## Try it with a friend

1. Open **SuperApp-0.2.3.exe**. No installer or Python setup is needed. Choose **Create account** or **Log in**.
2. Choose **Friends → Add friend** and enter your friend's exact username. They can choose **Requests → Accept**.
3. Select **Message** to chat privately. Your friend can read the message when they come back online.
4. Use **Group chats** for a single shared conversation. For several topics, click **+** on the far left to create a server. Open **Members → Invite by username** to bring people in.

**New in 0.2.3** · Edit or delete your own messages in any conversation. Other participants see the change and a deleted message leaves a placeholder. Unread counts cover direct messages, groups, server channels and global chat. Enable desktop notifications in Settings. Version 0.2.1 and 0.2.2 users can choose **Update and restart** on launch.

**Test release.** The app connects to a shared development server. Use a test password you don't use elsewhere and keep sensitive information out of chats. Windows may warn about the unsigned executable. Version 0.2.0 requires a one-time manual upgrade. From 0.2.1 onward, the app checks GitHub at startup and asks before downloading updates.

## Find your way around

| Home | Invitations |
| --- | --- |
| [![Online friends and private messages](docs/media/friends.png)](docs/media/friends.png) | [![Incoming friend requests](docs/media/requests.png)](docs/media/requests.png) |
| Select **S4** for friends, direct messages, global chat and settings. | Accept or decline requests and invitations. Pending requests survive sign-out. |

| Channels | Members |
| --- | --- |
| [![A conversation in the routes channel](docs/media/channels.png)](docs/media/channels.png) | [![Server members and role controls](docs/media/members.png)](docs/media/members.png) |
| Select a server's initials to see its channels. Each channel keeps its own history. | Owners and admins can invite members. Owners can promote and demote admins. |

## How it works

The PyQt6 client talks to a Python WebSocket service over TLS. PostgreSQL stores friendships, invitations, memberships and messages. The service keeps active connections in memory. A **server** in the interface is a private community hosted by that service.

[**Read the system guide**](docs/architecture.md) for diagrams, the login sequence, a complete message trace, permission checks, database tables and the update process.

## Work on SuperApp

The default branch is `dev-build`. The current application lives in [client/](client/) and [server4/](server4/). The older `main` and `lab` branches remain available for reference.

To run the desktop client from a checkout, use Windows PowerShell and Python 3.10 or newer from the repository root.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r client/requirements.txt
.\.venv\Scripts\python.exe -m client
```

This connects to the shared development service. For local testing with synthetic data, see the [isolated test setup](server4/README.md).

| I want to… | Start here |
| --- | --- |
| Build, test or sign the Windows client | [Desktop guide](client/README.md) |
| Run the backend or integration suite | [Server 4 guide](server4/README.md) |
| Trace a WebSocket request | [Protocol](server4/docs/data-contracts.md) · [Social actions](server4/docs/phase4.md) |
| See what's still in progress | [Roadmap](ROADMAP.md) · [Backlog](TODO.md) · [CI runs](https://github.com/TonzN/Server-project/actions/workflows/server4.yml) |
| Follow the maintainer workflow in Norwegian | [Arbeidsflyt](ARBEIDSFLYT.md) · [Drift](server4/docs/drift.md) |
