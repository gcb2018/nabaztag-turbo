"use client";

import { useState, type FormEvent } from "react";
import { Volume2 } from "lucide-react";
import { Button, Card, inputClass, PageTitle, Problem, Quiet } from "@/components/ui";

export default function MessagePage() {
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [sent, setSent] = useState("");
  const [error, setError] = useState("");

  async function send(event: FormEvent) {
    event.preventDefault();
    if (sending || !text.trim()) return;
    setSending(true);
    setError("");
    setSent("");
    try {
      const response = await fetch("/api/speak", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: text.trim() }),
      });
      if (!response.ok) {
        setError(await response.text());
        return;
      }
      setSent((await response.json()).confirmed ? "The rabbit finished playback." : "Audio sent. Playback unconfirmed.");
      setText("");
    } catch {
      setError("Connection lost. Check whether the rabbit spoke before sending again.");
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="max-w-2xl">
      <PageTitle>Send message</PageTitle>
      <Quiet>The rabbit will read your message aloud right away using its saved voice and speed.</Quiet>
      <Card className="mt-6">
        <form onSubmit={send}>
          <div className="mb-2 flex items-center justify-between">
            <label htmlFor="message" className="font-semibold">Message</label>
            <Quiet>{text.length} / 500</Quiet>
          </div>
          <textarea id="message" rows={5} className={inputClass} maxLength={500}
            placeholder="Dinner’s ready!" disabled={sending} value={text}
            onChange={(e) => { setText(e.target.value); setSent(""); setError(""); }} />
          <Quiet>OpenAI generates the audio. The message stays out of conversation history.</Quiet>
          <div className="mt-5 flex flex-wrap items-center gap-3">
            <Button type="submit" className="flex items-center gap-2" disabled={sending || !text.trim()}>
              <Volume2 size={18} aria-hidden />{sending ? "Sending and playing…" : "Read aloud"}
            </Button>
            <span role="status">{sent}</span>
          </div>
          <Problem text={error} />
        </form>
      </Card>
    </div>
  );
}
