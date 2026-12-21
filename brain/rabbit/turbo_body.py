#!/usr/bin/env python3
"""The rabbit's side of Nabaztag Turbo. Runs on the rabbit, next to Pynab.

Hold the head button, talk, let go: the recording goes to the brain, and the answer
comes out of the speaker while the ears and lights move along. Pynab keeps control of
the button, ears and lights; we borrow them while a conversation is going on.

Only needs Python 3.9+, arecord and aplay. Settings: turbo_body.json next to this file:
{"url": "ws://<the brain's address>:8765/body", "token": "..."}
"""

import array
import asyncio
import base64
import json
import logging
import math
import os
import signal
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

log = logging.getLogger("turbo.body")
RATE = 24000
BYTES_PER_MS = 48
MIC_RATE = 16000  # the TagTagTag microphone only records properly at Pynab's own rate
MAX_SPEECH = 60 * MIC_RATE * 2 * 2  # stereo
MIXER_CONF = Path(os.environ.get("TURBO_MIXER_CONF", "/var/lib/tagtagtag-sound/mixer.conf"))
MIXERD_PID = Path(os.environ.get("TURBO_MIXERD_PID", "/run/tagtagtag-mixerd.pid"))
BEEP = "asr/listen.mp3"  # Pynab's own listening sound
SOUND_CARD = os.environ.get("TURBO_SOUND", "plughw:CARD=tagtagtagsound")
NABD_PORT = int(os.environ.get("NABD_PORT_NUMBER", "10543"))
RAW = ["-q", "-D", SOUND_CARD, "-t", "raw", "-f", "S16_LE", "-r", str(RATE), "-c", "1"]
MIC = ["-q", "-D", SOUND_CARD, "-t", "raw", "-f", "S16_LE", "-r", str(MIC_RATE), "-c", "2"]
NABD_PORT = int(os.environ.get("NABD_PORT_NUMBER", "10543"))
RAW = ["-q", "-D", SOUND_CARD, "-t", "raw", "-f", "S16_LE", "-r", str(RATE), "-c", "1"]
MIC = ["-q", "-D", SOUND_CARD, "-t", "raw", "-f", "S16_LE", "-r", str(MIC_RATE), "-c", "2"]
# The rabbit has two microphones; another TagTagTag project found the left one noisy and uses the right.
# By default we measure both on every recording and send the one where speech stands out most.
MIC_CHOICE = os.environ.get("TURBO_MIC", "best")  # best, left or right
MIC_SIDE = 0 if MIC_CHOICE == "left" else 1
LISTENING = {"color": "#00e07a"}  # lights only: the ear motors are loud right next to the microphones
SAD = {"left": 13, "right": 13, "color": "#3355ff"}


def choreography(look):
    """Ears and lights as one Pynab choreography."""
    rgb = list(bytes.fromhex(look["color"].lstrip("#")))
    data = [0, 1, 10]  # each wait step below is 100 ms
    for led in range(5):
        data += [0, 7, led, *rgb, 0, 0]  # no wait, set_led_color, two unused bytes
    for motor, side in enumerate(("left", "right")):
        if side in look:
            data += [0, 8, motor, min(16, max(0, int(look[side]))), 0]  # no wait, set_motor
    if look.get("wiggle"):
        for step in range(4):  # forward and back a few times
            pos = 5 if step % 2 == 0 else 0
            data += [6, 8, 0, pos, 0, 0, 8, 1, pos, 0]  # wait 0.6 s, both ears
    return "data:application/x-nabaztag-mtl-choreography;base64," + base64.b64encode(bytes(data)).decode()


def set_mic_boost(level):
    """Microphone sensitivity, the way the TagTagTag's mixer daemon expects it: its input1-base setting,
    then a USR1 signal so it reloads. The first change keeps a copy of the original file."""
    try:
        text = MIXER_CONF.read_text()
    except OSError:
        return "no mixer settings found"
    lines = text.splitlines()
    new = [f"input1-base={level}" if line.startswith("input1-base=") else line for line in lines]
    if not any(line.startswith("input1-base=") for line in lines):
        new.append(f"input1-base={level}")
    if new == lines:
        return f"microphone sensitivity already {level}"
    backup = MIXER_CONF.with_name(MIXER_CONF.name + ".before-turbo")
    if not backup.exists():
        backup.write_text(text)
    MIXER_CONF.write_text("\n".join(new) + "\n")
    try:
        pid = int(MIXERD_PID.read_text().strip())
        if Path(f"/proc/{pid}/comm").read_text().strip().startswith("tagtagtag-mixer"):
            os.kill(pid, signal.SIGUSR1)
    except (OSError, ValueError):
        return f"microphone sensitivity set to {level}; the mixer will use it after a restart"
    return f"microphone sensitivity set to {level}"


def loudness(pcm):
    """How loud a recording is, in dB below the maximum: peak, and the loudest and quietest tenths of a second."""
    import array
    import math
    samples = array.array("h", pcm)
    if not samples:
        return "empty"
    db = lambda x: round(20 * math.log10(max(1, x) / 32768))  # noqa: E731
    step = MIC_RATE // 10
    parts = [samples[i:i + step] for i in range(0, len(samples), step)]
    rms = sorted(math.sqrt(sum(x * x for x in p) / len(p)) for p in parts if len(p))
    return f"peak {db(max(abs(x) for x in samples))} dB, loudest {db(rms[-1])} dB, quietest {db(rms[0])} dB"


class WebSocket:
    """Just enough of a WebSocket client, so nothing has to be installed on the rabbit."""

    def __init__(self, reader, writer):
        self.reader, self.writer = reader, writer

    @classmethod
    async def connect(cls, url, token):
        u = urlsplit(url)
        reader, writer = await asyncio.wait_for(asyncio.open_connection(u.hostname, u.port or 80), 10)
        key = base64.b64encode(os.urandom(16)).decode()
        writer.write((f"GET {u.path or '/'} HTTP/1.1\r\nHost: {u.netloc}\r\nUpgrade: websocket\r\n"
                      f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n"
                      f"Authorization: Bearer {token}\r\n\r\n").encode())
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 10)
        if b" 101 " not in head.split(b"\r\n")[0]:
            writer.close()
            raise ConnectionError(head.split(b"\r\n")[0].decode(errors="replace"))
        return cls(reader, writer)

    async def send(self, data, kind=None):
        if isinstance(data, dict):
            data, kind = json.dumps(data).encode(), 1
        n, mask = len(data), os.urandom(4)
        size = bytes([0x80 | n]) if n < 126 else (b"\xfe" + n.to_bytes(2, "big") if n < 65536
                                                  else b"\xff" + n.to_bytes(8, "big"))
        pad = (mask * (n // 4 + 1))[:n]
        body = (int.from_bytes(data, "big") ^ int.from_bytes(pad, "big")).to_bytes(n, "big")
        self.writer.write(bytes([0x80 | (kind or 2)]) + size + mask + body)
        await self.writer.drain()

    async def receive(self):
        """The next message: a dict, sound as bytes, or None when the brain hung up."""
        parts, kind = b"", 0
        while True:
            a, b = await self.reader.readexactly(2)
            n = b & 127
            if n > 125:
                n = int.from_bytes(await self.reader.readexactly(2 if n == 126 else 8), "big")
            data, code = await self.reader.readexactly(n), a & 15
            if code == 8:
                return None
            if code == 9:
                await self.send(data, 10)
            elif code in (0, 1, 2):
                kind, parts = code or kind, parts + data
                if a & 128:
                    return json.loads(parts) if kind == 1 else parts

    def close(self):
        self.writer.close()


class ToBrain(logging.Handler):
    """Sends our log lines to the brain, which shows them on its Logs page."""

    def __init__(self, body):
        super().__init__(logging.INFO)
        self.body, self.waiting = body, []

    def emit(self, record):
        self.waiting.append({"at": record.created, "level": record.levelname.lower(), "text": record.getMessage()})
        del self.waiting[:-200]  # keep the newest while the brain is away

    async def run(self):
        while True:
            await asyncio.sleep(2)
            if self.waiting and self.body.brain:
                lines, self.waiting = self.waiting[:50], self.waiting[50:]
                try:
                    await self.body.brain.send({"type": "log", "lines": lines})
                except (OSError, ConnectionError):
                    self.waiting[:0] = lines


def health(pynab_state, last_recording):
    """A few numbers about the rabbit, for the brain's page. Only cheap reads from /proc and /sys."""
    def read(path):
        try:
            return Path(path).read_text()
        except OSError:
            return ""
    info = {"pynab": pynab_state, "last_recording": last_recording}
    try:
        info["up_minutes"] = int(float(read("/proc/uptime").split()[0]) // 60)
        mem = dict(line.split(":", 1) for line in read("/proc/meminfo").splitlines() if ":" in line)
        info["free_mb"] = int(mem["MemAvailable"].split()[0]) // 1024
        info["load"] = float(read("/proc/loadavg").split()[0])
    except (KeyError, ValueError, IndexError):
        pass
    temp = read("/sys/class/thermal/thermal_zone0/temp").strip()
    if temp.isdigit():
        info["temp_c"] = round(int(temp) / 1000)
    for line in read("/proc/net/wireless").splitlines():
        if line.strip().startswith("wlan0:"):
            try:
                info["wifi_dbm"] = int(float(line.split()[3]))
            except (ValueError, IndexError):
                pass
    return info


class Speaker:
    """Plays sound as it comes in, and knows how much of it was heard."""

    def __init__(self):
        self.aplay = None
        self.sent = 0
        self.started = 0.0

    async def play(self, pcm):
        if not self.aplay:
            log.info("speaker starts")
            self.aplay = await asyncio.create_subprocess_exec("aplay", *RAW, stdin=asyncio.subprocess.PIPE)
            self.sent, self.started = 0, time.monotonic()
        self.sent += len(pcm)
        try:
            self.aplay.stdin.write(pcm)
            await self.aplay.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass  # stopped

    async def finish(self):
        aplay = self.aplay
        if aplay:
            aplay.stdin.close()
            left = self.sent / BYTES_PER_MS / 1000 - (time.monotonic() - self.started)
            try:  # opening the sound card can take a few seconds on this Pi
                await asyncio.wait_for(aplay.wait(), max(0, left) + 15)
            except asyncio.TimeoutError:
                log.warning("the speaker got stuck; stopped it")
                aplay.kill()
                await aplay.wait()
            if self.aplay is aplay:
                self.aplay = None
            return aplay.returncode == 0
        return False

    def stop(self):
        """Stop now. Returns how many milliseconds were heard, or None if nothing was playing."""
        aplay, self.aplay = self.aplay, None
        if not aplay:
            return None
        if aplay.returncode is None:
            aplay.kill()
        return int(min(self.sent / BYTES_PER_MS, (time.monotonic() - self.started) * 1000))


class Body:
    def __init__(self, url, token):
        self.url, self.token = url, token
        self.nabd = self.brain = self.recorder = self.recording = None
        self.speaker = Speaker()
        self.sound = asyncio.Queue()
        self.wanted = self.borrowed = False  # do we want, and have, the ears and lights?
        self.asking = False  # waiting for Pynab to say yes
        self.pynab_state = "idle"  # Pynab sleeps at night and then ignores us
        self.showing = LISTENING
        self.last_recording = ""
        self.beep = False
        self.beeped = None  # set when Pynab has finished the listening sound
        self.streaming = None  # sends the recording to the brain while it is made
        self.turn = 0  # sound and endings of an earlier turn are ignored

    # --- Pynab: button, ears, lights ---

    def tell_nabd(self, packet):
        log.info("to pynab: %s", packet["type"] + (" " + packet["mode"] if packet.get("mode") else ""))
        if self.nabd:
            self.nabd.write((json.dumps(packet) + "\r\n").encode())

    def look(self, look):
        self.showing = look
        if self.borrowed:  # before that, Pynab would save it for later
            self.tell_nabd({"type": "command", "sequence": [{"choreography": choreography(look)}]})

    def borrow(self):
        self.wanted = True
        if self.pynab_state == "asleep":
            self.tell_nabd({"type": "wakeup", "request_id": "wake"})
        if not self.borrowed and not self.asking:
            self.asking = True
            self.tell_nabd({"type": "mode", "mode": "interactive", "events": ["button"], "request_id": "borrow"})

    def lent(self):
        self.asking, self.borrowed = False, True
        if self.wanted:
            self.look(self.showing)
        else:  # Pynab was slow and we are already done
            self.give_back()

    def give_back(self):
        self.wanted = False
        if self.borrowed:
            self.borrowed = False
            self.tell_nabd({"type": "mode", "mode": "idle", "events": ["button"], "request_id": "give-back"})

    async def run_nabd(self):
        while True:
            try:
                reader, self.nabd = await asyncio.open_connection("127.0.0.1", NABD_PORT, limit=1 << 20)
                self.asking = self.borrowed = False
                self.tell_nabd({"type": "mode", "mode": "idle", "events": ["button"], "request_id": "hello"})
                log.info("connected to Pynab")
                while line := await reader.readline():
                    packet = json.loads(line)
                    if packet.get("type") == "state":
                        self.pynab_state = packet.get("state", "idle")
                    if packet.get("type") != "state" or log.isEnabledFor(logging.DEBUG):
                        log.info("pynab says %s", {k: packet[k] for k in ("type", "event", "state", "status", "request_id", "class", "message") if k in packet})
                    if packet.get("type") == "button_event":
                        if packet["event"] == "down":
                            await self.down()
                        elif packet["event"] == "up":
                            await self.up()
                    elif packet.get("type") == "response" and packet.get("request_id") == "beep":
                        if self.beeped:
                            self.beeped.set()
                    elif packet.get("type") == "response" and packet.get("request_id") == "borrow" and self.asking:
                        # This Pynab can repeat an old request_id on later answers: only take the yes we wait for.
                        if packet.get("status") == "ok":
                            self.lent()
                        else:
                            self.asking = False
                            log.info("Pynab is busy with something else")
            except (OSError, ValueError) as e:
                log.info("no Pynab: %s", e)
            self.nabd, self.borrowed = None, False
            await asyncio.sleep(2)

    # --- a conversation turn ---

    async def down(self):
        if self.recorder:
            return
        self.turn += 1
        heard = self.speaker.stop()
        self.heard = 10**9 if heard is None else heard  # nothing playing: it was heard completely
        self.borrow()
        self.look(LISTENING)
        turn = self.turn
        # Tell the brain right away, so it can get ready while you talk.
        self.sent_ok = await self._to_brain({"type": "press", "played_ms": self.heard, "rate": MIC_RATE, "channels": 2})
        if self.beep:
            await self._beep()
            if turn != self.turn or not self.wanted:
                return
        self.recorder = await asyncio.create_subprocess_exec("arecord", *MIC, stdout=asyncio.subprocess.PIPE)
        self.recording = asyncio.create_task(self._record(self.recorder))

    async def _beep(self):
        """Pynab plays its listening sound; recording starts when it is done, so the beep is not recorded."""
        self.beeped = asyncio.Event()
        for _ in range(30):  # Pynab says yes to borrowing first
            if self.borrowed:
                break
            await asyncio.sleep(0.05)
        self.tell_nabd({"type": "command", "sequence": [{"audio": [BEEP]}], "request_id": "beep"})
        try:
            await asyncio.wait_for(self.beeped.wait(), 3)
        except asyncio.TimeoutError:
            log.info("no word from Pynab about the beep; recording anyway")

    async def _to_brain(self, message):
        try:
            if not self.brain:
                raise ConnectionError("no brain")
            await self.brain.send(message)
            return True
        except (OSError, ConnectionError) as e:
            log.warning("could not reach the brain: %s", e)
            return False

    async def _record(self, recorder):
        """Read the recording and pass it on to the brain as it comes."""
        stereo = bytearray()
        while len(stereo) < MAX_SPEECH and (piece := await recorder.stdout.read(6400)):
            stereo += piece
            if self.sent_ok:
                self.sent_ok = await self._to_brain(bytes(piece))
        if recorder.returncode is None:
            recorder.terminate()
        return bytes(stereo)

    async def up(self):
        if not self.recorder:
            if self.beep and self.wanted:  # let go during the beep: nothing recorded
                self.recorder = None
                await self._to_brain({"type": "release"})
            return
        recorder, self.recorder = self.recorder, None
        if recorder.returncode is None:
            recorder.terminate()
        stereo = await self.recording
        await recorder.wait()
        if not (self.sent_ok and await self._to_brain({"type": "release"})):
            await self.sorry()
        # After sending: a note for the logs, and the recording kept for a person to listen to.
        right = array.array("h", stereo[:len(stereo) // 4 * 4])[1::2].tobytes()
        self.last_recording = f"{len(right) / (MIC_RATE * 2):.1f}s, both microphones sent, right one: {loudness(right)}"
        log.info("recorded %s", self.last_recording)
        try:
            Path(__file__).with_name("last-recording-both-16k.raw").write_bytes(stereo)
        except OSError:
            pass

    async def sorry(self):
        turn = self.turn
        self.look(SAD)
        await asyncio.sleep(2)
        if turn == self.turn:
            self.give_back()

    # --- the brain ---

    async def run_brain(self):
        while True:
            ws = None
            try:
                ws = self.brain = await WebSocket.connect(self.url, self.token)
                await ws.send({"type": "playback_ready"})
                log.info("connected to the brain")
                while (message := await ws.receive()) is not None:
                    if isinstance(message, dict) and message.get("type") == "config":
                        await self.configure(message)  # right away, not behind a conversation
                    else:
                        self.sound.put_nowait((self.turn, message))
            except (OSError, ValueError, asyncio.IncompleteReadError, asyncio.TimeoutError) as e:
                log.info("no brain: %s", e or type(e).__name__)
            self.brain = None
            if ws:
                ws.close()
            await asyncio.sleep(2)

    async def configure(self, message):
        self.beep = message.get("listen_beep") is True
        boost = message.get("mic_boost")
        if isinstance(boost, int) and not isinstance(boost, bool) and 0 <= boost <= 3:
            log.info(await asyncio.get_running_loop().run_in_executor(None, set_mic_boost, boost))

    async def run_answers(self):
        """Handles what the brain sends, in order: sound, moods, endings."""
        while True:
            turn, message = await self.sound.get()
            if turn == self.turn and self.recorder and isinstance(message, dict) and message.get("type") == "error":
                # The brain gives up while the button is still held (a limit, no key): stop listening.
                recorder, self.recorder = self.recorder, None
                if recorder.returncode is None:
                    recorder.terminate()
            if not isinstance(message, bytes) and message.get("type") not in ("said", "spend", "heard"):
                log.info("brain says %s (turn %s, now %s%s)", {k: v for k, v in message.items() if k in ("type", "state", "mood", "text")},
                         turn, self.turn, ", recording" if self.recorder else "")
            if turn != self.turn or self.recorder:
                continue
            if isinstance(message, bytes):
                await self.speaker.play(message)
                continue
            kind, state = message.get("type"), message.get("state")
            if kind == "express" and message.get("mood") != "listening":
                self.look(message)
            elif kind == "error":
                log.warning("brain: %s", message.get("text"))
                await self.sorry()
            elif kind == "state" and state in ("done", "idle"):
                asyncio.create_task(self._wind_down(turn, message.get("playback_id")))

    async def _wind_down(self, turn, playback_id=None):
        log.info("waiting for the speaker to finish")
        played = await self.speaker.finish()
        if playback_id:
            await self._to_brain({"type": "playback", "id": playback_id, "ok": played and turn == self.turn})
        log.info("speaker done (turn %s, now %s, borrowed %s)", turn, self.turn, self.borrowed)
        if turn == self.turn and not self.recorder:
            self.give_back()

    async def run_health(self):
        while True:
            if self.brain:
                try:
                    await self.brain.send({"type": "health", **health(self.pynab_state, self.last_recording)})
                except (OSError, ConnectionError):
                    pass
            await asyncio.sleep(60)

    async def run(self):
        to_brain = ToBrain(self)
        logging.getLogger("turbo").addHandler(to_brain)
        await asyncio.gather(self.run_nabd(), self.run_brain(), self.run_answers(), to_brain.run(), self.run_health())


def main():
    logging.basicConfig(level=logging.INFO, format="%(name)s %(message)s")
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_suffix(".json")
    settings = json.loads(path.read_text())
    asyncio.run(Body(settings["url"], settings["token"]).run())


if __name__ == "__main__":
    main()
