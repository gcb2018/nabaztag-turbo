"""What the rabbit remembers between conversations.

- A short note per conversation, written by a small model when the conversation ends and kept in the
  history database. The next conversations start with the notes of the last days.
- A notebook: one plain Markdown file with facts someone asked the rabbit to remember. Put it in your notes vault
  (TURBO_NOTEBOOK) to read and edit it there; the rabbit reads it at the start of each conversation.
"""

import asyncio
import logging
import os
import re
import time
from datetime import date
from pathlib import Path

import aiohttp

from .settings import CONFIG_DIR, SEARCH_MODEL, search_cost

log = logging.getLogger("turbo.memory")

# Where the notebook lives: by default next to the settings; set TURBO_NOTEBOOK to put it in a notes vault.
NOTEBOOK = Path(os.environ.get("TURBO_NOTEBOOK") or CONFIG_DIR / "notebook.md").expanduser()
# A lock directory something else (like a git sync of the vault) holds while it works; waited for before writing.
SYNC_LOCK = Path(os.environ["TURBO_NOTEBOOK_LOCK"]).expanduser() if os.environ.get("TURBO_NOTEBOOK_LOCK") else None
MAX_FACTS, MAX_FACT = 150, 200

SUMMARY_PROMPT = """\
Below is a conversation between people at home and a talking rabbit (a voice assistant). Write a note of at most \
two short sentences that helps the rabbit in later conversations.

How to read the conversation:
- "Person" lines are what the person said, written down by a separate speech-to-text system. They are usually \
right about the topic, but can miss words, often at the end.
- The rabbit hears the sound itself and sometimes mishears. Its answers and lookups ("Rabbit looked up") can be \
about the wrong thing: a different name, place or subject than the person's words. When the answer fits the \
person's words and nobody objects, it was right.
- When the person corrects the rabbit ("no, I meant ..."), the corrected words are what they meant. The rabbit's \
earlier guess was a mistake: never present it as the topic, and never as "the corrected topic".
- Only keep facts from answers that match what the person meant. If the rabbit never answered the real question, \
say that it misheard and did not answer it.

Write what the person wanted, and the key facts (names, results, dates) that were actually given for it. Leave out \
greetings and small talk. If nothing is worth remembering, answer only: nothing. Write in English.

The conversation:
"""

_running = set()  # notes being written, kept so they are not garbage-collected halfway


async def summarize(conv, history, spend, key, url, limit_usd):
    """Write the note for one conversation. Never raises: a missing note only means less to remember."""
    try:
        text = history.transcript(conv)
        if text is None:
            history.set_summary(conv, "")
            return
        if spend.today() >= limit_usd:
            return  # tried again at the next start, maybe tomorrow
        body = {"model": SEARCH_MODEL, "input": SUMMARY_PROMPT + text[:12000], "reasoning": {"effort": "low"},
                "max_output_tokens": 300, "store": False}
        async with aiohttp.ClientSession() as http, http.post(
                url, json=body, timeout=aiohttp.ClientTimeout(total=60),
                headers={"Authorization": f"Bearer {key}"}) as r:
            data = await r.json(content_type=None)
        usd = search_cost(data.get("usage"), 0)
        spend.add(usd)
        history.cost(conv, "memory", usd)
        if data.get("error"):
            log.warning("could not write the note for conversation %s: %s", conv, (data["error"] or {}).get("message"))
            return
        note = " ".join(c.get("text", "") for o in data.get("output") or [] if o.get("type") == "message"
                        for c in o.get("content") or [] if c.get("type") == "output_text").strip()
        note = re.sub(r"\s*\(?\[([^\]]*)\]\([^)]*\)\)?", "", note)[:500]
        history.set_summary(conv, "" if note.strip(" .").lower() == "nothing" else note)
        log.info("note for conversation %s: %s", conv, note[:200])
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as e:
        log.warning("could not write the note for conversation %s: %s", conv, type(e).__name__)


def summarize_later(*args):
    task = asyncio.get_running_loop().create_task(summarize(*args))
    _running.add(task)
    task.add_done_callback(_running.discard)


async def catch_up(history, spend, key, url, limit_usd):
    """Notes for conversations that ended while the brain was stopped or the limit was reached."""
    for conv in history.unsummarized():
        await summarize(conv, history, spend, key, url, limit_usd)


def clean_fact(text):
    return re.sub(r"\s+", " ", str(text)).strip().lstrip("-*# ").strip()[:MAX_FACT]


class Notebook:
    """The rabbit's notebook in the vault: frontmatter, a short explanation, and one fact per bullet."""

    HEADER = (
        "---\ntype: note\naliases: [Nabaztag notebook]\n---\n\n# Rabbit notebook\n\n"
        "Facts that someone asked the Nabaztag rabbit to remember. The rabbit reads this note at the start of every "
        "conversation and adds or removes lines when asked. Edit freely: it uses whatever is here. Anyone in the "
        "room can talk to the rabbit, so not everything here comes from one person.\n\n"
        "## Facts\n\n"
    )

    def __init__(self, path=NOTEBOOK, lock=SYNC_LOCK):
        self.path, self.lock = Path(path), lock

    @property
    def available(self):
        return self.path.parent.is_dir()

    def facts(self):
        try:
            text = self.path.read_text(encoding="utf-8")
        except OSError:
            return []
        body = text.split("## Facts", 1)[1] if "## Facts" in text else text
        return [clean_fact(line) for line in body.splitlines() if line.lstrip().startswith(("- ", "* "))
                and clean_fact(line)]

    def remember(self, fact):
        fact = clean_fact(fact)
        if not fact:
            return {"error": "Say what to remember."}
        return self._change(lambda facts: facts if any(f.lower().endswith(fact.lower()) for f in facts)
                            else facts + [f"{date.today().isoformat()}: {fact}"], f"Noted: {fact}")

    def forget(self, fact):
        wanted = clean_fact(fact).lower()
        if not wanted:
            return {"error": "Say what to forget."}
        found = []

        def drop(facts):
            keep = [f for f in facts if wanted not in f.lower()]
            found.extend(f for f in facts if wanted in f.lower())
            return keep

        result = self._change(drop, "Forgotten.")
        if "ok" in result and not found:
            return {"error": "That isn't in the notebook."}
        return result

    def _change(self, change, done):
        if not self.available:
            return {"error": "The notebook isn't available on this computer."}
        held = self._lock()
        if not held:
            return {"error": "The notebook is busy, try again in a moment."}
        try:
            facts = change(self.facts())
            if len(facts) > MAX_FACTS:
                return {"error": "The notebook is full. Someone needs to tidy it up by hand."}
            text = self.HEADER + "".join(f"- {f}\n" for f in facts)
            if self.path.exists():  # keep whatever someone wrote above the facts
                old = self.path.read_text(encoding="utf-8")
                if "## Facts" in old:
                    text = old.split("## Facts", 1)[0] + "## Facts\n\n" + "".join(f"- {f}\n" for f in facts)
            tmp = self.path.with_name(f".{self.path.name}.tmp")
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, self.path)
            return {"ok": True, "result": done}
        except OSError as e:
            log.warning("could not change the notebook: %s", e)
            return {"error": "The notebook could not be changed."}
        finally:
            if held is not True:
                os.rmdir(held)

    def _lock(self, wait=8.0):
        """Take the sync lock, if one is set, so a git sync of the vault never runs halfway through a change."""
        if not self.lock:
            return True  # nothing to coordinate with
        until = time.monotonic() + wait
        while True:
            try:
                os.mkdir(self.lock)
                return self.lock
            except FileExistsError:
                if time.monotonic() > until:
                    return None
                time.sleep(0.2)
