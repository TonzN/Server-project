"""LiveKit audio session owned by the existing asyncio worker, never by Qt."""
import asyncio
from collections.abc import Callable
from contextlib import suppress

from client.voice_settings import default_device


class Call:
    def __init__(self, emit: Callable, leave: Callable) -> None:
        """Keep credentials in the worker and open the microphone only on demand."""
        self.emit = emit
        self.leave = leave
        self.lock = asyncio.Lock()
        self.room = self.audio = self.source = self.track = None
        self.channel = self.space = None
        self.speakers = set()
        self.muted = True
        self.deaf = False
        self.connected = False
        self.tasks = set()

    def schedule(self, action: str, data: dict | None = None) -> None:
        """Serialize device actions without blocking the chat heartbeat."""
        task = asyncio.create_task(self.command(action, data or {}))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def command(self, action: str, data: dict) -> None:
        """Fail closed on media errors and release the server reservation."""
        async with self.lock:
            if action == "devices":
                self.list_devices()
                return
            try:
                if action == "join":
                    self.space, self.channel = data["space"], data["channel"]
                    await asyncio.wait_for(self.connect(data), 14)
                elif action in ("leave", "lost"):
                    if action == "lost" and data.get("room") is not self.room:
                        return
                    await self.close()
                    self.leave()
                    self.emit("voice_end", {"failed": action == "lost"})
                    return
                elif self.connected and action == "mic" and not self.deaf:
                    await asyncio.wait_for(self.microphone(), 6)
                elif self.connected and action == "deafen":
                    self.deaf = not self.deaf
                    if self.deaf and not self.muted:
                        await self.microphone()
                    for person in self.room.remote_participants.values():
                        for publication in person.track_publications.values():
                            publication.set_subscribed(not self.deaf)
                self.snapshot()
            except Exception:
                await self.close()
                self.leave()
                self.emit("voice_end", {"failed": True})

    def list_devices(self) -> None:
        """Report connected devices to settings without disturbing a call."""
        from livekit import rtc

        audio, found = self.audio, {}
        try:
            audio = audio or rtc.PlatformAudio()
            found = {"input": [(d.id, d.name) for d in audio.recording_devices()],
                     "output": [(d.id, d.name) for d in audio.playout_devices()]}
        except Exception:
            pass  # Settings keep showing the saved choice and the Windows default.
        finally:
            if audio and audio is not self.audio:
                audio.close()
        self.emit("voice_devices", found)

    def select_devices(self, chosen: dict) -> None:
        """Use the saved device if connected, otherwise the Windows default."""
        for kind, devices, select in (
                ("input", self.audio.recording_devices(), self.audio.set_recording_device),
                ("output", self.audio.playout_devices(), self.audio.set_playout_device)):
            known = {device.id for device in devices}
            target = next((x for x in (chosen.get(kind), default_device(kind)) if x in known), None)
            if target:
                select(target)

    async def connect(self, data: dict) -> None:
        """Select devices before connecting, because LiveKit cannot switch them during playback."""
        from livekit import rtc

        self.audio = rtc.PlatformAudio()
        self.select_devices(data.get("devices", {}))
        room = self.room = rtc.Room()
        self.muted, self.deaf = True, False
        for event in ("participant_connected", "participant_disconnected", "track_unpublished",
                      "track_muted", "track_unmuted", "track_subscribed", "reconnected"):
            room.on(event, self.snapshot)
        room.on("active_speakers_changed", self.speaking)
        room.on("track_published", self.published)
        room.on("disconnected", lambda *_: self.schedule("lost", {"room": room}))
        await room.connect(data["url"], data["token"], rtc.RoomOptions(connect_timeout=10))
        self.connected = True

    def published(self, publication: object, participant: object) -> None:
        """Respect deafen for microphones published after joining."""
        if self.deaf:
            publication.set_subscribed(False)
        self.snapshot()

    def speaking(self, participants: list) -> None:
        """Send active speaker changes without sending audio to Qt."""
        self.speakers = {person.identity for person in participants}
        self.snapshot()

    async def microphone(self) -> None:
        """Publish only the microphone using native WebRTC noise suppression and AEC."""
        from livekit import rtc

        if not self.muted:
            self.track.mute()
            self.muted = True
            return
        if self.track:
            self.track.unmute()
        else:
            options = rtc.PlatformAudioOptions(noise_suppression=True, echo_cancellation=True)
            self.source = self.audio.create_audio_source(options)
            self.track = rtc.LocalAudioTrack.create_audio_track("microphone", self.source)
            await self.room.local_participant.publish_track(
                self.track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE))
        self.muted = False

    def snapshot(self, *_: object) -> None:
        """Expose display names and voice state only while connected."""
        if not self.connected:
            return
        people = []
        for person in [self.room.local_participant, *self.room.remote_participants.values()]:
            muted = self.muted if person is self.room.local_participant else not any(
                not track.muted for track in person.track_publications.values())
            people.append(dict(name=person.name, muted=muted,
                               speaking=not muted and person.identity in self.speakers))
        self.emit("voice", dict(space=self.space, channel=self.channel, people=people,
                                muted=self.muted, deaf=self.deaf))

    async def close(self) -> None:
        """Stop local capture before waiting for network teardown."""
        room, self.room = self.room, None
        self.connected = False
        self.speakers.clear()
        track, self.track = self.track, None
        source, self.source = self.source, None
        audio, self.audio = self.audio, None
        if track:
            with suppress(Exception):
                track.mute()
        if source:
            with suppress(Exception):
                source.close()
        try:
            if room:
                with suppress(Exception):
                    await asyncio.wait_for(room.disconnect(), 4)
        finally:
            if audio:
                with suppress(Exception):
                    audio.close()

    async def shutdown(self) -> None:
        """Tie media lifetime to the authenticated WebSocket."""
        for task in list(self.tasks):
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        await self.close()
