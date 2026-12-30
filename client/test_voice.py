"""Exercise call controls without opening audio devices or connecting to a server."""
import os
import unittest
from unittest.mock import AsyncMock, Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from livekit import rtc
from PyQt6.QtWidgets import QApplication, QFrame, QPushButton

from client.state import State
from client.voice import Call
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


class VoiceViewTests(unittest.TestCase):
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
