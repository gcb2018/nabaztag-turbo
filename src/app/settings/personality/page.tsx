"use client";

import { inputClass } from "@/components/ui";
import { Fieldset, Label, Section, useSettings } from "../form";

export default function Personality() {
  const { text, num } = useSettings();
  return (
    <Section title="Personality" intro="Who the rabbit is and how it comes across.">
      <Fieldset legend="Character">
        <Label text="Name"><input className={inputClass} maxLength={40} {...text("name")} /></Label>
        <Label text="Who is this rabbit?"><textarea className={inputClass} rows={4} maxLength={3000} {...text("personality")} /></Label>
        <div className="grid grid-cols-3 gap-4">
          <Label text="Humour"><input type="range" min={0} max={10} {...num("humour")} /></Label>
          <Label text="Sass"><input type="range" min={0} max={10} {...num("sass")} /></Label>
          <Label text="Energy"><input type="range" min={0} max={10} {...num("energy")} /></Label>
        </div>
        <Label text="Language"><input className={inputClass} maxLength={200} {...text("language")} /></Label>
      </Fieldset>
      <Fieldset legend="About you">
        <Label text="What should it know about you?"><textarea className={inputClass} rows={3} maxLength={3000} {...text("about_you")} /></Label>
      </Fieldset>
    </Section>
  );
}
