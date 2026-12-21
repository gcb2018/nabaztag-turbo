"""The rabbit's program against a pretend Pynab, sound card and OpenAI."""

import asyncio
import base64
import json
import os
import sys
from pathlib import Path

import pytest
from aiohttp import WSServerHandshakeError
from test_turbo import SECOND, rabbit  # noqa: F401

from turbo import server
from turbo.settings import body_token

BODY = Path(__file__).parent.parent / "rabbit" / "turbo_body.py"


class Nabd:
    def __init__(self):
        self.got, self.writer, self.lent, self.too_early = [], None, False, []
        self.asleep = False
        self.last_id = None  # the real one repeats an old request_id when a packet has none

    async def handle(self, reader, writer):
        self.writer = writer
        while line := await reader.readline():
            packet = json.loads(line)
            self.got.append(packet)
            if packet["type"] == "wakeup":
                self.asleep = False
                writer.write(b'{"type": "state", "state": "idle"}\r\n')
            elif packet["type"] == "mode" and packet["mode"] == "interactive" and self.asleep:
                continue  # a sleeping Pynab keeps it waiting
            elif packet["type"] == "mode":
                self.lent = packet["mode"] == "interactive"
                if self.lent:  # the real one needs a moment too
                    await asyncio.sleep(0.02)
                self.last_id = packet.get("request_id") or self.last_id
                writer.write((json.dumps({"type": "response", "request_id": self.last_id,
                                          "status": "ok"}) + "\r\n").encode())
            elif packet["type"] == "command" and packet.get("request_id") == "beep":
                await asyncio.sleep(0.05)  # Pynab plays the sound, then answers
                writer.write(b'{"type": "response", "status": "ok", "request_id": "beep"}\r\n')
            elif not self.lent:
                self.too_early.append(packet)

    async def button(self, event):
        self.writer.write((json.dumps({"type": "button_event", "event": event}) + "\r\n").encode())
        await self.writer.drain()


async def eventually(check):
    async with asyncio.timeout(8):
        while not check():
            await asyncio.sleep(0.01)


def modes(packets):
    return [p["mode"] for p in packets if p["type"] == "mode"]


def colors(packets):
    out = []
    for p in packets:
        if p["type"] == "command" and "choreography" in p["sequence"][0]:
            data = base64.b64decode(p["sequence"][0]["choreography"].split("base64,")[1])
            out.append("#" + data[6:9].hex())
    return out


@pytest.fixture
async def body(rabbit, tmp_path):  # noqa: F811
    client, fake = rabbit
    tools = tmp_path / "tools"
    tools.mkdir()
    # arecord gives half a second at once and then waits; aplay keeps what it was given.
    (tools / "arecord").write_text(f"#!{sys.executable}\nimport os,signal\nos.write(1, bytes([9, 0, 1, 0]) * 12000)\n"
                                   f"open({str(tmp_path / 'recorded')!r}, 'a').write('x')\nsignal.pause()\n")
    (tools / "aplay").write_text(f"#!/bin/sh\nexec cat >> {tmp_path}/played\n")
    for t in tools.iterdir():
        t.chmod(0o755)
    nabd = Nabd()
    listener = await asyncio.start_server(nabd.handle, "127.0.0.1", 0)
    settings = tmp_path / "body.json"
    mixer = tmp_path / "mixer.conf"
    mixer.write_text("debug=false\nmicrophone-enabled=true\ninput1-base=3\ncapture-base=90\n")
    settings.write_text(json.dumps({"url": f"ws://127.0.0.1:{client.port}/body",
                                    "token": body_token(client.app[server.FOLDER])}))
    process = await asyncio.create_subprocess_exec(
        sys.executable, str(BODY), str(settings), stderr=asyncio.subprocess.PIPE,
        env={**os.environ, "PATH": f"{tools}:{os.environ['PATH']}",
             "NABD_PORT_NUMBER": str(listener.sockets[0].getsockname()[1]),
             "TURBO_MIXER_CONF": str(mixer), "TURBO_MIXERD_PID": str(tmp_path / "no-pid")})
    text = ""
    while "connected to the brain" not in text or "connected to Pynab" not in text:
        text += (await asyncio.wait_for(process.stderr.readline(), 8)).decode()
    await eventually(lambda: modes(nabd.got) == ["idle"])
    nabd.recorded, played = tmp_path / "recorded", tmp_path / "played"
    nabd.recorded.touch()
    played.touch()
    nabd.client, nabd.mixer = client, mixer
    yield nabd, fake, played
    assert not nabd.too_early
    process.kill()
    await process.wait()
    if nabd.writer:
        nabd.writer.close()
    listener.close()


async def say_something(nabd):
    greens, recordings = colors(nabd.got).count("#00e07a"), nabd.recorded.stat().st_size
    await nabd.button("down")
    await eventually(lambda: colors(nabd.got).count("#00e07a") > greens and nabd.recorded.stat().st_size > recordings)
    await nabd.button("up")


async def test_hold_talk_and_hear_the_answer(body):
    nabd, fake, played = body
    await say_something(nabd)
    await eventually(lambda: modes(nabd.got) == ["idle", "interactive", "idle"])
    assert played.read_bytes() == SECOND
    assert fake.types().count("response.create") == 1
    heard = b"".join(base64.b64decode(e["audio"]) for e in fake.got if e["type"] == "input_audio_buffer.append")
    assert len(heard) == 17999 * 2  # half a second at 16 kHz, sent on at 24 kHz (a steady value is filtered as drift)


async def test_two_questions_in_one_chat(body):
    nabd, fake, played = body
    for n in (1, 2):
        await say_something(nabd)
        await eventually(lambda: modes(nabd.got) == ["idle"] + ["interactive", "idle"] * n)  # noqa: B023
    assert played.read_bytes() == SECOND * 2
    assert fake.types().count("session.update") == 1


async def test_the_button_interrupts(body):
    nabd, fake, played = body
    fake.finish = False
    await say_something(nabd)
    await eventually(lambda: played.stat().st_size == len(SECOND))
    fake.finish = True
    await say_something(nabd)
    await eventually(lambda: modes(nabd.got) == ["idle", "interactive", "idle"])
    assert "response.cancel" in fake.types()
    assert fake.types().count("response.create") == 2


async def test_an_error_gives_the_rabbit_back_to_pynab(body):
    nabd, fake, _ = body
    fake.refuse = True
    await nabd.button("down")  # the brain already refuses while the button is held
    await eventually(lambda: "#3355ff" in colors(nabd.got))  # sad
    await nabd.button("up")
    await eventually(lambda: modes(nabd.got)[-1] == "idle")
    assert "response.create" not in fake.types()


async def test_only_the_rabbit_with_its_token_gets_in(rabbit):  # noqa: F811
    client, _ = rabbit
    for headers in ({}, {"Authorization": "Bearer nope"}, client.origin):
        with pytest.raises(WSServerHandshakeError):
            await client.ws_connect("/body", headers=headers)
    token = body_token(client.app[server.FOLDER])
    ws = await client.ws_connect("/body", headers={"Authorization": f"Bearer {token}"})
    await ws.close()
    assert token not in await (await client.get("/api/settings")).text()


async def test_a_sleeping_rabbit_is_woken_up(body):
    nabd, fake, played = body
    nabd.asleep = True
    nabd.writer.write(b'{"type": "state", "state": "asleep"}\r\n')
    await asyncio.sleep(0.1)
    await say_something(nabd)
    await eventually(lambda: modes(nabd.got) == ["idle", "interactive", "idle"])
    types = [p["type"] for p in nabd.got]
    assert types.index("wakeup") < [i for i, p in enumerate(nabd.got) if p.get("mode") == "interactive"][0]
    assert played.read_bytes() == SECOND


def test_wiggle_moves_the_ears_a_few_times():
    sys.path.insert(0, str(BODY.parent))
    from turbo_body import choreography
    plain = base64.b64decode(choreography({"left": 0, "right": 0, "color": "#ffb300"}).split(",")[1])
    wiggle = base64.b64decode(choreography({"left": 0, "right": 0, "color": "#ffb300", "wiggle": True}).split(",")[1])
    assert len(wiggle) - len(plain) == 4 * 10


async def test_handing_back_does_not_start_a_tug_of_war(body):
    nabd, fake, _ = body
    await say_something(nabd)
    await eventually(lambda: modes(nabd.got) == ["idle", "interactive", "idle"])
    await asyncio.sleep(0.5)
    assert modes(nabd.got) == ["idle", "interactive", "idle"]


def test_the_microphone_rate_is_converted_without_changing_the_sound():
    import array
    import math
    from turbo.brain import to_24k as to_brain_rate
    tone = array.array("h", (int(8000 * math.sin(2 * math.pi * 1000 * i / 16000)) for i in range(16000)))
    out = array.array("h", to_brain_rate(tone.tobytes()))
    assert len(out) == 23999
    expected = [int(8000 * math.sin(2 * math.pi * 1000 * j / 24000)) for j in range(len(out))]
    assert max(abs(a - b) for a, b in zip(out, expected)) < 1300  # straight lines between samples, close enough for speech
    assert to_brain_rate(b"") == b""


def test_listening_never_moves_the_ears():
    sys.path.insert(0, str(BODY.parent))
    from turbo_body import LISTENING, choreography
    data = base64.b64decode(choreography(LISTENING).split(",")[1])
    assert 8 not in data[3::8][:0] and all(data[i + 1] != 8 for i in range(3, len(data), 8))
    assert len(data) == 3 + 5 * 8  # header and five lights, nothing else


def test_the_microphone_where_speech_stands_out_is_chosen():
    import array
    import math
    from turbo.brain import best_side
    n = 16000 * 2
    hum = [int(800 * math.sin(i / 3)) for i in range(n)]
    speech = [int((9000 if (i // 4000) % 2 else 300) * math.sin(i / 5)) for i in range(n)]
    stereo = array.array("h", [v for pair in zip(speech, hum) for v in pair]).tobytes()  # speech on the left
    assert best_side(stereo)[1].startswith("left")
    stereo = array.array("h", [v for pair in zip(hum, speech) for v in pair]).tobytes()
    assert best_side(stereo)[1].startswith("right")


def test_health_only_reads_cheap_numbers():
    sys.path.insert(0, str(BODY.parent))
    from turbo_body import health
    h = health("idle", "2.0s")
    assert h["pynab"] == "idle" and h["last_recording"] == "2.0s"
    assert all(isinstance(v, (int, float, str)) for v in h.values())


def test_the_brain_converts_exactly_as_the_rabbit_did_when_it_understood_you():
    """On 20 December the rabbit converted on the Pi and understood "What's the capital of France?".
    The brain now does the conversion; it must give the very same bytes."""
    import array
    import random
    from turbo.brain import to_24k

    def as_the_rabbit_did(pcm):  # the Pi's version, as it was then
        a = array.array("h", pcm)
        if len(a) < 2:
            return b""
        n = (len(a) - 1) * 3 // 2 + 1
        out = array.array("h", bytes(2 * n))
        for j in range(n):
            i, part = divmod(j * 2, 3)
            out[j] = a[i] if part == 0 else (a[i] * (3 - part) + a[i + 1] * part) // 3
        return out.tobytes()

    rng = random.Random(20261220)
    for length in (0, 1, 2, 3, 1000, 16001, 44800):
        pcm = array.array("h", (rng.randint(-32768, 32767) for _ in range(length))).tobytes()
        assert to_24k(pcm) == as_the_rabbit_did(pcm), length


async def test_the_brain_gets_ready_while_you_talk(body):
    nabd, fake, _ = body
    await nabd.button("down")
    await eventually(lambda: "session.update" in fake.types())  # before the button is let go
    await asyncio.sleep(0.3)
    await nabd.button("up")
    await eventually(lambda: modes(nabd.got) == ["idle", "interactive", "idle"])
    assert "response.create" in fake.types()


async def test_with_the_beep_on_it_beeps_first_and_records_after(body):
    nabd, fake, played = body
    r = await nabd.client.put("/api/settings", json={"listen_beep": True}, headers=nabd.client.origin)
    assert r.status == 200
    await asyncio.sleep(0.3)  # the rabbit hears about it
    await say_something(nabd)
    await eventually(lambda: modes(nabd.got) == ["idle", "interactive", "idle"])
    beeps = [p for p in nabd.got if p.get("request_id") == "beep"]
    assert beeps and beeps[0]["sequence"] == [{"audio": ["asr/listen.mp3"]}]
    assert played.read_bytes() == SECOND


async def test_microphone_sensitivity_is_set_the_mixers_way(body):
    nabd, fake, _ = body
    await nabd.client.put("/api/settings", json={"mic_boost": 2}, headers=nabd.client.origin)
    await eventually(lambda: "input1-base=2" in nabd.mixer.read_text())
    assert nabd.mixer.read_text() == "debug=false\nmicrophone-enabled=true\ninput1-base=2\ncapture-base=90\n"
    assert "input1-base=3" in nabd.mixer.with_name("mixer.conf.before-turbo").read_text()
