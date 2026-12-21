"use client";

import { inputClass, Quiet } from "@/components/ui";
import { checkbox, Fieldset, Label, Section, useSettings } from "../form";

export default function Rabbit() {
  const { s, set, check } = useSettings();
  return (
    <Section title="The rabbit" intro="The real rabbit: its button and microphones.">
      <Fieldset legend="Listening">
        <Label text="Short beep when it starts listening (talk after the beep)" check><input type="checkbox" className={checkbox} {...check("listen_beep")} /></Label>
        <Label text="Microphone sensitivity">
          <select className={inputClass} value={s.mic_boost} onChange={(e) => set("mic_boost", Number(e.target.value))}>
            <option value={3}>Highest (+29 dB, as it came)</option>
            <option value={2}>High (+20 dB)</option>
            <option value={1}>Medium (+13 dB)</option>
            <option value={0}>Low (0 dB)</option>
          </select>
        </Label>
        <Quiet>Lower it if recordings sound loud and distorted on the Logs page (&quot;peak 0 dB&quot; every time).</Quiet>
      </Fieldset>
    </Section>
  );
}
