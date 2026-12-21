"use client";

// One form for all settings sections: changes stay while you move between sections, and one Save or Cancel
// covers them all.

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { changed, type Protocol, type Settings, type SettingsState } from "@/lib/settings";
import { usd } from "@/lib/format";
import { Button, PageTitle, Problem, Quiet } from "@/components/ui";

type Form = {
  data: SettingsState;
  s: Settings;
  set: <K extends keyof Settings>(key: K, value: Settings[K]) => void;
  num: (key: keyof Settings) => { value: string; onChange: (e: React.ChangeEvent<HTMLInputElement>) => void };
  text: (key: keyof Settings) => { value: string; onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) => void };
  check: (key: keyof Settings) => { checked: boolean; onChange: (e: React.ChangeEvent<HTMLInputElement>) => void };
  setProtocol: (i: number, p: Partial<Protocol>) => void;
  setMany: (values: Partial<Settings>) => void;
};

const FormContext = createContext<Form | null>(null);

export function useSettings(): Form {
  const form = useContext(FormContext);
  if (!form) throw new Error("useSettings outside the settings form");
  return form;
}

export function Section({ title, intro, children }: { title: string; intro: string; children: ReactNode }) {
  return (
    <div className="grid gap-4">
      <div>
        <h2 className="text-xl font-semibold">{title}</h2>
        <Quiet>{intro}</Quiet>
      </div>
      {children}
    </div>
  );
}

export function Fieldset({ legend, children }: { legend: string; children: ReactNode }) {
  return (
    <fieldset className="m-0 min-w-0 rounded-xl border bg-card px-5 pb-5 pt-4">
      <legend className="px-1.5 font-bold">{legend}</legend>
      {children}
    </fieldset>
  );
}

export function Label({ text, children, check }: { text: string; children: ReactNode; check?: boolean }) {
  return check ? (
    <label className="mb-3 flex items-center gap-2">{children}{text}</label>
  ) : (
    <label className="mb-3 grid gap-1">{text}{children}</label>
  );
}

export const checkbox = "size-5 accent-primary";

export function SettingsForm({ children }: { children: ReactNode }) {
  const [data, setData] = useState<SettingsState | null>(null);
  const [s, setS] = useState<Settings | null>(null);
  const [saved, setSaved] = useState("");
  const [problem, setProblem] = useState("");

  useEffect(() => {
    fetch("/api/settings")
      .then((r) => r.json())
      .then((d: SettingsState) => {
        setData(d);
        setS(d.settings);
        if (!d.has_key) setProblem("There is no OpenAI key yet.");
      })
      .catch(() => setProblem("Couldn't load the settings. Reload the page."));
  }, []);

  const dirty = !!(data && s && changed(s, data.settings));

  // The browser asks before closing or reloading the page with unsaved changes.
  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    addEventListener("beforeunload", warn);
    return () => removeEventListener("beforeunload", warn);
  }, [dirty]);

  const header = (
    <header className="mb-6">
      <PageTitle>Settings</PageTitle>
      {data && <Quiet>Spent today: <output>{usd(data.spent_today)}</output> (our estimate)</Quiet>}
      <Problem text={problem} />
    </header>
  );
  if (!data || !s) return <div className="max-w-3xl">{header}{!problem && <Quiet>Loading the settings…</Quiet>}</div>;

  const setMany = (values: Partial<Settings>) => { setS((old) => ({ ...(old as Settings), ...values })); setSaved(""); };
  const set = <K extends keyof Settings>(key: K, value: Settings[K]) => setMany({ [key]: value } as Partial<Settings>);
  const form: Form = {
    data, s, set, setMany,
    num: (key) => ({
      value: Number.isNaN(s[key] as number) ? "" : String(s[key]),
      onChange: (e) => set(key, e.target.valueAsNumber as never),
    }),
    text: (key) => ({ value: s[key] as string, onChange: (e) => set(key, e.target.value as never) }),
    check: (key) => ({ checked: s[key] as boolean, onChange: (e) => set(key, e.target.checked as never) }),
    setProtocol: (i, p) => set("protocols", s.protocols.map((old, j) => (j === i ? { ...old, ...p } : old))),
  };

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (!dirty) return;
    setSaved("Saving…");
    try {
      const r = await fetch("/api/settings", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(s) });
      const reply = await r.json();
      if (!r.ok) return setSaved(`Not saved: ${reply.error}`);
      setData(reply);
      setS(reply.settings);
      setSaved("Saved. The next chat uses it.");
    } catch {
      setSaved("Not saved: the program isn't running.");
    }
  }

  return (
    <div className="max-w-3xl">
      {header}
      <FormContext.Provider value={form}>
        <form onSubmit={save}>
          {children}
          <footer className="sticky bottom-0 mt-4 flex items-center gap-3 border-t bg-background py-3">
            <Button type="submit" disabled={!dirty}>Save</Button>
            <Button plain disabled={!dirty} onClick={() => { setS(data.settings); setSaved("Changes undone."); }}>Cancel</Button>
            <span role="status">{dirty && !saved.startsWith("Not saved") ? "Unsaved changes" : saved}</span>
          </footer>
        </form>
      </FormContext.Provider>
    </div>
  );
}
