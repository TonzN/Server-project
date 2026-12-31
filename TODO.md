# SuperApp backlog

Open work only. Git history and the [blog](blog/) hold what is finished. Current status lives in [AGENTSNOTES.md](AGENTSNOTES.md). Nothing here authorizes a change. Architecture, protocol and schema changes need the owner's approval.

## Release 0.6.0

- [ ] Rebuild and install the control panel once by hand to get the **Panel** tab. Later updates build from there.
- [ ] Open phone sign-in, then registration after checking denial rates. Follow the [rollout steps](docs/mobile-login.md#work-split-and-rollout).
- [ ] Finish nord-chat.no: deploy the server, then the iPhone app, then sign in from a phone at https://nord-chat.no/app/. Client 0.6.0 connects to nord-chat.no. Keep vps-5510.onecom-cloud.one running for 0.5.0 clients and existing Home Screen icons.
- [ ] Build and publish the 0.6.0 client. Leave **Minimum** blank to keep it optional for 0.5.0.

## Test on real devices

- [ ] Add the Home Screen icon again and check scrolling, swiping, the top edge and the account bar on the iPhone.
- [ ] [Physical iPhone and iPad](ios/README.md#physical-device-checklist): install, keyboard, screen lock and return.
- [ ] [Signal DMs](docs/signal-dms.md) between two packaged clients on separate PCs. Compare safety numbers, then send, edit, delete, deliver offline and reconnect.
- [ ] Voice with two people on separate networks, real microphones and the packaged client. Let one of them use an iPhone and follow steps 7 and 8 of the [device checklist](ios/README.md#physical-device-checklist).
- [ ] Native Windows notifications with notifications enabled.

## Security and privacy

- [ ] Independent review of [Signal DMs](docs/signal-dms.md#known-limits): prekey rotation, one-time prekeys, recovery and first-contact trust.
- [ ] Review the libsignal AGPL-3.0 terms. Release 0.5.0 already contains the library.
- [ ] Independent review of phone sign-in: `Session.admit`, `mobile_allowed`, the registration limit, and that Nginx forwards `Origin` unchanged and overwrites `X-Real-IP`.
- [ ] Raise HSTS from one day (`max-age=86400`, live on both addresses since 2026-12-31) to one year once nord-chat.no has been stable for a few days and every DNS server gives the right address. It is set five times across `myapp` and `nord-chat` in Nginx. Needs the owner's approval.
- [ ] Decide on a minimum password length, and on changing and resetting passwords. Today any non-empty password works and a lost one cannot be replaced. Needs client text and a protocol change.
- [ ] Add a unique index on `lower(username)` after checking for existing duplicates. Needs a migration. Until then two simultaneous registrations can still differ only in case.
- [ ] Upgrade PyJWT to 2.15.1 or newer in the server environment. The known flaws concern key types that Server 4 does not use.
- [ ] Run Server 4 under its own account without sudo. Needs the owner's approval, since the panel and backups use the current account.
- [ ] Remove voice participants who reuse a ticket within 30 seconds of leaving or being removed. Needs a periodic check against LiveKit.
- [ ] Decide on multi-device Signal support. Until then DMs stay disabled on phones.
- [ ] Review existing message and profile storage, proxy logs, backups and key recovery.
- [ ] Schedule rotation of the Infisical reader credential and verify the replacement before revocation.
- [ ] Rotate the old shared database password and JWT key used by the stable Server 3 checkout.
- [ ] Plan Authenticode signing, and recovery and rotation of the release signing key.

## Operations

- [ ] Store backups off the host, with the recovery keys kept separately.
- [ ] Restore a real `server4_dev` archive in isolation and sign in against it. Only synthetic archives have been rehearsed.
- [ ] Load test 10, 50 and 100 clients against isolated PostgreSQL, with EXPLAIN for unread, history and sync. SQL time is unmeasured.
- [ ] Decide on performance steps 2–4, on hold since 2026-12-31. Steps 3 and 4 change the protocol, database or architecture.
- [ ] Agree on load targets, limits, monitoring and admin bootstrap before production use.
- [ ] Run the [phone tests](ios/README.md#test) in GitHub Actions. The workflow covers only the desktop and the server.

## Features and compatibility

- [ ] Prioritize ownership transfer, moderation, blocking and automatic desktop reconnect.
- [ ] Decide whether old DM rows should appear in the friend inbox. They stay in storage, unread by any client.
- [ ] Remove `message_group`. Every client from 0.5.0 uses `social.global_send`, so confirm the live minimum and get approval for the protocol change.
- [ ] Resolve naming collisions between accounts and groups in the older `messages` table. New accounts cannot be called `global`, but historical rows remain ambiguous.
