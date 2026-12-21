"use client";

import { inputClass, Quiet } from "@/components/ui";
import { Fieldset, Label, Section, useSettings } from "../form";

export default function Voice() {
  const { data, s, text, num, setMany } = useSettings();
  const provider = data.providers[s.chain_provider];
  return (
    <Section title="Voice & model" intro="Which AI answers, and how it sounds.">
      <Fieldset legend="How it answers">
        <Label text="Engine">
          <select className={inputClass} {...text("engine")}>
            {Object.entries(data.engines).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </Label>
        {s.engine === "realtime" ? (
          <Label text="Model">
            <select className={inputClass} {...text("model")}>
              {Object.entries(data.models).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </Label>
        ) : (
          <>
            <Label text="Provider">
              <select className={inputClass} value={s.chain_provider}
                onChange={(e) => setMany({ chain_provider: e.target.value, chain_model: data.providers[e.target.value].models[0] ?? "" })}>
                {Object.entries(data.providers).map(([value, p]) => <option key={value} value={value}>{p.label}</option>)}
              </select>
            </Label>
            <Label text="Text model">
              {provider.models.length ? (
                <select className={inputClass} {...text("chain_model")}>
                  {provider.models.map((m) => <option key={m}>{m}</option>)}
                </select>
              ) : (
                <input className={inputClass} maxLength={100} placeholder={s.chain_provider === "ollama" ? "llama3.2" : "anthropic/claude-haiku-5.5"} {...text("chain_model")} />
              )}
            </Label>
            <Quiet>
              {provider.key && !provider.has_key
                ? <span className="text-destructive">There is no {provider.key} yet. Add it to ~/.config/nabaztag-turbo/keys.env on the brain&apos;s computer.</span>
                : "Speech-to-text and the voice still use OpenAI. Answers take about as long as voice-to-voice, and cost much less."}
            </Quiet>
          </>
        )}
      </Fieldset>
      <Fieldset legend="How it sounds">
        <Label text="Voice">
          <select className={inputClass} {...text("voice")}>{data.voices.map((v) => <option key={v}>{v}</option>)}</select>
        </Label>
        <Label text="Speed"><input type="range" min={0.7} max={1.3} step={0.05} {...num("speed")} /></Label>
        <Label text="Answers">
          <select className={inputClass} {...text("reply_length")}>{data.reply_lengths.map((v) => <option key={v}>{v}</option>)}</select>
        </Label>
      </Fieldset>
    </Section>
  );
}
