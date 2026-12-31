# Server 4 WebSocket access review

Scope: Server 4 on dev-build. This is a review of authorization rules and isolated regression coverage. The public service was not probed. The client and its version field are untrusted inputs. Update signing authenticates release metadata to the updater. It does not authenticate the process opening a socket.

## Automatic Windows release check

Active on the live service since release 0.5.0. A new installation keeps the version check alone until its first verified release whose minimum equals its version. The panel checks the public Ed25519 manifest, executable size and SHA-256 before transmitting the file marker over the operator connection. The private policy file retains approved versions at or above the minimum. Raising the minimum removes older entries. After enforcement begins, the floor cannot be lowered through the panel. A later optional release adds its marker alongside existing supported builds. An activation retry for the same release must match the active policy.

For each login, the packaged client reads its own executable. Both sides use a separate domain-prefixed SHA-256 file digest as the HMAC key. The bootstrap token is a fresh challenge per connection. The proof covers that challenge, action, declared version and username. Both the first credential submission and final setup need their own proof. The first failed login ends an enforced handshake. Old versions receive `update_required`. Unsupported or missing proofs receive `build_required`. Existing authenticated sessions continue until disconnect or expiry.

This is a compatibility barrier for unofficial ports. Anyone with the public file can reproduce the proof. It does not establish process integrity, hardware identity or a trustworthy user. Never grant privileges based on it. Keep signing private keys out of the client. For the limits of shared material in native apps see [RFC 8252 section 8.5](https://www.rfc-editor.org/rfc/rfc8252#section-8.5).

## Phones

A login with `client_type: "mobile"` skips the Windows file proof. It needs exactly one Origin, equal to `mobile_origin` or an entry in `mobile_extra_origins`, its own minimum version and the operator's switch. The type is fixed when the attempt starts. After login the server allows only heartbeat, renewal, global chat and the operations in `MOBILE_OPS`, never private messages, Signal or legacy actions. Any program can pose as a phone, so these limits apply regardless of what the client shows. See [phone sign-in](../../docs/mobile-login.md).

## Entry points

The two async dispatch maps must agree with `function_keys`. The receiver handles renewal separately. Before dispatch, the session checks revocation, credential validity and equality, then the login phase or the established socket and deadline. Each command still needs its own resource checks. A ban blocks final account setup. Operator commands stay behind SSH.

| Action | Authorization boundary |
| --- | --- |
| veus, create_user | Bootstrap credential, supported version, account/IP limits. `veus` spends one password check on unknown names too, so its timing does not reveal whether an account exists. `create_user` still does. Registration assigns basic privileges server-side and requires a password of at least four characters. Older accounts keep theirs. It refuses names that match an existing one apart from upper and lower case, reserved names such as `admin`, names starting with `[`, and characters that Unicode NFKC would change. |
| set_user | Verified name on this socket, password recheck, version, ban and duplicate-session checks. |
| renew_token, ping | Current session only. Rotation invalidates the previous credential. |
| get_id, get_permission_level | Current account only. |
| change_permission_level, kill_server | Legacy keys always deny, including for application admins. |
| join_group_chat, leave_group_chat, message_group | In-memory group membership and subscription. The desktop joins and leaves global chat with these. `message_group` remains for clients without `social.global_send` and has the same limit of 4000 characters. |
| social | Rechecks socket ownership and uses the authenticated account for database operations. See below. |

## Social operations

- sync, set_avatar and get_avatars use the session identity and visibility rules. get_icon requires membership.
- signal_publish pins the authenticated account's public bundle. signal_bundle checks friendship. New DM writes require both devices and a [Signal envelope](../../docs/signal-dms.md).
- request, accept, reject, cancel and unfriend use the account pair, request direction and current relationship.
- create assigns the owner. join and decline consume a personal invitation. leave excludes the owner.
- rename_space, set_icon, promote and demote require ownership. invite, revoke, remove, channel, rename_channel and voice_create require elevated membership, with target-role and space-type restrictions.
- history, send, mark_read, edit and delete require membership or an accepted friendship. Message changes also check authorship and conversation. global_history and global changes require a global subscription.
- voice_join requires current server membership and capacity. voice_leave releases only the socket's own reservation. Media uses a separate short-lived grant.

## Retired WebSocket actions

Server 4 rejects these seven keys as unknown actions, including for authenticated accounts. The remaining 12 configured actions and the separate renewal handler keep their existing behavior.

| Retired | Replacement |
| --- | --- |
| `join_room`, `leave_room`, `message_user`, `pull_user_chat_history_to_user` | Select a friend locally. Use social send and history with an accepted friendship. |
| `show_online_users` | Social sync returns presence for accepted friends and shared space members. The full directory stays in the private SSH panel. |
| `pull_all_chat_history`, `pull_chat_history` | Use global_history after subscribing to global chat. Use social history for channels and group chats. |

Existing records are unchanged. Old DM rows are not imported into the friend inbox. See [OWASP WebSocket guidance](https://cheatsheetseries.owasp.org/cheatsheets/WebSocket_Security_Cheat_Sheet.html).

The offline action matrix exercises rejection before dispatch. Integration tests use disposable PostgreSQL and loopback sockets. They cover cross-socket denial on social operations, denied writes and persisted state, plus existing positive flows. Neither suite proves that every payload or concurrent interleaving is safe.
