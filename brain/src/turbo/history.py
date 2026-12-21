"""Conversation history, costs and balance, kept in ~/.config/nabaztag-turbo/history.db.

Text only, no sound. Conversations older than the chosen number of days are removed.
Costs stay when a conversation is deleted, so the usage figures stay right.
"""

import json
import os
import sqlite3
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY, started REAL NOT NULL, ended REAL, source TEXT, model TEXT, voice TEXT);
CREATE TABLE IF NOT EXISTS lines (
    id INTEGER PRIMARY KEY, conv INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    at REAL NOT NULL, who TEXT NOT NULL, text TEXT NOT NULL, sources TEXT);
CREATE TABLE IF NOT EXISTS costs (
    id INTEGER PRIMARY KEY, conv INTEGER, at REAL NOT NULL, kind TEXT NOT NULL, usd REAL NOT NULL,
    seconds REAL NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS logs (
    id INTEGER PRIMARY KEY, at REAL NOT NULL, source TEXT NOT NULL, level TEXT NOT NULL, text TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS logs_at ON logs(at);
CREATE INDEX IF NOT EXISTS lines_conv ON lines(conv);
CREATE INDEX IF NOT EXISTS costs_at ON costs(at);
"""


NOTE_DAYS, NOTE_LIMIT = 30, 40  # how far back the rabbit's notes on earlier conversations reach


class History:
    def __init__(self, folder):
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = folder / "history.db"
        self.db = sqlite3.connect(path, check_same_thread=False)
        os.chmod(path, 0o600)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA)
        columns = {r["name"] for r in self.db.execute("PRAGMA table_info(conversations)")}
        if "summary" not in columns:  # added later: a short note for the rabbit's next conversations
            self._write("ALTER TABLE conversations ADD COLUMN summary TEXT")

    def _write(self, sql, args=()):
        with self.db:
            return self.db.execute(sql, args)

    # --- recording ---

    def start(self, source, model, voice):
        return self._write("INSERT INTO conversations (started, source, model, voice) VALUES (?, ?, ?, ?)",
                           (time.time(), source, model, voice)).lastrowid

    def end(self, conv):
        self._write("UPDATE conversations SET ended = ? WHERE id = ?", (time.time(), conv))

    def say(self, conv, who, text, sources=None):
        if conv and text.strip():
            self._write("INSERT INTO lines (conv, at, who, text, sources) VALUES (?, ?, ?, ?, ?)",
                        (conv, time.time(), who, text.strip(), json.dumps(sources) if sources else None))

    def cost(self, conv, kind, usd, seconds=0):
        self._write("INSERT INTO costs (conv, at, kind, usd, seconds) VALUES (?, ?, ?, ?, ?)",
                    (conv, time.time(), kind, usd, seconds))

    def prune(self, days):
        self._write("DELETE FROM conversations WHERE started < ?", (time.time() - days * 86400,))
        self._write("DELETE FROM logs WHERE at < ?", (time.time() - min(days, 30) * 86400,))

    def log(self, source, level, text, at=None):
        self._write("INSERT INTO logs (at, source, level, text) VALUES (?, ?, ?, ?)",
                    (at or time.time(), source[:20], level[:10], text[:2000]))

    def logs(self, q="", source="", before=None, limit=300):
        args, where = [], ["1"]
        if q:
            where.append("text LIKE ?")
            args.append(f"%{q}%")
        if source:
            where.append("source = ?")
            args.append(source)
        if before:
            where.append("at < ?")
            args.append(before)
        rows = self.db.execute(f"SELECT at, source, level, text FROM logs WHERE {' AND '.join(where)} "
                               "ORDER BY at DESC, id DESC LIMIT ?", (*args, limit))
        return [dict(r) for r in rows]

    # --- reading ---

    def conversations(self, q="", before=None, limit=50, heard_only=True):
        """Newest first. Leaves out tries where nothing you said came through, unless heard_only is off."""
        args, where = [], ["1"]
        if heard_only:
            where.append("EXISTS (SELECT 1 FROM lines WHERE lines.conv = c.id AND lines.who = 'you')")
        if q:
            where.append("EXISTS (SELECT 1 FROM lines WHERE lines.conv = c.id AND lines.text LIKE ?)")
            args.append(f"%{q}%")
        if before:
            where.append("c.started < ?")
            args.append(before)
        rows = self.db.execute(f"""
            SELECT c.id, c.started, c.ended, c.source,
                   (SELECT COUNT(*) FROM lines WHERE conv = c.id AND who = 'you') AS questions,
                   (SELECT COALESCE(SUM(usd), 0) FROM costs WHERE conv = c.id) AS cost,
                   (SELECT text FROM lines WHERE conv = c.id AND who = 'you' ORDER BY id LIMIT 1) AS first
            FROM conversations c WHERE {' AND '.join(where)} ORDER BY c.started DESC LIMIT ?""", (*args, limit))
        return [dict(r) for r in rows]

    def conversation(self, conv):
        row = self.db.execute("SELECT * FROM conversations WHERE id = ?", (conv,)).fetchone()
        if not row:
            return None
        lines = [{**dict(r), "sources": json.loads(r["sources"]) if r["sources"] else []}
                 for r in self.db.execute("SELECT at, who, text, sources FROM lines WHERE conv = ? ORDER BY id", (conv,))]
        cost = self.db.execute("SELECT COALESCE(SUM(usd), 0) FROM costs WHERE conv = ?", (conv,)).fetchone()[0]
        return {**dict(row), "lines": lines, "cost": cost}

    # --- notes for the next conversations ---

    def transcript(self, conv):
        """What was said, as plain lines, or None when nothing you said came through."""
        rows = self.db.execute("SELECT who, text FROM lines WHERE conv = ? ORDER BY id", (conv,)).fetchall()
        if not any(r["who"] == "you" for r in rows):
            return None
        who = {"you": "Person", "rabbit": "Rabbit", "search": "Rabbit looked up"}
        return "\n".join(f"{who.get(r['who'], r['who'])}: {r['text']}" for r in rows)

    def set_summary(self, conv, text):
        self._write("UPDATE conversations SET summary = ? WHERE id = ?", (text, conv))

    def unsummarized(self, days=NOTE_DAYS):
        """Ended conversations from the last days that still need a note."""
        rows = self.db.execute("""
            SELECT id FROM conversations c WHERE ended IS NOT NULL AND summary IS NULL AND started >= ?
              AND EXISTS (SELECT 1 FROM lines WHERE lines.conv = c.id AND lines.who = 'you') ORDER BY started""",
                               (time.time() - days * 86400,))
        return [r["id"] for r in rows]

    def recent_summaries(self, days=NOTE_DAYS, limit=NOTE_LIMIT):
        """(started, note) of the latest conversations with something worth remembering, oldest first."""
        rows = self.db.execute("""
            SELECT started, summary FROM conversations WHERE summary IS NOT NULL AND summary != '' AND started >= ?
            ORDER BY started DESC LIMIT ?""", (time.time() - days * 86400, limit)).fetchall()
        return [(r["started"], r["summary"]) for r in reversed(rows)]

    def as_text(self, conv, margin=10, max_logs=1000):
        """One conversation as plain text, with the log lines from around it, to paste somewhere for help."""
        c = self.conversation(conv)
        if not c:
            return None
        clock = lambda t, ms=False: time.strftime("%H:%M:%S", time.localtime(t)) + (f".{int(t % 1 * 1000):03d}" if ms else "")
        until = c["ended"] or time.time()
        where = "on the rabbit" if c["source"] == "rabbit" else f"on the page ({c['source']})"
        out = [f"Nabaztag Turbo conversation {c['id']}",
               f"Started {time.strftime('%a %d %b %Y %H:%M:%S', time.localtime(c['started']))} (brain's local time), "
               f"lasted {until - c['started']:.0f} s{'' if c['ended'] else ', not ended'}, {where}",
               f"Model {c['model']}, voice {c['voice']}, cost ${c['cost']:.4f}", "", "--- What was said ---"]
        who = {"you": "You", "rabbit": "Rabbit", "search": "Looked up"}
        for line in c["lines"]:
            out.append(f"{clock(line['at'])} {who.get(line['who'], line['who'])}: {line['text']}")
            out += [f"    source: {src.get('title', '')} <{src.get('url', '')}>" for src in line["sources"]]
        if not c["lines"]:
            out.append("(nothing kept: nothing was said, or keeping text was switched off)")
        rows = self.db.execute("SELECT at, source, level, text FROM logs WHERE at BETWEEN ? AND ? ORDER BY at, id LIMIT ?",
                               (c["started"] - margin, until + margin, max_logs + 1)).fetchall()
        out += ["", f"--- Log lines from {clock(c['started'] - margin)} to {clock(until + margin)} ---"]
        out += [f"{clock(r['at'], ms=True)} {r['source']} {r['level']} {r['text']}" for r in rows[:max_logs]]
        if len(rows) > max_logs:
            out.append(f"(stopped after {max_logs} lines)")
        if not rows:
            out.append("(no log lines)")
        return "\n".join(out) + "\n"

    def delete(self, conv=None):
        if conv is None:
            self._write("DELETE FROM conversations")
        else:
            self._write("DELETE FROM conversations WHERE id = ?", (conv,))

    def usage(self, days=30):
        since = time.time() - days * 86400
        per_day = [dict(r) for r in self.db.execute("""
            SELECT date(at, 'unixepoch', 'localtime') AS day, SUM(usd) AS cost,
                   SUM(CASE WHEN kind = 'search' THEN 1 ELSE 0 END) AS searches,
                   SUM(CASE WHEN kind = 'listening' THEN seconds ELSE 0 END) AS talked,
                   COUNT(DISTINCT conv) AS conversations,
                   SUM(CASE WHEN kind = 'search' THEN usd ELSE 0 END) AS search_cost
            FROM costs WHERE at >= ? GROUP BY day ORDER BY day""", (since,))]
        return {"days": per_day, "balance": self.balance()}

    # --- balance: entered by hand, counted down with our own estimate ---

    def set_balance(self, usd):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('balance', ?)", (json.dumps(usd),))
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('balance_at', ?)", (json.dumps(time.time()),))

    def balance(self):
        meta = dict(self.db.execute("SELECT key, value FROM meta WHERE key IN ('balance', 'balance_at')").fetchall())
        if "balance" not in meta:
            return None
        usd, at = json.loads(meta["balance"]), json.loads(meta["balance_at"])
        spent = self.db.execute("SELECT COALESCE(SUM(usd), 0) FROM costs WHERE at >= ?", (at,)).fetchone()[0]
        return {"entered": usd, "at": at, "spent_since": spent, "left": usd - spent}
