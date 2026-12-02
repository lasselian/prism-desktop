import asyncio
from unittest import mock

import pytest
from PyQt6.QtMultimedia import QAudio, QMediaPlayer

from core.localization_manager import init_localization
from services import assist_controller as ac


class Sig:
    def __init__(self):
        self.slots = []

    def connect(self, fn):
        self.slots.append(fn)

    def disconnect(self, fn):
        if fn not in self.slots:
            raise TypeError("not connected")  # what Qt raises
        self.slots.remove(fn)


class FakeIO:
    def __init__(self):
        self.readyRead = Sig()
        self.buffer = b""

    def readAll(self):
        data, self.buffer = self.buffer, b""
        return data


class FakeSource:
    instances = []
    error_code = QAudio.Error.NoError

    def __init__(self, device, fmt):
        self.io = FakeIO()
        self.fmt = fmt
        self.stopped = self.deleted = False
        FakeSource.instances.append(self)

    def start(self):
        return self.io

    def error(self):
        return FakeSource.error_code

    def format(self):
        return self.fmt

    def stop(self):
        self.stopped = True

    def deleteLater(self):
        self.deleted = True


class FakeDevice:
    def __init__(self, ident=b"mic1", null=False):
        self._id, self._null = ident, null

    def id(self):
        return self._id

    def isNull(self):
        return self._null

    def description(self):
        return "Fake mic"

    def isFormatSupported(self, fmt):
        return True


class FakeDevices:
    inputs = []
    default = FakeDevice()

    @staticmethod
    def audioInputs():
        return FakeDevices.inputs

    @staticmethod
    def defaultAudioInput():
        return FakeDevices.default

    @staticmethod
    def audioOutputs():
        return []


class FakePlayer:
    instances = []
    MediaStatus = QMediaPlayer.MediaStatus

    def __init__(self):
        self.played = self.stopped = self.deleted = False
        self.mediaStatusChanged = Sig()
        self.errorOccurred = Sig()
        FakePlayer.instances.append(self)

    def setAudioOutput(self, out):
        self.out = out

    def setSourceDevice(self, dev):
        self.dev = dev

    def play(self):
        self.played = True

    def stop(self):
        self.stopped = True

    def deleteLater(self):
        self.deleted = True


class FakeOutput:
    def __init__(self, *a):
        pass

    def deleteLater(self):
        pass


class FakeWS:
    def __init__(self, events=()):
        self.events = list(events)
        self.sent = []
        self.ended = []
        self.runs = []
        self.hold = None

    @property
    def pipeline_args(self):
        return self.runs[-1] if self.runs else None

    async def run_assist_pipeline(self, **kwargs):
        self.runs.append(kwargs)
        for event in self.events:
            if event == "hold":
                await self.hold.wait()
                continue
            if isinstance(event, Exception):
                raise event
            yield event

    async def send_stt_audio(self, handler_id, chunk):
        self.sent.append((handler_id, chunk))

    async def end_stt_audio(self, handler_id):
        self.ended.append(handler_id)


def reply_events(speech="Lights on", conversation_id="c1", **extra):
    output = {"conversation_id": conversation_id, "response": {"speech": {"plain": {"speech": speech}}}, **extra}
    return [
        {"type": "run-start", "data": {}},
        {"type": "intent-start", "data": {}},
        {"type": "intent-end", "data": {"intent_output": output}},
        {"type": "run-end", "data": {}},
    ]


@pytest.fixture(autouse=True)
def fake_audio(monkeypatch, qapp):
    FakeSource.instances, FakeSource.error_code = [], QAudio.Error.NoError
    FakePlayer.instances = []
    FakeDevices.inputs, FakeDevices.default = [], FakeDevice()
    monkeypatch.setattr(ac, "QAudioSource", FakeSource)
    monkeypatch.setattr(ac, "QMediaDevices", FakeDevices)
    monkeypatch.setattr(ac, "QMediaPlayer", FakePlayer)
    monkeypatch.setattr(ac, "QAudioOutput", FakeOutput)
    init_localization("en")


def make(ws, config=None, client=None):
    controller = ac.AssistController(lambda: ws, client or mock.Mock(), lambda: config or {})
    log = {}
    for name in (
        "listening_started",
        "listening_stopped",
        "processing",
        "heard",
        "thinking",
        "reply_partial",
        "reply_ready",
        "notice",
        "error",
        "busy_changed",
        "speaking_changed",
        "input_level",
    ):
        log[name] = []
        getattr(controller, name).connect(
            lambda *a, _n=name: log[_n].append(None if not a else a[0] if len(a) == 1 else a)
        )
    controller.log = log
    return controller


async def settle(controller):
    task = controller._run_task
    if task:
        await asyncio.wait_for(task, 3)
    await asyncio.sleep(0.02)


def test_find_audio_device_matches_by_id():
    devices = [FakeDevice(b"a"), FakeDevice(b"b")]
    assert ac._find_audio_device(devices, "b") is devices[1]
    assert ac._find_audio_device(devices, "zzz") is None
    assert ac._find_audio_device(devices, "") is None


def test_pcm16_level_scales_loudness():
    import struct

    assert ac._pcm16_level(b"") == 0.0
    assert ac._pcm16_level(b"\x00\x00" * 100) == 0.0
    loud = struct.pack("<100h", *([20000, -20000] * 50))
    quiet = struct.pack("<100h", *([30, -30] * 50))
    assert ac._pcm16_level(loud) == 1.0
    assert 0.0 <= ac._pcm16_level(quiet) < 0.2
    assert ac._pcm16_level(loud + b"\x01") == 1.0  # odd trailing byte ignored


def test_speech_falls_back_to_ssml():
    assert ac._speech_from_response({"speech": {"plain": {"speech": "hi"}}}) == "hi"
    assert (
        ac._speech_from_response({"speech": {"ssml": {"speech": "<speak>Hello <b>there</b></speak>"}}}) == "Hello there"
    )
    assert ac._speech_from_response({}) == ""


async def test_submit_text_blank_is_ignored():
    controller = make(FakeWS())
    controller.submit_text("   ")
    assert controller.log["thinking"] == [] and controller._run_task is None


async def test_submit_text_without_websocket_reports_error():
    controller = make(None)
    controller.submit_text("hi")
    assert controller.log["error"] == ["Not connected to Home Assistant"] and not controller.busy


async def test_submit_text_runs_intent_pipeline_and_tracks_conversation():
    ws = FakeWS(reply_events("Lights on", "c1"))
    controller = make(ws)
    controller.submit_text("  turn on lights ")
    assert controller.busy
    await settle(controller)
    assert ws.pipeline_args == {"conversation_id": None, "text": "turn on lights", "end_stage": "intent"}
    assert controller.log["reply_ready"] == [("Lights on", False)]
    assert controller.conversation_id == "c1"
    assert controller.log["busy_changed"] == [True, False] and not controller.busy

    ws.events = reply_events("", None)
    controller.submit_text("again")
    await settle(controller)
    assert ws.pipeline_args["conversation_id"] == "c1"
    assert controller.log["reply_ready"][-1] == ("Done.", False) and controller.conversation_id == "c1"
    controller.reset_conversation()
    assert controller.conversation_id is None


async def test_agent_error_response_is_soft_error_with_ha_speech():
    events = reply_events("Sorry, I couldn't understand that")
    events[2]["data"]["intent_output"]["response"]["response_type"] = "error"
    controller = make(FakeWS(events))
    controller.submit_text("blah")
    await settle(controller)
    assert controller.log["reply_ready"] == [("Sorry, I couldn't understand that", True)]
    assert controller.log["error"] == []


async def test_agent_error_without_speech_gets_default_text():
    events = reply_events("")
    events[2]["data"]["intent_output"]["response"]["response_type"] = "error"
    controller = make(FakeWS(events))
    controller.submit_text("blah")
    await settle(controller)
    assert controller.log["reply_ready"] == [("Sorry, Home Assistant couldn't handle that.", True)]


async def test_second_request_rejected_while_busy():
    ws = FakeWS(["hold"] + reply_events())
    ws.hold = asyncio.Event()
    controller = make(ws)
    controller.submit_text("one")
    controller.submit_text("two")
    controller.start_voice()
    await asyncio.sleep(0.01)
    assert controller.log["notice"] == ["Still working on the last request…"] * 2
    assert len(ws.runs) == 1 and FakeSource.instances == []
    ws.hold.set()
    await settle(controller)


async def test_cancel_drops_late_reply_from_old_run():
    ws = FakeWS(["hold"] + reply_events("stale", "old"))
    ws.hold = asyncio.Event()
    controller = make(ws)
    controller.submit_text("slow")
    await asyncio.sleep(0.01)
    task = controller._run_task
    controller.cancel()
    controller.reset_conversation()
    ws.hold.set()
    await asyncio.sleep(0.05)
    assert task.cancelled()
    assert controller.log["reply_ready"] == [] and controller.conversation_id is None
    assert controller.log["busy_changed"] == [True, False]


async def test_streamed_deltas_emit_partial_reply_and_reset_per_message():
    events = [
        {"type": "intent-start", "data": {}},
        {"type": "intent-progress", "data": {"chat_log_delta": {"role": "assistant"}}},
        {"type": "intent-progress", "data": {"chat_log_delta": {"content": "Let me "}}},
        {"type": "intent-progress", "data": {"chat_log_delta": {"content": "check"}}},
        {
            "type": "intent-progress",
            "data": {
                "chat_log_delta": {
                    "role": "tool_result",
                    "tool_call_id": "1",
                    "tool_name": "GetLiveContext",
                    "result": {},
                }
            },
        },
        {"type": "intent-progress", "data": {"chat_log_delta": {"role": "assistant", "content": "It's"}}},
        {"type": "intent-progress", "data": {"chat_log_delta": {"content": " 21°C"}}},
        {"type": "intent-progress", "data": {"tts_start_streaming": True}},
        {"type": "intent-end", "data": {"intent_output": {"response": {"speech": {"plain": {"speech": "It's 21°C"}}}}}},
        {"type": "run-end", "data": {}},
    ]
    controller = make(FakeWS(events))
    controller.submit_text("temp?")
    await settle(controller)
    assert controller.log["reply_partial"] == ["Let me ", "Let me check", "It's", "It's 21°C"]
    assert controller.log["reply_ready"] == [("It's 21°C", False)]


async def test_run_end_without_result_reports_no_response():
    controller = make(FakeWS([{"type": "run-start", "data": {}}, {"type": "run-end", "data": {}}]))
    controller.submit_text("hi")
    await settle(controller)
    assert controller.log["error"] == ["Home Assistant ended the request without an answer."]


@pytest.mark.parametrize(
    "event,expected",
    [
        ({"type": "error", "data": {"code": "timeout", "message": ""}}, "Home Assistant took too long to answer."),
        ({"type": "error", "data": {"code": "intent-failed", "message": "Agent blew up"}}, "Agent blew up"),
        ({"type": "error", "data": {"code": "x"}}, "Assist request failed"),
    ],
)
async def test_pipeline_error_codes_map_to_messages(event, expected):
    controller = make(FakeWS([event]))
    controller.submit_text("hi")
    await settle(controller)
    assert controller.log["error"] == [expected]


@pytest.mark.parametrize(
    "exc,expected",
    [
        (RuntimeError("socket closed"), "socket closed"),
        (RuntimeError(), "Assist request failed"),
        (asyncio.TimeoutError(), "Home Assistant took too long to answer."),
    ],
)
async def test_pipeline_exception_is_reported(exc, expected):
    controller = make(FakeWS([exc]))
    controller.start_voice()
    await settle(controller)
    assert controller.log["error"] == [expected] and not controller._recording and not controller.busy


async def test_start_voice_without_websocket_or_microphone():
    controller = make(None)
    controller.start_voice()
    FakeDevices.default = FakeDevice(null=True)
    controller2 = make(FakeWS())
    controller2.start_voice()
    assert controller.log["error"] == ["Not connected to Home Assistant"]
    assert controller2.log["error"] == ["No microphone found"] and not controller2._recording


async def test_start_voice_microphone_open_failure_resets_state():
    FakeSource.error_code = QAudio.Error.OpenError
    controller = make(FakeWS())
    controller.start_voice()
    assert controller.log["error"][0].startswith("Could not access microphone: ")
    assert not controller._recording and controller._audio_source is None
    assert FakeSource.instances[0].deleted and controller._run_task is None and not controller.busy


async def test_start_voice_uses_configured_microphone():
    chosen = FakeDevice(b"usb")
    FakeDevices.inputs = [FakeDevice(b"other"), chosen]
    seen = []
    original = FakeSource.__init__
    FakeSource.__init__ = lambda self, device, fmt: (seen.append(device), original(self, device, fmt))[1]
    try:
        controller = make(FakeWS(), config={"assist": {"mic_device_id": "usb"}})
        controller.start_voice()
        controller.cancel()
    finally:
        FakeSource.__init__ = original
    assert seen == [chosen]


async def test_full_voice_session_streams_audio_and_emits_results():
    events = [
        {"type": "run-start", "data": {"runner_data": {"stt_binary_handler_id": 3}}},
        {"type": "stt-start", "data": {}},
        "hold",
        {"type": "stt-vad-end", "data": {}},
        {"type": "stt-end", "data": {"stt_output": {"text": "lights on"}}},
        {"type": "intent-start", "data": {}},
        {
            "type": "intent-end",
            "data": {
                "intent_output": {"conversation_id": "c9", "response": {"speech": {"plain": {"speech": "Done it"}}}}
            },
        },
        {"type": "run-end", "data": {}},
    ]
    ws = FakeWS(events)
    ws.hold = asyncio.Event()
    controller = make(ws)
    controller.start_voice()
    assert controller.log["listening_started"] == [None] and controller._recording and controller.busy
    source = FakeSource.instances[0]
    source.io.buffer = b"\x01\x02"
    source.io.readyRead.slots[0]()
    await asyncio.sleep(0.05)
    ws.hold.set()
    await settle(controller)
    assert ws.pipeline_args == {"conversation_id": None, "sample_rate": 16000, "end_stage": "tts"}
    assert ws.sent == [(3, b"\x01\x02")]
    assert controller.log["heard"] == ["lights on"] and controller.log["thinking"] == [None]
    assert controller.log["processing"] == [None]
    assert controller.log["reply_ready"] == [("Done it", False)] and controller.conversation_id == "c9"
    assert controller.log["listening_stopped"] == [None] and not controller._recording
    assert controller.log["input_level"][0] >= 0.0 and controller.log["input_level"][-1] == 0.0
    assert source.stopped and source.deleted and not controller.busy


async def test_no_speech_is_a_notice_not_an_error():
    ws = FakeWS(
        [
            {"type": "error", "data": {"code": "stt-no-text-recognized", "message": "No text recognized"}},
            {"type": "run-end"},
        ]
    )
    controller = make(ws)
    controller.start_voice()
    await settle(controller)
    assert controller.log["error"] == [] and controller.log["notice"] == ["Didn't catch that — try again."]
    assert not controller._recording and controller.log["listening_stopped"] == [None]


async def test_speak_replies_off_ends_voice_run_at_intent(monkeypatch):
    played = []

    async def play(self, url):
        played.append(url)

    monkeypatch.setattr(ac.AssistController, "_play_tts", play)
    ws = FakeWS([{"type": "tts-end", "data": {"tts_output": {"url": "/api/tts/x.mp3"}}}] + reply_events())
    controller = make(ws, config={"assist": {"speak_replies": False}})
    controller.start_voice()
    await settle(controller)
    assert ws.pipeline_args["end_stage"] == "intent" and played == []


async def test_tts_end_schedules_playback(monkeypatch):
    played = []

    async def play(self, url):
        played.append(url)

    monkeypatch.setattr(ac.AssistController, "_play_tts", play)
    ws = FakeWS([{"type": "tts-end", "data": {"tts_output": {"url": "/api/tts/x.mp3"}}}] + reply_events())
    controller = make(ws)
    controller.start_voice()
    await settle(controller)
    assert played == ["/api/tts/x.mp3"]


async def test_text_run_never_plays_tts(monkeypatch):
    played = []

    async def play(self, url):
        played.append(url)

    monkeypatch.setattr(ac.AssistController, "_play_tts", play)
    ws = FakeWS([{"type": "tts-end", "data": {"tts_output": {"url": "/x"}}}] + reply_events())
    controller = make(ws)
    controller.submit_text("hi")
    await settle(controller)
    assert played == []


async def test_continue_conversation_reopens_mic_after_voice_reply(qapp):
    ws = FakeWS(reply_events("Which room?", continue_conversation=True))
    controller = make(ws)
    controller.start_voice()
    controller._finish_listening()
    await settle(controller)
    ws.events = ["hold"]
    ws.hold = asyncio.Event()
    qapp.processEvents()
    await asyncio.sleep(0.02)
    assert controller._recording and len(ws.runs) == 2
    assert controller.log["listening_started"] == [None, None]
    controller.cancel()


async def test_continue_conversation_waits_for_speech_to_finish(qapp):
    ws = FakeWS(reply_events("Which room?", continue_conversation=True))
    controller = make(ws)
    controller.start_voice()
    controller._finish_listening()
    controller._speaking = True  # reply audio still playing
    await settle(controller)
    assert controller._follow_up_pending
    ws.events = ["hold"]
    ws.hold = asyncio.Event()
    controller._on_tts_finished()
    assert not controller._follow_up_pending
    qapp.processEvents()
    await asyncio.sleep(0.02)
    assert controller._recording and len(ws.runs) == 2
    controller.cancel()


async def test_continue_conversation_ignored_for_text_and_errors(qapp):
    controller = make(FakeWS(reply_events("Which room?", continue_conversation=True)))
    controller.submit_text("lights")
    await settle(controller)
    assert not controller._follow_up_pending
    events = reply_events("nope", continue_conversation=True)
    events[2]["data"]["intent_output"]["response"]["response_type"] = "error"
    controller2 = make(FakeWS(events))
    controller2.start_voice()
    await settle(controller2)
    assert not controller2._follow_up_pending


async def test_stop_speaking_cancels_follow_up():
    controller = make(FakeWS())
    controller._follow_up_pending = True
    controller._media_player = player = FakePlayer()
    controller._speaking = True
    controller.stop_speaking()
    assert not controller._follow_up_pending and player.stopped and not controller.speaking
    assert controller.log["speaking_changed"] == [False]


async def test_start_voice_barges_in_over_playing_reply():
    ws = FakeWS(["hold"])
    ws.hold = asyncio.Event()
    controller = make(ws)
    controller._media_player = player = FakePlayer()
    controller.start_voice()
    assert player.stopped and controller._media_player is None and controller._recording
    controller.cancel()


async def test_stop_voice_ends_stream_and_queues_sentinel():
    controller = make(FakeWS(["hold"]))
    controller._get_websocket().hold = asyncio.Event()
    controller.start_voice()
    controller.stop_voice()
    assert controller._audio_queue.get_nowait() is None
    assert controller.log["listening_stopped"] == [None] and controller.log["processing"] == [None]
    controller.stop_voice()
    assert controller.log["listening_stopped"] == [None]
    controller.cancel()


async def test_cancel_aborts_pipeline_and_playback():
    ws = FakeWS(["hold"])
    ws.hold = asyncio.Event()
    controller = make(ws)
    controller.start_voice()
    task = controller._run_task
    controller._media_player = player = FakePlayer()
    controller._follow_up_pending = True
    controller.cancel()
    await asyncio.sleep(0.02)
    assert task.cancelled() and controller._run_task is None and not controller.busy
    assert not controller._recording and player.stopped and controller._media_player is None
    assert not controller._follow_up_pending


async def test_play_tts_without_audio_does_nothing():
    client = mock.Mock()
    client.fetch_media = mock.AsyncMock(return_value=None)
    controller = make(FakeWS(), client=client)
    await controller._play_tts("/api/tts/x")
    client.fetch_media.assert_awaited_once_with("/api/tts/x", kind="TTS audio")
    assert FakePlayer.instances == [] and not controller.speaking


async def test_play_tts_replaces_previous_player_and_reports_speaking():
    client = mock.Mock()
    client.fetch_media = mock.AsyncMock(return_value=b"mp3data")
    controller = make(FakeWS(), client=client)
    await controller._play_tts("/u1")
    first = FakePlayer.instances[0]
    assert first.played and controller._tts_buffer.data() == b"mp3data" and controller.speaking
    await controller._play_tts("/u2")
    assert first.stopped and first.deleted and len(FakePlayer.instances) == 2
    second = FakePlayer.instances[1]
    second.mediaStatusChanged.slots[0](QMediaPlayer.MediaStatus.EndOfMedia)
    assert not controller.speaking
    controller._stop_tts_playback()
    assert controller._media_player is None and controller._tts_buffer is None


async def test_stream_audio_sends_chunks_until_sentinel_then_ends():
    ws = FakeWS()
    controller = make(ws)
    controller._audio_queue = asyncio.Queue()
    for item in (b"a", b"b", None):
        controller._audio_queue.put_nowait(item)
    await controller._stream_audio(ws, 7)
    assert ws.sent == [(7, b"a"), (7, b"b")] and ws.ended == [7]
