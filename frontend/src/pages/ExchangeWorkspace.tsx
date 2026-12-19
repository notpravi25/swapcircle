import { useState } from "react";
import type { ChatMessage, CircleParticipant } from "../types/swapcircle";
import { Heading, panel, field, button, secondary } from "./WorkspacePages";

export type ExchangePhase = "proposed" | "availability" | "reserved" | "handover" | "completed" | "cancelled" | "disputed";
export interface DemoExchange {
  participants: CircleParticipant[];
  phase: ExchangePhase;
  messages: ChatMessage[];
}

export function ExchangeWorkspace({ exchange, onChange, onReport }: {
  exchange: DemoExchange; onChange: (e: DemoExchange) => void; onReport: () => void;
}) {
  const [draft, setDraft] = useState("");
  const [attachment, setAttachment] = useState("");
  const { participants, phase, messages } = exchange;
  const updateParticipant = (id: string, patch: Partial<CircleParticipant>) => {
    const next = participants.map(p => p.user_id === id ? { ...p, ...patch } : p);
    let nextPhase = phase;
    if (next.some(p => p.acceptance_status === "rejected")) nextPhase = "cancelled";
    else if (phase === "proposed" && next.every(p => p.acceptance_status === "accepted")) nextPhase = "availability";
    else if (phase === "availability" && next.every(p => p.availability_confirmation)) nextPhase = "reserved";
    else if (phase === "reserved" || phase === "handover") {
      if (next.every(p => p.handover_confirmation && p.receipt_confirmation)) nextPhase = "completed";
      else if (next.some(p => p.handover_confirmation || p.receipt_confirmation)) nextPhase = "handover";
    }
    onChange({ ...exchange, participants: next, phase: nextPhase });
  };
  const send = () => {
    if (!draft.trim() && !attachment) return;
    onChange({ ...exchange, messages: [...messages, {
      message_id: `m-${Date.now()}`, sender_name: "You", is_self: true,
      message_text: [draft.trim(), attachment && `Image: ${attachment}`].filter(Boolean).join(" · "),
      created_at: new Date().toLocaleTimeString(),
    }] });
    setDraft(""); setAttachment("");
  };
  const steps: { label: string; phases: ExchangePhase[] }[] = [
    { label: "Proposed", phases: ["proposed"] },
    { label: "Availability confirmation", phases: ["availability"] },
    { label: "Reserved", phases: ["reserved"] },
    { label: "Handover", phases: ["handover"] },
    { label: "Completed", phases: ["completed"] },
  ];
  const index = steps.findIndex(s => s.phases.includes(phase));
  return <div className="space-y-6"><Heading title="Exchange progress">Interactive demonstration. Other participants’ actions are simulated here.</Heading>
    <section className={panel}><h2 className="text-xl font-bold">Status · {phase}</h2>
      <ol className="flex flex-wrap gap-2">{steps.map((s, i) => <li key={s.label} className={i <= index ? button : secondary}>{s.label}</li>)}</ol>
      {!(["completed", "cancelled", "disputed"] as ExchangePhase[]).includes(phase) && <button className={secondary} onClick={() => onChange({ ...exchange, phase: phase === "handover" ? "disputed" : "cancelled" })}>{phase === "handover" ? "Report handover problem" : "Cancel exchange"}</button>}
      {phase === "disputed" && <button className={secondary} onClick={onReport}>Open report form</button>}
    </section>
    <section className={panel}><h2 className="text-xl font-bold">Participants</h2>
      {participants.map(p => <article key={p.user_id} className="space-y-2 rounded-xl bg-[#FAF5EF] p-4">
        <h3 className="font-semibold">{p.display_name}</h3>
        <p className="text-sm">Gives {p.offered_item.item_name} · Receives {p.received_item.item_name}</p>
        <p className="text-xs">Acceptance: {p.acceptance_status} · Availability: {p.availability_confirmation ? "Confirmed" : "Pending"} · Handover: {p.handover_confirmation ? "Confirmed" : "Pending"} · Receipt: {p.receipt_confirmation ? "Confirmed" : "Pending"}</p>
        <div className="flex flex-wrap gap-2">
          {phase === "proposed" && p.acceptance_status === "pending" && <>
            <button className={button} onClick={() => updateParticipant(p.user_id, { acceptance_status: "accepted" })}>{p.user_id === "u-you" ? "Accept" : `Simulate ${p.display_name} accepts`}</button>
            {p.user_id === "u-you" && <button className={secondary} onClick={() => updateParticipant(p.user_id, { acceptance_status: "rejected" })}>Reject</button>}
          </>}
          {phase === "availability" && !p.availability_confirmation && <button className={button} onClick={() => updateParticipant(p.user_id, { availability_confirmation: true })}>{p.user_id === "u-you" ? "Confirm availability" : `Simulate ${p.display_name} confirms availability`}</button>}
          {(phase === "reserved" || phase === "handover") && <>
            {!p.handover_confirmation && <button className={button} onClick={() => updateParticipant(p.user_id, { handover_confirmation: true })}>{p.user_id === "u-you" ? "Confirm handover" : `Simulate ${p.display_name} handover`}</button>}
            {!p.receipt_confirmation && <button className={secondary}
              disabled={!participants.some(sender => sender.offered_item.item_id === p.received_item.item_id && sender.handover_confirmation)}
              onClick={() => updateParticipant(p.user_id, { receipt_confirmation: true })}>{p.user_id === "u-you" ? "Confirm receipt" : `Simulate ${p.display_name} receipt`}</button>}
          </>}
        </div>
      </article>)}
    </section>
    {(phase === "reserved" || phase === "handover" || phase === "completed") && <section className={panel}>
      <h2 className="text-xl font-bold">Exchange chat</h2>
      {messages.map(m => <p key={m.message_id} className="rounded-xl bg-[#FAF5EF] p-3 text-sm"><strong>{m.sender_name}</strong> · {m.message_text}</p>)}
      {phase !== "completed" && <form onSubmit={e => { e.preventDefault(); send(); }} className="space-y-2">
        <label className="block text-sm">Message<input className={field} value={draft} onChange={e => setDraft(e.target.value)} /></label>
        <label className="block text-sm">Image attachment (demo filename)<input className={field} type="file" accept="image/*" onChange={e => setAttachment(e.target.files?.[0]?.name ?? "")} /></label>
        <button className={button}>Send</button>
      </form>}
    </section>}
  </div>;
}

export function MatchesWorkspace({ onStart }: { onStart: (size: number) => void }) {
  const examples = [
    { size: 2, text: "You give headphones and receive a book." },
    { size: 3, text: "You give headphones to Kabir, Kabir gives a bottle to Meera, and Meera gives a book to you." },
    { size: 4, text: "A four-person circle adds Isha, who offers a jacket." },
  ];
  return <div className="space-y-6"><Heading title="Circle suggestions">Sample matches for direct and circular exchanges.</Heading>
    {examples.map(e => <article className={panel} key={e.size}><h2 className="text-xl font-bold">{e.size}-person exchange</h2><p className="text-sm">{e.text}</p><button className={button} onClick={() => onStart(e.size)}>Review circle</button></article>)}
  </div>;
}
