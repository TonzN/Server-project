"""Choose microphone and speakers. Windows resolves the defaults, LiveKit lists the devices."""
import ctypes
from array import array
from collections.abc import Callable
from functools import partial
from math import pi, sin
import sys

from PyQt6.QtCore import QBuffer, QIODevice, QSettings, QTimer
from PyQt6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices
from PyQt6.QtWidgets import QComboBox, QHBoxLayout, QVBoxLayout, QWidget

from client.widgets import button, label, panel

KINDS = (("input", "Input device"), ("output", "Output device"))
DEFAULT = "Windows default"


def test_tone(rate: int, channels: int) -> bytes:
    """Generate a quiet 400 ms speaker check with smooth edges."""
    frames = rate * 2 // 5
    samples = array("h")
    for i in range(frames):
        gain = min(1, min(i, frames - 1 - i) * 50 / rate)
        value = int(4000 * gain * sin(2 * pi * 523 * i / rate))
        samples.extend([value] * channels)
    return samples.tobytes()


def default_device(kind: str) -> str:
    """Return the endpoint ID Windows uses for ordinary sound, or nothing if unavailable.

    WebRTC would otherwise pick the default communications device, which can be a
    headset or virtual output that nobody is listening to.
    """
    if sys.platform != "win32":
        return ""
    winmm = ctypes.WinDLL("winmm")
    message = winmm.waveInMessage if kind == "input" else winmm.waveOutMessage
    message.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
    message.restype = ctypes.c_uint
    index, flags, size = ctypes.c_uint32(), ctypes.c_uint32(), ctypes.c_size_t()
    # DRVM_MAPPER_PREFERRED_GET on WAVE_MAPPER, then DRV_QUERYFUNCTIONINSTANCEIDSIZE and ...ID.
    if (message(0xFFFFFFFF, 0x2015, ctypes.addressof(index), ctypes.addressof(flags))
            or index.value == 0xFFFFFFFF
            or message(index.value, 0x0812, ctypes.addressof(size), None) or not size.value):
        return ""
    name = ctypes.create_unicode_buffer(size.value // ctypes.sizeof(ctypes.c_wchar) + 1)
    return "" if message(index.value, 0x0811, ctypes.addressof(name), size.value) else name.value


def saved_devices(settings: QSettings) -> dict[str, str]:
    """Read the chosen endpoint IDs. An empty ID follows the Windows default."""
    return {kind: settings.value(f"voice/{kind}", "", type=str) for kind, _ in KINDS}


class VoiceSettings(QWidget):
    """Show the saved choice at once and fill in connected devices when they arrive."""

    def __init__(self, settings: QSettings, changed: Callable, reconnect: Callable | None = None) -> None:
        super().__init__()
        self.settings, self.changed = settings, changed
        self.boxes = {}
        frame, rows = panel("card", padding=14)
        rows.addWidget(label("Voice settings", "brand"))
        for kind, title in KINDS:
            rows.addWidget(label(title, "section"))
            box = self.boxes[kind] = QComboBox()
            box.setAccessibleName(title)
            box.activated.connect(partial(self.choose, kind))
            rows.addWidget(box)
        self.sink = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.finish_test)
        actions = QHBoxLayout()
        self.test_button = button("Test speakers", self.play_test)
        actions.addWidget(self.test_button)
        self.reconnect = button("Reconnect muted", reconnect or (lambda: None))
        self.reconnect.setVisible(reconnect is not None)
        actions.addWidget(self.reconnect)
        actions.addStretch()
        rows.addLayout(actions)
        self.hint = label("", "muted")
        rows.addWidget(self.hint)
        self.status = label("", "muted")
        rows.addWidget(self.status)
        self.set_call(None)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(frame)
        self.fill({})

    def set_call(self, call: dict | None) -> None:
        """Keep speaker tests out of open microphones and respect deafen."""
        self.can_test = not call or call["muted"]
        if not self.can_test and self.sink:
            self.finish_test()
        self.test_button.setEnabled(self.can_test and self.sink is None)
        self.reconnect.setEnabled(bool(call and not call["deaf"]))
        hint = "Changes apply the next time you join a voice channel."
        if call:
            hint = "Reconnect to apply changes. You will briefly leave and rejoin muted."
            if call["deaf"]:
                hint = "Select Listen before reconnecting to apply changes."
            elif not call["muted"]:
                hint += " Mute your mic to test speakers."
        self.hint.setWordWrap(True)
        self.hint.setText(hint)

    def play_test(self) -> None:
        """Play only through the selected local endpoint, never through LiveKit."""
        if self.sink or not self.can_test:
            return
        ident = self.boxes["output"].currentData()
        device = next((d for d in QMediaDevices.audioOutputs()
                       if (bytes(d.id()) == ident.encode() if ident else d.isDefault())), None)
        if device is None:
            self.status.setText("Output unavailable. Choose a connected device.")
            return
        fmt = device.preferredFormat()
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        if not device.isFormatSupported(fmt):
            self.status.setText("This output does not support the test format.")
            return
        self.sink = QAudioSink(device, fmt, self)
        self.buffer = QBuffer(self.sink)
        self.buffer.setData(test_tone(fmt.sampleRate(), fmt.channelCount()))
        self.buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        self.test_button.setEnabled(False)
        self.status.setText("Playing a local test tone…")
        self.sink.start(self.buffer)
        self.timer.start(1000)

    def finish_test(self) -> None:
        """Release the local speaker independently of the call."""
        self.timer.stop()
        if self.sink:
            failed = self.sink.error().name not in ("NoError", "UnderrunError")
            self.sink.stop()
            self.sink.deleteLater()
            self.sink = None
            self.status.setText("Could not play the test tone." if failed else "")
        self.test_button.setEnabled(self.can_test)

    def fill(self, devices: dict) -> None:
        """List devices and keep a saved one that is currently disconnected."""
        for kind, box in self.boxes.items():
            if box.view().isVisible():
                continue
            saved = self.settings.value(f"voice/{kind}", "", type=str)
            found = devices.get(kind, [])
            box.clear()
            box.addItem(DEFAULT, "")
            for ident, name in found:
                box.addItem(name, ident)
            if saved and box.findData(saved) < 0:
                name = self.settings.value(f"voice/{kind}_name", "Saved device", type=str)
                box.addItem(name + (" (not connected)" if found else ""), saved)
            box.setCurrentIndex(max(0, box.findData(saved)))

    def choose(self, kind: str, index: int) -> None:
        """Remember the stable endpoint ID and its display name."""
        self.finish_test()
        self.status.clear()
        box = self.boxes[kind]
        self.settings.setValue(f"voice/{kind}", box.itemData(index))
        self.settings.setValue(f"voice/{kind}_name", box.itemText(index).removesuffix(" (not connected)"))
        self.changed()
