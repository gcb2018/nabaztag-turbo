"use client";

import { inputClass, Quiet } from "@/components/ui";
import { checkbox, Fieldset, Label, Section, useSettings } from "../form";

export default function Privacy() {
  const { num, check } = useSettings();
  return (
    <Section title="Privacy & limits" intro="What is kept, for how long, and how much it may spend.">
      <Fieldset legend="History">
        <Label text="Keep the text of conversations, to learn from" check><input type="checkbox" className={checkbox} {...check("keep_history")} /></Label>
        <Quiet className="mb-3">Text only, on the brain&apos;s computer only. The rabbit hears everyone in the room, so guests end up in it too.</Quiet>
        <Label text="Delete conversations after (days)"><input type="number" className={inputClass} min={1} max={3650} {...num("keep_days")} /></Label>
      </Fieldset>
      <Fieldset legend="Limits">
        <Quiet className="mb-3">The program enforces these itself.</Quiet>
        <Label text="Most to spend per day (USD)"><input type="number" className={inputClass} min={0} max={50} step={0.1} {...num("daily_limit_usd")} /></Label>
        <Label text="Longest chat (minutes)"><input type="number" className={inputClass} min={1} max={55} {...num("chat_minutes")} /></Label>
        <Label text="End the chat after this much silence (seconds)"><input type="number" className={inputClass} min={10} max={600} {...num("idle_seconds")} /></Label>
      </Fieldset>
    </Section>
  );
}
