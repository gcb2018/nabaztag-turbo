"use client";

import { useCallback, useEffect, useState } from "react";
import type { SourcesStatus } from "@/lib/settings";
import { Button, cn, inputClass, Quiet } from "@/components/ui";
import { checkbox, Fieldset, Label, Section, useSettings } from "../form";

export default function Knowledge() {
  const { data, text, check } = useSettings();
  return (
    <Section title="Knowledge & memory" intro="What it can look up, and what it remembers between conversations.">
      <Fieldset legend="Looking things up">
        <Label text="Let it search the web for recent things" check><input type="checkbox" className={checkbox} {...check("web_search")} /></Label>
        <Quiet className="mb-3">About 1 to 2 cents per question, counted toward the daily limit. Answers take a few seconds longer.</Quiet>
        <Label text="Country to search from (two letters)"><input className={inputClass} maxLength={2} pattern="[A-Za-z]{2}" {...text("search_country")} /></Label>
      </Fieldset>
      <Fieldset legend="Earlier conversations">
        <Label text="Remember earlier conversations" check><input type="checkbox" className={checkbox} {...check("memory")} /></Label>
        <Quiet>
          After each conversation a short note is written (a fraction of a cent). The next conversations start with
          the notes of the last 30 days, so it can follow up on &quot;last time&quot;. The notes are on the History page.
        </Quiet>
      </Fieldset>
      <Fieldset legend="Notebook">
        <Label text="Keep a notebook" check><input type="checkbox" className={checkbox} {...check("notebook")} /></Label>
        <Quiet>
          {data.notebook
            ? <>Facts someone asks it to remember go in <code>{data.notebook}</code>. Edit or delete lines there (in Obsidian, if it is in your vault); it reads the file at the start of every conversation.</>
            : "The notebook's folder doesn't exist, so there is no notebook."}
        </Quiet>
      </Fieldset>
      <NotesVault />
      <ConnectedSources />
    </Section>
  );
}

const EXAMPLE = `{
  "mcpServers": {
    "notes": { "command": "npx", "args": ["-y", "some-mcp-server"] },
    "wiki": { "url": "https://example.com/mcp", "headers": { "Authorization": "Bearer ..." } }
  }
}`;

function ConnectedSources() {
  const { s, set } = useSettings();
  const [status, setStatus] = useState<SourcesStatus | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async (reload = false) => {
    setBusy(reload);
    try {
      const r = await fetch(reload ? "/api/sources/reload" : "/api/sources", { method: reload ? "POST" : "GET" });
      if (r.ok) setStatus(await r.json());
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const choice = (name: string) => s.mcp[name] ?? { on: false, tools_off: [] };
  const change = (name: string, value: { on: boolean; tools_off: string[] }) => set("mcp", { ...s.mcp, [name]: value });
  const servers = Object.entries(status?.servers ?? {});

  return (
    <Fieldset legend="Connected sources (MCP)">
      <Quiet className="mb-3">
        Tools from MCP servers: a vault, notes, a memory service. Everything a source returns goes to the AI provider
        and can be read aloud to whoever is in the room, so switch on only what you are fine with. New sources start
        switched off.
      </Quiet>
      {status?.problem && <p className="mb-3 text-sm text-destructive">{status.problem}</p>}
      {servers.map(([name, server]) => {
        const c = choice(name);
        return (
          <div key={name} className="mb-3 border-t pt-3">
            <div className="flex flex-wrap items-center gap-2">
              <Label text={`Use ${name}`} check>
                <input type="checkbox" className={checkbox} checked={c.on} onChange={(e) => change(name, { ...c, on: e.target.checked })} />
              </Label>
              <span className={cn("mb-3 rounded-full px-2 py-0.5 text-xs",
                server.state === "connected" ? "bg-muted text-muted-foreground" : "bg-destructive/10 text-destructive")}>
                {server.state === "connected" ? `connected, ${server.tools.length} tools` : server.state}
              </span>
            </div>
            {server.error && <Quiet className="mb-2"><span className="text-destructive">{server.error}</span></Quiet>}
            {server.tools.length > 0 && (
              <ul className="ml-7 grid gap-1">
                {server.tools.map((tool) => (
                  <li key={tool.name}>
                    <label className={cn("flex items-start gap-2 text-sm", !c.on && "opacity-50")}>
                      <input type="checkbox" className="mt-0.5 size-4 accent-primary" disabled={!c.on}
                        checked={!c.tools_off.includes(tool.name)}
                        onChange={(e) => change(name, { ...c, tools_off: e.target.checked
                          ? c.tools_off.filter((t) => t !== tool.name) : [...c.tools_off, tool.name] })} />
                      <span><b className="font-medium">{tool.name}</b>{tool.description && <span className="text-muted-foreground"> · {tool.description}</span>}</span>
                    </label>
                  </li>
                ))}
              </ul>
            )}
          </div>
        );
      })}
      {status && servers.length === 0 && (
        <div className="mb-3">
          <Quiet>No sources yet. Add them to <code>{status.file ?? "mcp.json"}</code> on the brain&apos;s computer, in the same format as Claude Desktop:</Quiet>
          <pre className="my-2 overflow-x-auto rounded-lg bg-muted p-3 text-xs">{EXAMPLE}</pre>
        </div>
      )}
      <Button plain disabled={busy} onClick={() => load(true)}>{busy ? "Connecting…" : "Read mcp.json again"}</Button>
    </Fieldset>
  );
}

function NotesVault() {
  const { s, set } = useSettings();
  const v = s.vault;
  const [folders, setFolders] = useState<string[] | null>(null);
  const [problem, setProblem] = useState("");
  const change = (value: Partial<typeof v>) => set("vault", { ...v, ...value });

  const look = useCallback(async (path: string) => {
    setProblem("");
    if (!path) return setFolders(null);
    const r = await fetch(`/api/vault/folders?${new URLSearchParams({ path })}`);
    const d = await r.json();
    if (d.ok) setFolders(d.folders);
    else { setFolders(null); setProblem(d.error); }
  }, []);
  useEffect(() => { if (v.path) look(v.path); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const toggle = (folder: string, on: boolean) =>
    change({ folders: on ? [...v.folders, folder] : v.folders.filter((f) => f !== folder) });

  return (
    <Fieldset legend="Notes vault">
      <Label text="Let it read notes from an Obsidian vault" check>
        <input type="checkbox" className={checkbox} checked={v.on} onChange={(e) => change({ on: e.target.checked })} />
      </Label>
      <Quiet className="mb-3">
        Read-only: it can search notes and read one, never change them, and only in the folders you tick. What it
        reads goes to the AI provider and can be read aloud, so leave out work, client and private folders.
      </Quiet>
      <div className="mb-3 flex flex-wrap items-end gap-2">
        <label className="grid min-w-60 flex-1 gap-1">Vault folder on the brain&apos;s computer
          <input className={inputClass} placeholder="~/vault" maxLength={300} value={v.path} onChange={(e) => change({ path: e.target.value })} />
        </label>
        <Button plain onClick={() => look(v.path)}>Show folders</Button>
      </div>
      {problem && <p className="mb-3 text-sm text-destructive">{problem}</p>}
      {folders && (
        <div className="mb-1">
          <Quiet className="mb-2">
            {v.folders.length ? `It may read ${v.folders.length} folder${v.folders.length === 1 ? "" : "s"} (with what is inside them).`
              : "No folders ticked, so it reads nothing."}
          </Quiet>
          <ul className="grid max-h-72 gap-1 overflow-y-auto rounded-lg border p-2">
            {folders.map((f) => {
              const byParent = v.folders.some((p) => f.startsWith(p + "/"));  // already included through a parent
              return (
                <li key={f} style={{ paddingLeft: `${f.split("/").length - 1}rem` }}>
                  <label className={cn("flex items-center gap-2 text-sm", (!v.on || byParent) && "opacity-50")}>
                    <input type="checkbox" className="size-4 accent-primary" disabled={!v.on || byParent}
                      checked={byParent || v.folders.includes(f)} onChange={(e) => toggle(f, e.target.checked)} />
                    {f.split("/").pop()}
                  </label>
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </Fieldset>
  );
}
