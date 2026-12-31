# SuperApp for iPhone and iPad

Open [SuperApp on iPhone or iPad](https://vps-5510.onecom-cloud.one/app/) in Safari and choose **Share → Add to Home Screen**. [Phone sign-in](../docs/mobile-login.md) needs no PC. It works once the operator opens it under **Users** in the control panel. Until then the app shows that phone sign-in is closed.

The isolated test setup supports registration, login, friends, invitations, global chat, group chats and server text channels. The client prefers structured global replies when advertised by sync.

**Direct messages are disabled.** Windows clients use a device-bound Signal identity. This preview cannot enroll a second device. The UI hides DM actions and the transport rejects private message operations locally. Never fall back to sending plaintext.

The server decides what phones may do. It refuses direct messages and unknown operations even if a modified client asks for them.

## Run an isolated preview

From the repository root, serve only the mobile folder on Windows.

```powershell
.\.venv\Scripts\python.exe -m http.server 8080 --bind 127.0.0.1 --directory ios
```

Open http://127.0.0.1:8080/ for a layout preview. A static server alone cannot handle login. For functional tests, use a local proxy that serves these assets and forwards /ws to a disposable Server 4 fixture. On localhost and 127.0.0.1 the client uses that same host. Other hosts use the shared WSS endpoint in [config.js](config.js). Check the endpoint before hosting anywhere else.

## Physical device checklist

The public site serves static runtime assets from `/var/www/superapp-ios/` at `/app/`. A server deployment does not update them, so publish changes to `ios/` under **Deployment → Review & deploy app** in the control panel. Keep tests and documentation outside the web root. Files are served with `no-cache` and there is no service worker, so an installed app gets a new version when it is closed and reopened. The sharp top on iOS 26 needs both the `default` status bar style and the `#status-edge` strip. iOS reads the status bar style only when the icon is added, so remove and add the Home Screen icon again after it changes. Use an isolated backend and disposable accounts for steps 2–4. Keep the connection policy in index.html aligned with the test host.

1. Open the site in Safari, select **Share** and **Add to Home Screen**, then launch from the icon.
2. Register two accounts. Test sign-out, login, friend requests and invitations to both kinds of spaces.
3. Send, edit and delete messages. Check the keyboard, landscape cutouts and send button on small screens.
4. Scroll messages, the server rail and the channel menu, also while messages arrive. Swipe between chat and menu.
5. Check that the top is sharp and the account bar touches the bottom edge, both before and after using the keyboard.
6. Switch apps, return to the chat and check for duplicate messages. Test microphone permissions and audio separately.
7. Call a Windows user from the Home Screen icon, on different networks. Check that you join muted, both hear each other after unmuting, and the volume is still fine once the microphone is on. Test **Deafen**, a headset, refusing the microphone and leaving.
8. During a call, lock the phone for 10 seconds and for 3 minutes, switch apps, switch between Wi-Fi and mobile data, and take a phone call. Note whether audio continues, and that the app shows the true microphone state when you return.

## What differs from Windows

- **One device at a time.** The server refuses a second login for the same account. Close SuperApp on the PC first.
- **No notifications while closed.** iOS stops the app in the background. It reconnects when you return. If the server has not noticed the drop yet, that can take about 40 seconds.
- **Voice** works like on Windows: join muted, then unmute. iOS asks for the microphone at the first unmute. The app keeps the screen on during a call, because locking the phone or switching apps can end it. If the connection drops, the app returns to the call within two minutes, always muted. Sometimes iOS wants a tap on **Tap to turn on sound**. The phone chooses speaker, earpiece or headset. There is no device picker.
- **Swipe right** on a page to return to the menu and left on the menu to reopen the last page. The panes follow the finger. Start away from the screen edge, which belongs to Safari's own back gesture.
- **Long press** a message to copy, edit or delete it. Emoji come from the iOS keyboard.
- **The password stays in memory** for up to 24 hours so the app can reconnect by itself. It is never written to storage. The desktop client discards it after login.

## Files

| File | Purpose |
| --- | --- |
| [config.js](config.js) | Uses the address the page was opened from. A new address needs `connect-src` in [index.html](index.html), Nginx and `mobile_extra_origins` on the server. A new LiveKit address needs `connect-src` too |
| [protocol.js](protocol.js) | Login, token renewal, heartbeat and requests. Counterpart of `client/transport.py` |
| [state.js](state.js) | Conversations and history. Counterpart of `client/state.py` |
| [voice.js](voice.js) | LiveKit audio. Counterpart of `client/voice.py` |
| [app.js](app.js), [dom.js](dom.js), [images.js](images.js), [style.css](style.css) | Interface |
| [vendor/](vendor/) | livekit-client 2.26.3 from npm, unmodified, [Apache-2.0](vendor/livekit-client.LICENSE) |

`VERSION` in protocol.js is the phone release. The server checks it against `minimum_mobile_version` in `server4/config.json`, separately from Windows.

## Test

```sh
node --test ios/test/ios.test.js
```

Use Node 22.7 or newer. The unit suite uses mock WebSockets and needs no dependencies.

For integration, start an empty [Server 4 integration fixture](../tests/test_integration.py) and run `node ios/test/loopback.mjs ws://127.0.0.1:PORT` with its temporary port. Open both phone switches in the fixture first (`operator_controls.mobile`). The script creates ada and bob, exercises friendship and chat operations and signs back in. Use a new fixture per run. Never forward that port to the live service.
