"use client";

import { Button, inputClass, Quiet } from "@/components/ui";
import { checkbox, Fieldset, Label, Section, useSettings } from "../form";

export default function Rules() {
  const { s, set, setProtocol } = useSettings();
  return (
    <Section title="Rules" intro="What it must always do, and fixed routines.">
      <Fieldset legend="Guardrails">
        <Quiet className="mb-3">Rules it is told to put first. The AI follows these as instructions, so they aren&apos;t watertight.</Quiet>
        {s.guardrails.map((g, i) => (
          <div key={i} className="mb-2 grid grid-cols-[1fr_auto] gap-2">
            <input className={inputClass} aria-label="Rule" maxLength={400} value={g}
              onChange={(e) => set("guardrails", s.guardrails.map((old, j) => (j === i ? e.target.value : old)))} />
            <Button plain aria-label="Remove rule" onClick={() => set("guardrails", s.guardrails.filter((_, j) => j !== i))}>Remove</Button>
          </div>
        ))}
        <Button plain onClick={() => set("guardrails", [...s.guardrails, ""])}>Add rule</Button>
      </Fieldset>
      <Fieldset legend="Protocols">
        <Quiet className="mb-3">Fixed routines: when this happens, do that.</Quiet>
        {s.protocols.map((p, i) => (
          <div key={i} className="mb-3 border-t pt-3">
            <Label text="Name"><input className={inputClass} maxLength={60} value={p.name} onChange={(e) => setProtocol(i, { name: e.target.value })} /></Label>
            <Label text="When"><input className={inputClass} maxLength={300} value={p.when} onChange={(e) => setProtocol(i, { when: e.target.value })} /></Label>
            <Label text="Do"><input className={inputClass} maxLength={600} value={p.do} onChange={(e) => setProtocol(i, { do: e.target.value })} /></Label>
            <Label text="Switched on" check><input type="checkbox" className={checkbox} checked={p.enabled} onChange={(e) => setProtocol(i, { enabled: e.target.checked })} /></Label>
            <Button plain aria-label="Remove protocol" onClick={() => set("protocols", s.protocols.filter((_, j) => j !== i))}>Remove</Button>
          </div>
        ))}
        <Button plain onClick={() => set("protocols", [...s.protocols, { name: "", when: "", do: "", enabled: true }])}>Add protocol</Button>
      </Fieldset>
    </Section>
  );
}
