"""The notes vault: read-only, and only the folders chosen on the Settings page."""

import json

import pytest

from turbo import server
from turbo.vault import Vault, approved_root, is_vault, subfolders
from test_turbo import rabbit, talk, until  # noqa: F401  (rabbit is a fixture)


@pytest.fixture(autouse=True)
def allowed_vault(tmp_path, monkeypatch):
    monkeypatch.setenv("TURBO_VAULT_DIR", str(tmp_path / "vault"))


def make_vault(root):
    (root / ".obsidian").mkdir(parents=True)
    (root / "Home").mkdir()
    (root / "Home" / "Boiler.md").write_text("---\ntype: note\n---\n# Boiler\nThe boiler is in the attic. Service in March.")
    (root / "Home" / "Garden.md").write_text("Plant tulips in October.")
    (root / "Work").mkdir()
    (root / "Work" / "Client secrets.md").write_text("The boiler contract with the client is confidential.")
    (root / ".obsidian" / "boiler.md").write_text("hidden boiler")
    (root / "Home" / "outside").symlink_to(root / "Work")
    return root


def test_only_chosen_folders_are_readable(tmp_path):
    v = Vault(make_vault(tmp_path / "vault"), ["Home"])
    found = json.loads(v.search("boiler"))["notes"]
    assert [n["title"] for n in found] == ["Boiler"] and "attic" in found[0]["snippet"]
    note = json.loads(v.read("Boiler"))
    assert note["text"].startswith("# Boiler") and "type: note" not in note["text"]
    for sneaky in ("Client secrets", "Work/Client secrets", "../Work/Client secrets", "Home/outside/Client secrets"):
        assert "error" in json.loads(v.read(sneaky))
    assert json.loads(Vault(tmp_path / "vault", ["."]).search("contract"))["notes"][0]["title"] == "Client secrets"
    assert "error" in json.loads(v.search("  "))


def test_folders_to_choose_from(tmp_path):
    root = make_vault(tmp_path / "vault")
    assert is_vault(root) and not is_vault(tmp_path)
    assert subfolders(root) == ["Home", "Work"]


async def test_the_page_lists_folders_of_a_vault_only(rabbit, tmp_path):
    client, _ = rabbit
    root = make_vault(tmp_path / "vault")
    ok = await (await client.get("/api/vault/folders", params={"path": str(root)})).json()
    assert ok == {"ok": True, "folders": ["Home", "Work"]}
    for path in (str(make_vault(tmp_path / "other")), str(tmp_path), "/etc", "relative"):
        assert (await (await client.get("/api/vault/folders", params={"path": path})).json())["ok"] is False


async def test_the_rabbit_reads_the_vault_when_switched_on(rabbit, tmp_path):
    client, fake = rabbit
    root = make_vault(tmp_path / "vault")
    await client.put("/api/settings", json={"memory": False, "vault": {"on": True, "path": str(root), "folders": ["Home"]}},
                     headers=client.origin)
    fake.note, fake.note_tool = '{"query": "boiler"}', "vault_search"
    ws = await client.ws_connect("/ws", headers=client.origin)
    await talk(ws)
    await until(ws, {"state": "done"})
    session = fake.got[0]["session"]
    assert {"vault_search", "vault_read"} <= {t["name"] for t in session["tools"]} and "# Notes vault" in session["instructions"]
    told = next(e["item"]["output"] for e in fake.got
                if e["type"] == "conversation.item.create" and e["item"]["type"] == "function_call_output")
    assert json.loads(told)["notes"][0]["title"] == "Boiler" and "confidential" not in told


async def test_no_vault_tools_without_chosen_folders(rabbit, tmp_path):
    client, fake = rabbit
    root = make_vault(tmp_path / "vault")
    await client.put("/api/settings", json={"memory": False, "vault": {"on": True, "path": str(root), "folders": []}},
                     headers=client.origin)
    ws = await client.ws_connect("/ws", headers=client.origin)
    await talk(ws)
    await until(ws, {"state": "done"})
    assert "vault_search" not in {t["name"] for t in fake.got[0]["session"]["tools"]}


def test_vault_location_comes_from_the_host(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert approved_root("~/vault/") == tmp_path / "vault"
    assert approved_root(str(tmp_path / "vault")) == tmp_path / "vault"
    assert approved_root("/vault") is None
    monkeypatch.delenv("TURBO_VAULT_DIR")
    assert str(approved_root("/vault")) == "/vault"
    assert approved_root("~/another") is None
