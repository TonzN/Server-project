"""Exercise call controls without opening audio devices or connecting to a server."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from livekit import rtc
from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import QApplication, QFrame, QPushButton

from client.state import State
from client.voice import Call
from client.voice_settings import VoiceSettings, saved_devices
from client.window import Window


class VoiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_microphone(self) -> None:
        """Join silently, enable noise suppression, deafen and release devices."""
        call = Call(Mock(), Mock())
        with patch.object(rtc, "PlatformAudio") as audio, patch.object(rtc, "Room") as factory, \
                patch.object(rtc.LocalAudioTrack, "create_audio_track") as track:
            room = factory.return_value
            room.connect = AsyncMock()
            room.disconnect = AsyncMock()
            room.local_participant.publish_track = AsyncMock()
            publication = Mock(muted=False)
            remote = Mock(identity="remote", track_publications={"mic": publication})
            room.remote_participants = {"remote": remote}
            await call.command("join", dict(space=1, channel=2, url="wss://example.invalid", token="test"))
            self.assertTrue(call.connected and call.muted)
            source = audio.return_value.create_audio_source
            source.assert_not_called()
            call.speaking([remote])
            self.assertTrue(call.emit.call_args.args[1]["people"][1]["speaking"])
            await call.command("mic", {})
            self.assertFalse(call.muted)
            self.assertTrue(source.call_args.args[0].noise_suppression)
            await call.command("deafen", {})
            publication.set_subscribed.assert_called_with(False)
            track.return_value.mute.assert_called_once()
            await call.command("deafen", {})
            publication.set_subscribed.assert_called_with(True)
            self.assertTrue(call.muted)
            track.return_value.mute.side_effect = RuntimeError("Device disconnected")
            await call.command("leave", {})
            source.return_value.close.assert_called_once()
            room.disconnect.assert_awaited_once()
            audio.return_value.close.assert_called_once()
            call.leave.assert_called_once()

    async def test_failed_join(self) -> None:
        """Release the seat on device failure without returning the ticket to Qt."""
        call = Call(Mock(), Mock())
        with patch.object(rtc, "PlatformAudio", side_effect=RuntimeError):
            await call.command("join", dict(space=1, channel=2))
        call.leave.assert_called_once()
        call.emit.assert_called_once_with("voice_end", {"failed": True})

    async def test_devices(self) -> None:
        """Prefer a connected choice, else the Windows default over the communications device."""
        call = Call(Mock(), Mock())
        mic, headset, speakers = (Mock(id=x) for x in ("mic", "headset", "speakers"))
        for device in (mic, headset, speakers):
            device.name = device.id.title()
        defaults = {"input": "mic", "output": "speakers"}
        for chosen, expected in (({}, "speakers"), ({"output": "headset"}, "headset"),
                                 ({"output": "unplugged"}, "speakers")):
            with self.subTest(chosen=chosen), patch("client.voice.default_device", defaults.get):
                audio = call.audio = Mock()
                audio.recording_devices.return_value = [mic]
                audio.playout_devices.return_value = [headset, speakers]
                call.select_devices(chosen)
                audio.set_recording_device.assert_called_once_with("mic")
                audio.set_playout_device.assert_called_once_with(expected)
        await call.command("devices", {})
        call.emit.assert_called_once_with("voice_devices", {
            "input": [("mic", "Mic")], "output": [("headset", "Headset"), ("speakers", "Speakers")]})
        audio.close.assert_not_called()
        call.audio = None
        with patch.object(rtc, "PlatformAudio", side_effect=RuntimeError):
            await call.command("devices", {})
        call.emit.assert_called_with("voice_devices", {})
        call.leave.assert_not_called()


class VoiceViewTests(unittest.TestCase):
    def test_speaker_check(self) -> None:
        """Use the selected local output only and stop when the microphone opens."""
        self.app = QApplication.instance() or QApplication([])
        with TemporaryDirectory() as temp:
            settings = QSettings(str(Path(temp) / "voice.ini"), QSettings.Format.IniFormat)
            settings.setValue("voice/output", "usb")
            view = VoiceSettings(settings, Mock(), Mock())
            self.addCleanup(view.deleteLater)
            other, usb = Mock(), Mock()
            other.id.return_value = b"default"
            usb.id.return_value = b"usb"
            fmt = usb.preferredFormat.return_value
            fmt.channelCount.return_value = 2
            fmt.sampleRate.return_value = 48000
            with patch("client.voice_settings.QMediaDevices") as media, \
                    patch("client.voice_settings.QAudioSink") as sink, \
                    patch("client.voice_settings.QBuffer") as buffer:
                media.audioOutputs.return_value = [other]
                view.test_button.click()
                sink.assert_not_called()
                self.assertIn("unavailable", view.status.text())
                media.audioOutputs.return_value = [other, usb]
                view.test_button.click()
                sink.assert_called_once_with(usb, fmt, view)
                pcm = buffer.return_value.setData.call_args.args[0]
                self.assertEqual(len(pcm), 19200 * 2 * 2)
                self.assertTrue(any(pcm))
                sink.return_value.start.assert_called_once_with(buffer.return_value)
                view.set_call(dict(muted=False, deaf=False))
                sink.return_value.stop.assert_called_once()
                self.assertFalse(view.test_button.isEnabled())
                view.set_call(dict(muted=True, deaf=True))
                self.assertFalse(view.reconnect.isEnabled())

    def test_reconnect(self) -> None:
        """Wait for a clean leave and request a fresh join only for the same channel."""
        self.app = QApplication.instance() or QApplication([])
        for failed in (False, True):
            window = Window()
            self.addCleanup(window.deleteLater)
            window.worker = Mock()
            window.state = State("Test", spaces=[dict(id=1, kind="server", role="member", name="Demo",
                                channels=[dict(id=3, name="general")], members=[],
                                voice_channels=[dict(id=2, name="Lounge", people=[])])])
            window.call = dict(space=1, channel=2, muted=True, deaf=False, people=[])
            window.navigate("settings")
            window.voice_settings.reconnect.click()
            window.worker.audio.assert_called_with("leave")
            window.worker.submit.assert_not_called()
            window.receive("voice_end", dict(failed=failed))
            if failed:
                window.worker.submit.assert_not_called()
            else:
                window.worker.submit.assert_called_once_with("voice_join", {"channel": 2})

    def test_device_choice(self) -> None:
        """Save a choice, keep it while unplugged and allow a return to the default."""
        self.app = QApplication.instance() or QApplication([])
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        settings = QSettings(str(Path(temp.name) / "voice.ini"), QSettings.Format.IniFormat)
        changed = Mock()
        view = VoiceSettings(settings, changed)
        self.addCleanup(view.deleteLater)
        box = view.boxes["output"]
        self.assertEqual(box.currentText(), "Windows default")
        view.fill({"input": [("m", "Mic")], "output": [("h", "Headset"), ("s", "Speakers")]})
        box.setCurrentIndex(2)
        box.activated.emit(2)
        changed.assert_called_once()
        self.assertEqual(saved_devices(settings), {"input": "", "output": "s"})
        view.fill({"output": [("h", "Headset")]})
        self.assertEqual((box.currentText(), box.currentData()), ("Speakers (not connected)", "s"))
        box.activated.emit(0)
        self.assertEqual(saved_devices(settings)["output"], "")

    def test_navigation(self) -> None:
        """Switch between chat and the voice grid, then lose membership."""
        self.app = QApplication.instance() or QApplication([])
        window = Window()
        self.addCleanup(window.deleteLater)
        window.worker = Mock()
        window.state = State("Test", spaces=[dict(id=1, kind="server", role="member", name="Demo",
                            channels=[dict(id=3, name="general")], members=[],
                            voice_channels=[dict(id=2, name="Lounge", people=[])])])
        window.navigate("channel", channel=3)
        window.join_voice(2)
        window.worker.submit.assert_called_with("voice_join", {"channel": 2})
        window.receive("voice", dict(space=1, channel=2, muted=True, deaf=False,
                       people=[dict(name="Test", speaking=False, muted=True)]))
        self.app.processEvents()
        self.assertEqual(window.state.page, "voice")
        self.assertEqual(len(window.grid_view.findChildren(QFrame, "voiceTile")), 1)
        bar = window.centralWidget().findChild(QFrame, "callBar")
        controls = bar.findChildren(QPushButton, "voiceAction")
        self.assertEqual({b.accessibleName() for b in controls}, {"Leave voice", "Unmute", "Deafen"})
        self.assertTrue(all(not b.icon().isNull() for b in controls))
        self.assertIsNotNone(bar.findChild(QFrame, "myAccount"))
        window.navigate("global")
        window.mic.click()
        window.worker.audio.assert_called_once_with("mic")
        window.listen.click()
        window.worker.audio.assert_called_with("deafen")
        window.centralWidget().findChild(QPushButton, "callTitle").click()
        self.assertEqual(window.state.page, "voice")
        window.reply(dict(op="sync", data=dict(spaces=[], links=[], invites=[])))
        window.worker.audio.assert_called_with("leave")
        self.assertEqual(window.state.page, "friends")
