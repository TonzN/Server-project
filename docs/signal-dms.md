# Signal direct messages · local preview

This preview protects new friend DMs and edits between updated Windows clients. Existing plaintext history stays readable and is labeled in the timeline. Global chat, channels, group chats and voice have separate security properties. No private Signal keys are stored in PostgreSQL. Account identifiers, contact relationships, message sizes, timestamps, edit and deletion activity remain visible to Server 4.

## First use

Sign in on one Windows profile per account. Both friends must have signed in once with the updated app before sending. Open the DM and select **Safety number**. Compare all 60 digits in person or by a separately trusted channel. Stop if they differ. First use trusts the directory until you make this comparison.

The private identity, peer pins, current sessions and cached message copies live under `%LOCALAPPDATA%\SuperApp\Signal` in account- and endpoint-specific SQLite files. Each value is protected using the Windows user's DPAPI. An unlocked client, another process with access to the same Windows account, or a compromised device can expose content. The app removes cached copies on observed deletion or replacement. Copies on offline devices, backups and unacknowledged sends may persist.

**There is no device reset, export or key recovery yet.** Losing the vault or switching Windows profiles can permanently block new DMs and access to the encrypted history. Reinstalling on the same profile should preserve the vault. Never delete it to troubleshoot login.

## Protocol and storage

1. `sync.signal_dm = 1` announces support. After login the worker publishes only public fields through `social.signal_publish`. The authenticated account owns exactly one immutable bundle. Repeating the same publication succeeds. A different key returns `device_changed`.
2. `social.signal_bundle` accepts a friend's username. The server checks the current friendship. The client pins the first bundle and rejects changes. The identity key signs the EC and Kyber prekeys. Session creation and message authentication run inside [libsignal-protocol](https://github.com/signalapp/libsignal/tree/v0.110.0/rust/protocol) through [PyO3](../client/native/src/lib.rs).
3. DM `send` and `edit` use `user` and `sealed` with an additional `id` on edits. The authenticated plaintext contains the sender, recipient, edited message ID or null, and body. The wire encoding is the Signal message type (2 or 3), a dot, then standard Base64. The server rejects plaintext writes and malformed envelopes. Only endpoints can authenticate the encrypted content. Per-message client limits are 4,000 characters and 44,000 wire characters.
4. Server 4 stores ciphertext in `posts.sealed` with an empty `body`. Earlier posts retain a null `sealed`. Deletes clear both fields while keeping the encrypted audit record. Unread counters and existing permissions work by post ID. No alternate plaintext send is attempted if encryption fails or an older server lacks support.
5. [The Windows vault](../client/secure_dm.py) commits the ratchet update and local copy together. History uses protected local copies to avoid consuming the same message key twice. Ciphertext that cannot be authenticated gets a placeholder. The UI does not advance read state through such messages.

## Build and isolated checks

Use 64-bit Windows, Python 3.10 or later in the project environment, Git, rustup, the MSVC C++ build tools and Windows SDK. From the repository root run

```powershell
rustup toolchain install 1.98.1 --profile minimal
.\.venv\Scripts\python.exe -m pip install -r client/requirements.txt
.\.venv\Scripts\python.exe -m client.build_signal
.\.venv\Scripts\python.exe -m unittest client.test_secure_dm client.test_auth.AuthTests.test_dm_safety -v
```

Install the client requirements with the same Python interpreter that runs the build. The script uses the compiler bundled in `protoc-wheel-0` via `protoc.PROTOC_EXE`. This works even when GitHub Actions places the launcher in a separate Scripts directory.

The build uses Cargo.lock and a pinned libsignal revision. The extension is generated locally as `client/superapp_signal.pyd` and bundled into the release. The updated operator panel builds it before client tests. The server needs no Rust runtime. Run the panel from the updated source or rebuild it first so the deployment archive includes `client/secure_dm.py`.

## Before deployment

- This integration has not had an independent security review. It uses signed reusable prekeys, with no one-time EC prekey inventory or scheduled rotation. Review prekey lifecycle, first-contact trust, lost-device recovery, long offline gaps, out-of-order delivery and deletion semantics before using sensitive data.
- Review the [upstream AGPL-3.0 license and unsupported third-party API notice](https://github.com/signalapp/libsignal/tree/v0.110.0) before distribution. This client uses Signal's library with SuperApp's own messaging service. It does not communicate with Signal accounts.
- Test two real Windows installations and the packaged executable with disposable accounts. Coordinate a mandatory update, since existing clients can still attempt plaintext submissions. The new backend rejects them. End existing legacy sessions during rollout.
- The owner must verify a backup and apply [migration 008](../server4/migrations/008_signal_dm.sql) and [grants](../tools/social_grants.sql) before installing the updated server. The migration is additive. An old server build does not enforce the encrypted-write requirement and must not serve as a silent fallback.
