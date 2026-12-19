import React, { useState } from "react";
import { Check, Lock, Send } from "lucide-react";
import { ChatMessage, CircleParticipant } from "../types/swapcircle";

interface ExchangePageProps {
  participants: CircleParticipant[];
  messages: ChatMessage[];
  onAcceptSelf: () => void;
  onSimulateKabirAccept: () => void;
  onConfirmHandoverSelf: () => void;
  onCancelCircle: () => void;
  onSendMessage: (text: string) => void;
}

const QUICK_REPLIES = [
  "Works for me",
  "Can we meet at noon?",
  "Is the book highlighted?",
];

export const ExchangePage: React.FC<ExchangePageProps> = ({
  participants,
  messages,
  onAcceptSelf,
  onSimulateKabirAccept,
  onConfirmHandoverSelf,
  onCancelCircle,
  onSendMessage,
}) => {
  const [draft, setDraft] = useState("");
  const allAccepted = participants.every((p) => p.acceptance_status === "accepted");
  const you = participants.find((p) => p.user_id === "u-you")!;
  const kabir = participants.find((p) => p.user_id === "u-kabir")!;

  const currentStep = allAccepted
    ? you.handover_confirmation
      ? 4
      : 2
    : 1;

  const handleChatSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!draft.trim()) return;
    onSendMessage(draft.trim());
    setDraft("");
  };

  return (
    <div className="space-y-6">
      {/* Top Banner (PDF Page 4) */}
      <section className="rounded-3xl bg-[#F5E4D6] border border-[#EAD4C2] p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="space-y-1">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-[#8E4322]">
            Circle #1042
          </div>
          <h1 className="font-display text-2xl sm:text-3xl font-bold text-[#2A2226]">
            {allAccepted ? "Ready for handover" : "Your turn to accept"}
          </h1>
          <p className="text-sm text-[#5E5258]">
            {allAccepted
              ? "All three participants accepted. Coordinate meetup and confirm handover."
              : "Meera has accepted. Her Atomic Habits is already reserved for this circle."}
          </p>
        </div>

        <button
          type="button"
          onClick={onCancelCircle}
          className="self-start sm:self-center px-4 py-2 rounded-full border border-[#B89F8D] bg-white/60 text-xs font-medium text-[#2A2226] hover:bg-white transition-colors cursor-pointer"
        >
          Cancel circle
        </button>
      </section>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        {/* Left Column: Acceptance + Reserved Items */}
        <div className="lg:col-span-7 space-y-6">
          <div className="bg-white rounded-2xl border border-[#EAE0D5] p-6 space-y-4">
            <h2 className="font-display text-xl font-bold text-[#2A2226]">
              Acceptance, one by one
            </h2>

            <div className="space-y-3">
              {participants.map((p) => {
                const isAccepted = p.acceptance_status === "accepted";
                return (
                  <div
                    key={p.user_id}
                    className="rounded-2xl bg-[#FAF5EF] border border-[#EDE4D8] p-4 space-y-3"
                  >
                    <div className="flex items-center justify-between gap-3">
                      <div className="flex items-center gap-3">
                        <span className="w-8 h-8 rounded-full bg-[#5C3B5E] text-white text-xs font-bold flex items-center justify-center">
                          {p.initial}
                        </span>
                        <div>
                          <div className="font-semibold text-sm text-[#2A2226]">
                            {p.display_name}
                          </div>
                          <div className="text-xs text-[#6E6067]">
                            Give {p.offered_item.item_name}, get{" "}
                            {p.received_item.item_name}
                          </div>
                        </div>
                      </div>

                      <div className="flex items-center gap-2">
                        <span
                          className={`px-2.5 py-1 rounded-full text-[11px] font-medium ${
                            isAccepted
                              ? "bg-[#DDE8D9] text-[#2B4026]"
                              : "bg-[#F5E0D3] text-[#8E4322]"
                          }`}
                        >
                          {isAccepted ? "Accepted" : "Waiting"}
                        </span>

                        {p.user_id === "u-you" && !isAccepted && (
                          <button
                            type="button"
                            onClick={onAcceptSelf}
                            className="px-3.5 py-1.5 rounded-full bg-[#5C3B5E] text-white text-xs font-medium hover:bg-[#4B2F4D] transition-colors cursor-pointer"
                          >
                            Accept circle
                          </button>
                        )}
                      </div>
                    </div>

                    {p.user_id === "u-kabir" && kabir.acceptance_status === "pending" && (
                      <button
                        type="button"
                        onClick={onSimulateKabirAccept}
                        className="px-3.5 py-1.5 rounded-full bg-[#2B4026] text-white text-xs font-medium hover:bg-[#22331E] transition-colors cursor-pointer"
                      >
                        Simulate: Kabir accepts
                      </button>
                    )}
                  </div>
                );
              })}
            </div>

            {allAccepted && (
              <div className="pt-2">
                <button
                  type="button"
                  onClick={onConfirmHandoverSelf}
                  className="w-full py-2.5 rounded-full bg-[#5C3B5E] text-white text-sm font-medium hover:bg-[#4B2F4D] transition-colors cursor-pointer"
                >
                  Confirm handover &amp; receipt → Complete Circle
                </button>
              </div>
            )}
          </div>

          {/* Reserved Items */}
          <div className="bg-white rounded-2xl border border-[#EAE0D5] p-6 space-y-4">
            <div className="space-y-1">
              <h2 className="font-display text-xl font-bold text-[#2A2226]">
                Reserved items
              </h2>
              <p className="text-xs text-[#6E6067]">
                Items are held for 48 hours from the first acceptance, until Dec
                21 at 09:30. Nobody else can request them in that time.
              </p>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              {participants.map((p) => (
                <div
                  key={p.offered_item.item_id}
                  className="rounded-xl bg-[#EAE3F2]/75 border border-[#DDD3EA] p-3.5 space-y-1"
                >
                  <div className="flex items-center gap-1.5 text-[11px] font-medium text-[#4C3250]">
                    <Lock className="w-3 h-3" /> Reserved
                  </div>
                  <div className="font-semibold text-sm text-[#2A2226]">
                    {p.offered_item.item_name}
                  </div>
                  <div className="text-xs text-[#6E6067]">
                    from {p.display_name === "You" ? "you" : p.display_name}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>

        {/* Right Column: Progress + Circle Chat */}
        <div className="lg:col-span-5 space-y-6">
          <div className="bg-white rounded-2xl border border-[#EAE0D5] p-6 space-y-4">
            <h2 className="font-display text-xl font-bold text-[#2A2226]">
              Progress
            </h2>
            <ol className="space-y-3 text-sm">
              {[
                { step: 1, label: "Circle proposed" },
                { step: 2, label: "All three accepted" },
                { step: 3, label: "Items handed over" },
                { step: 4, label: "Marked complete" },
              ].map((item) => {
                const done = item.step <= currentStep;
                return (
                  <li key={item.step} className="flex items-center gap-3">
                    <span
                      className={`w-6 h-6 rounded-full text-xs font-bold flex items-center justify-center ${
                        done
                          ? "bg-[#2B4026] text-white"
                          : "bg-[#EAE0D5] text-[#6E6067]"
                      }`}
                    >
                      {done ? <Check className="w-3.5 h-3.5" /> : item.step}
                    </span>
                    <span
                      className={
                        done ? "font-semibold text-[#2A2226]" : "text-[#7E7177]"
                      }
                    >
                      {item.label}
                    </span>
                  </li>
                );
              })}
            </ol>
          </div>

          <div className="bg-white rounded-2xl border border-[#EAE0D5] p-6 space-y-4">
            <h2 className="font-display text-xl font-bold text-[#2A2226]">
              Circle chat
            </h2>

            <div className="space-y-2.5 max-h-60 overflow-y-auto pr-1">
              {messages.map((msg) => (
                <div
                  key={msg.message_id}
                  className={`rounded-2xl px-3.5 py-2.5 text-xs space-y-0.5 ${
                    msg.is_self
                      ? "bg-[#F5E0D3] ml-6"
                      : msg.sender_name === "Meera"
                      ? "bg-[#EAE3F2] mr-4"
                      : "bg-[#F2ECE6] ml-4"
                  }`}
                >
                  <div className="font-semibold text-[11px] text-[#5E5258]">
                    {msg.sender_name}
                  </div>
                  <div className="text-[#2A2226] leading-relaxed">
                    {msg.message_text}
                  </div>
                </div>
              ))}
            </div>

            {/* Quick-reply chips from PDF Page 4 */}
            <div className="flex flex-wrap gap-1.5">
              {QUICK_REPLIES.map((chip) => (
                <button
                  key={chip}
                  type="button"
                  onClick={() => onSendMessage(chip)}
                  className="px-3 py-1 rounded-full border border-[#D8CBBF] bg-[#FAF5EF] text-xs text-[#2A2226] hover:bg-[#EFE7DD] transition-colors cursor-pointer"
                >
                  {chip}
                </button>
              ))}
            </div>

            <form onSubmit={handleChatSubmit} className="flex gap-2">
              <input
                type="text"
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                placeholder="Message the circle..."
                className="flex-1 px-3.5 py-2 rounded-full border border-[#DDD2C7] text-xs focus:outline-none focus:ring-2 focus:ring-[#5C3B5E]/30"
              />
              <button
                type="submit"
                aria-label="Send message"
                className="w-9 h-9 rounded-full bg-[#5C3B5E] text-white flex items-center justify-center hover:bg-[#4B2F4D] cursor-pointer"
              >
                <Send className="w-3.5 h-3.5" />
              </button>
            </form>
          </div>
        </div>
      </div>
    </div>
  );
};
