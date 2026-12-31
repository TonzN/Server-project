// LiveKit audio for one voice channel. Mirrors client/voice.py.

let loading;

// The SDK is large, so load it only for people who can see a voice channel.
export function loadSdk() {
  loading ??= new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = "vendor/livekit-client.umd.js";
    script.onload = () => resolve(window.LivekitClient);
    script.onerror = () => {
      loading = null;
      script.remove();
      reject(new Error("sdk"));
    };
    document.head.append(script);
  });
  return loading;
}

export class Call {
  // emit(event, info): voice, voice_end. leave() releases the server's reservation.
  constructor(emit, leave) {
    this.emit = emit;
    this.leave = leave;
    this.sinks = document.createElement("div");
    this.sinks.hidden = true;
    document.body.append(this.sinks);
  }

  // Call inside the tap: iOS only unlocks audio playback during a user gesture.
  prepare() {
    const sdk = window.LivekitClient;
    if (!sdk || this.room) return;
    this.room = new sdk.Room({ audioCaptureDefaults: {
      echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
    this.room.startAudio().catch(() => {});
  }

  async join(data) {
    try {
      await loadSdk();
      this.prepare();
      const room = this.room;
      const { RoomEvent } = window.LivekitClient;
      this.space = data.space;
      this.channel = data.channel;
      this.muted = true;
      this.deaf = false;
      const update = () => this.#snapshot();
      for (const event of ["ParticipantConnected", "ParticipantDisconnected", "TrackUnpublished", "TrackMuted",
        "TrackUnmuted", "ActiveSpeakersChanged", "AudioPlaybackStatusChanged", "Reconnecting", "SignalReconnecting", "Reconnected"]) {
        room.on(RoomEvent[event], update);
      }
      room.on(RoomEvent.TrackPublished, (publication) => {
        if (this.deaf) publication.setSubscribed(false);
        update();
      });
      room.on(RoomEvent.TrackSubscribed, (track) => {
        if (track.kind === "audio") this.sinks.append(track.attach());
        update();
      });
      room.on(RoomEvent.TrackUnsubscribed, (track) => track.detach().forEach((element) => element.remove()));
      room.on(RoomEvent.Disconnected, () => {
        if (this.room === room) this.hangUp(true);
      });
      await room.connect(data.url, data.token);
      if (this.room !== room) return;
      this.connected = true;
      this.#awake();
      this.#snapshot();
    } catch {
      this.hangUp(true);
    }
  }

  async toggleMic() {
    if (!this.connected || (this.deaf && this.muted) || this.pendingMic) return;
    const room = this.room;
    this.pendingMic = room;
    const next = this.muted;
    try {
      await room.localParticipant.setMicrophoneEnabled(next);
      if (next && (this.room !== room || this.deaf || this.cancelMic)) {
        await this.stopMic(room);
      } else if (this.room === room) this.muted = !next;
      if (this.room !== room) return;
      this.#snapshot();
    } catch (error) {
      if (this.room !== room) return;
      if (!next) return this.hangUp(true);
      // A refused permission prompt leaves the call listening, not disconnected.
      this.emit("voice_mic", { denied: error?.name === "NotAllowedError" });
    } finally {
      if (this.pendingMic === room) {
        this.pendingMic = null;
        this.cancelMic = false;
      }
    }
  }

  async stopMic(room) {
    try {
      await room.localParticipant.setMicrophoneEnabled(false);
    } catch {
      if (this.room === room) this.hangUp(true);
      else await room.disconnect().catch(() => {});
    }
  }

  async toggleDeafen() {
    if (!this.connected) return;
    const room = this.room;
    this.deaf = !this.deaf;
    if (this.deaf && this.pendingMic) this.cancelMic = true;
    if (this.deaf && !this.muted && !this.pendingMic) {
      await this.toggleMic();
      if (this.room !== room) return;
    }
    for (const person of this.room.remoteParticipants.values()) {
      for (const publication of person.trackPublications.values()) publication.setSubscribed(!this.deaf);
    }
    this.#snapshot();
  }

  unblock() {
    this.room?.startAudio().then(() => this.#snapshot()).catch(() => {});
  }

  // Back on screen: iOS has released the screen lock and may have paused the sound.
  wake() {
    if (!this.connected) return;
    this.#awake();
    this.unblock();
  }

  // failed: the call dropped. released: the chat session is gone and took the seat with it.
  hangUp(failed = false, released = false) {
    const room = this.room;
    if (!room) return;
    this.room = null;
    this.pendingMic = null;
    this.cancelMic = false;
    this.connected = false;
    this.lock?.release().catch(() => {});
    this.lock = null;
    room.disconnect().catch(() => {});
    this.sinks.replaceChildren();
    if (!released) this.leave();
    this.emit("voice_end", { failed });
  }

  // Locking the phone ends the call, so keep the screen on where iOS allows it.
  async #awake() {
    const room = this.room;
    if (this.lock && !this.lock.released) return;
    try {
      const lock = await navigator.wakeLock?.request("screen");
      if (room !== this.room) await lock?.release();
      else this.lock = lock;
    } catch {
      if (room === this.room) this.lock = null;
    }
  }

  #snapshot() {
    if (!this.connected) return;
    const local = this.room.localParticipant;
    // The SDK mutes a microphone it could not reopen, for example after a phone call.
    if (!this.muted && !this.pendingMic && local.isMicrophoneEnabled === false) this.muted = true;
    const people = [local, ...this.room.remoteParticipants.values()].map((person) => {
      const muted = person === local ? this.muted : !person.isMicrophoneEnabled;
      return { name: person.name || person.identity, muted, speaking: !muted && person.isSpeaking };
    });
    this.emit("voice", { space: this.space, channel: this.channel, people, muted: this.muted, deaf: this.deaf,
      blocked: !this.room.canPlaybackAudio, reconnecting: this.room.state !== "connected" });
  }
}
