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
        "TrackUnmuted", "ActiveSpeakersChanged", "AudioPlaybackStatusChanged", "Reconnected"]) {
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
    if (!this.connected || this.deaf) return;
    const next = this.muted;
    try {
      await this.room.localParticipant.setMicrophoneEnabled(next);
      this.muted = !next;
      this.#snapshot();
    } catch (error) {
      // A refused permission prompt leaves the call listening, not disconnected.
      this.emit("voice_mic", { denied: error?.name === "NotAllowedError" });
    }
  }

  async toggleDeafen() {
    if (!this.connected) return;
    this.deaf = !this.deaf;
    if (this.deaf && !this.muted) {
      this.muted = true;
      await this.room.localParticipant.setMicrophoneEnabled(false).catch(() => {});
    }
    for (const person of this.room.remoteParticipants.values()) {
      for (const publication of person.trackPublications.values()) publication.setSubscribed(!this.deaf);
    }
    this.#snapshot();
  }

  unblock() {
    this.room?.startAudio().then(() => this.#snapshot()).catch(() => {});
  }

  // failed: the call dropped. released: the chat session is gone and took the seat with it.
  hangUp(failed = false, released = false) {
    const room = this.room;
    if (!room) return;
    this.room = null;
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
    try {
      this.lock = await navigator.wakeLock?.request("screen");
    } catch {
      this.lock = null;
    }
  }

  #snapshot() {
    if (!this.connected) return;
    const local = this.room.localParticipant;
    const people = [local, ...this.room.remoteParticipants.values()].map((person) => {
      const muted = person === local ? this.muted : !person.isMicrophoneEnabled;
      return { name: person.name || person.identity, muted, speaking: !muted && person.isSpeaking };
    });
    this.emit("voice", { space: this.space, channel: this.channel, people, muted: this.muted, deaf: this.deaf,
      blocked: !this.room.canPlaybackAudio });
  }
}
