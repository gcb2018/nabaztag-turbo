"""Read-only access to chosen folders of an Obsidian vault (or any folder of Markdown notes).

The rabbit can search notes and read one; it can never write, and never see a file outside the folders chosen
on the Settings page. Hidden folders (.obsidian, .git, .trash) and anything that isn't Markdown are skipped.
"""

import json
import os
import re
from pathlib import Path

MAX_FILES = 5000
MAX_BYTES = 200_000
READ_CHARS = 4000
SKIP = {".obsidian", ".git", ".trash", ".stfolder", "node_modules"}

SEARCH_TOOL = {
    "type": "function", "name": "vault_search",
    "description": "Search the notes in the vault. Returns matching notes with a short snippet.",
    "parameters": {"type": "object", "properties": {"query": {"type": "string", "description": "A few words to look for."}},
                   "required": ["query"], "additionalProperties": False},
}
READ_TOOL = {
    "type": "function", "name": "vault_read",
    "description": "Read one note from the vault, by its title or path from vault_search.",
    "parameters": {"type": "object", "properties": {"note": {"type": "string", "description": "The note's title or path."}},
                   "required": ["note"], "additionalProperties": False},
}
TOOLS = [SEARCH_TOOL, READ_TOOL]


def approved_root(path):
    """Only host configuration can grant access to a vault."""
    if not path.startswith(("/", "~/")):
        return None
    configured = os.environ.get("TURBO_VAULT_DIR")
    roots = [configured] if configured else ["~/vault", "/vault"]
    # Match text before any filesystem operation. Only expand host-defined paths.
    requested = path.rstrip("/")
    if requested.startswith("~/"):
        requested = str(Path.home()) + requested[1:]
    for entry in roots:
        root = Path(entry).expanduser()
        if root.is_absolute() and requested == str(root):
            return root
    return None


def is_vault(path):
    p = Path(path).expanduser()
    return p.is_dir() and (p / ".obsidian").is_dir()


def subfolders(path, depth=2):
    """Folder names in a vault, two levels deep, for choosing on the Settings page."""
    root = Path(path).expanduser().resolve()
    out = []

    def walk(folder, level):
        for child in sorted(folder.iterdir(), key=lambda c: c.name.lower()):
            if not child.is_symlink() and child.is_dir() and not child.name.startswith(".") and child.name not in SKIP:
                out.append(child.relative_to(root).as_posix())
                if level < depth:
                    walk(child, level + 1)
    walk(root, 1)
    return out[:500]


def strip_frontmatter(text):
    return re.sub(r"\A---\n.*?\n---\n", "", text, count=1, flags=re.S).strip()


class Vault:
    def __init__(self, path, folders):
        self.root = Path(path).expanduser().resolve()
        self.folders = [f.strip("/") for f in folders if f.strip("/")]

    def _allowed(self, file):
        try:
            rel = file.resolve().relative_to(self.root)
        except ValueError:
            return False  # outside the vault, also through a link
        if any(part.startswith(".") or part in SKIP for part in rel.parts) or file.suffix.lower() != ".md":
            return False
        return "." in self.folders or any(rel.as_posix() == f or rel.as_posix().startswith(f + "/") for f in self.folders)

    def notes(self):
        seen = []
        for folder in (["."] if "." in self.folders else self.folders):
            base = (self.root / folder).resolve()
            if not base.is_relative_to(self.root) or not base.is_dir():
                continue
            for file in base.rglob("*.md"):
                if not file.is_symlink() and self._allowed(file) and file not in seen:
                    seen.append(file)
                    if len(seen) >= MAX_FILES:
                        return seen
        return seen

    def search(self, query):
        words = [w for w in re.findall(r"\w+", query.lower()) if len(w) > 1]
        if not words:
            return json.dumps({"error": "Say what to look for."})
        found = []
        for file in self.notes():
            try:
                text = file.read_text(encoding="utf-8", errors="replace")[:MAX_BYTES]
            except OSError:
                continue
            title, body = file.stem.lower(), text.lower()
            score = sum(3 * title.count(w) + min(body.count(w), 5) for w in words)
            if score:
                hit = min((body.find(w) for w in words if w in body), default=0)
                snippet = re.sub(r"\s+", " ", strip_frontmatter(text[max(0, hit - 80):hit + 160]))
                found.append((score, file, snippet))
        found.sort(key=lambda x: -x[0])
        return json.dumps({"notes": [{"title": f.stem, "path": f.relative_to(self.root).as_posix(), "snippet": s[:240]}
                                     for _, f, s in found[:8]]} if found else {"notes": [], "note": "Nothing found."})

    def read(self, note):
        note = note.strip().removesuffix(".md")
        files = self.notes()
        match = next((f for f in files if f.relative_to(self.root).as_posix().removesuffix(".md") == note), None) or \
            next((f for f in files if f.stem.lower() == note.lower().split("/")[-1]), None)
        if not match:
            return json.dumps({"error": "That note isn't in the folders the rabbit may read."})
        text = strip_frontmatter(match.read_text(encoding="utf-8", errors="replace")[:MAX_BYTES])
        return json.dumps({"title": match.stem, "text": text[:READ_CHARS] + (" [cut off]" if len(text) > READ_CHARS else "")})

    def use(self, name, arguments):
        try:
            args = json.loads(arguments or "{}") if isinstance(arguments, str) else (arguments or {})
        except ValueError:
            args = {}
        if name == "vault_search":
            return self.search(str(args.get("query", ""))[:200])
        return self.read(str(args.get("note", ""))[:300])
