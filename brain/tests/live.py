"""Real spoken questions, in one chat, through the running program. Costs a few cents.

uv run python tests/live.py answers.wav question1.wav question2.wav   (wav: 24 kHz, 16 bit, mono)
"""

import asyncio
import json
import sys
import time
import wave

import aiohttp

BASE = "http://localhost:8765"


async def ask(ws, question):
    with wave.open(question) as w:
        assert (w.getframerate(), w.getsampwidth(), w.getnchannels()) == (24000, 2, 1)
        pcm = w.readframes(w.getnframes())
    sound, said, first, released = b"", "", None, None
    await ws.send_json({"type": "press", "played_ms": 10**9})
    for i in range(0, len(pcm), 1920):
        await ws.send_bytes(pcm[i:i + 1920])
    await ws.send_json({"type": "release"})
    async with asyncio.timeout(90):
        async for m in ws:
            if m.type == aiohttp.WSMsgType.BINARY:
                first = first or time.monotonic()
                sound += m.data
                continue
            e = json.loads(m.data)
            if e["type"] == "said":
                said += e["delta"]
            elif e["type"] == "heard":
                print("heard:", e["text"])
            elif e["type"] == "error":
                sys.exit(e["text"])
            elif e["type"] == "spend":
                spent = e["today"]
            elif e.get("state") == "thinking":
                released = time.monotonic()
            elif e.get("state") == "done":
                break
    print(f"answer: {said}\n  first sound after {first - released:.1f}s, {len(sound) / 48000:.1f}s of speech, "
          f"${spent:.3f} today\n")
    return sound


async def main(answers, *questions):
    async with aiohttp.ClientSession() as http, http.ws_connect(BASE.replace("http", "ws") + "/ws", origin=BASE) as ws:
        sound = b"".join([await ask(ws, q) for q in questions])
    with wave.open(answers, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(24000)
        w.writeframes(sound)


asyncio.run(main(*sys.argv[1:]))
