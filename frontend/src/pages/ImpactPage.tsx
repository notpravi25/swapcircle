import React, { useState } from "react";
import { Check } from "lucide-react";
import { CircleParticipant, ImpactStats, NavTab } from "../types/swapcircle";

interface ImpactPageProps {
  participants: CircleParticipant[];
  impact: ImpactStats;
  onNavigate: (tab: NavTab) => void;
}

const RATING_LABELS: Record<number, string> = {
  1: "1 of 5 · Much worse than listed",
  2: "2 of 5 · Slightly worse than listed",
  3: "3 of 5 · Exactly as listed",
  4: "4 of 5 · Better than listed",
  5: "5 of 5 · Like new, exceeded expectations",
};

export const ImpactPage: React.FC<ImpactPageProps> = ({
  participants,
  impact,
  onNavigate,
}) => {
  const [rating, setRating] = useState<number>(3);
  const [submitted, setSubmitted] = useState(false);

  return (
    <div className="space-y-6">
      {/* Circle Complete Banner (PDF Page 5) */}
      <section className="rounded-3xl bg-[#DDE8D9] border border-[#C7D8C2] p-6 sm:p-8 flex items-center gap-5">
        <div className="w-12 h-12 rounded-full bg-white text-[#2B4026] flex items-center justify-center shrink-0 shadow-xs">
          <Check className="w-6 h-6" />
        </div>
        <div className="space-y-1">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-[#2B4026]">
            Circle #1042 · Closed
          </div>
          <h1 className="font-display text-2xl sm:text-3xl font-bold text-[#2A2226]">
            Circle complete
          </h1>
          <p className="text-sm text-[#3E4F3A]">
            Three items found new homes and nobody spent a rupee. Rate what you
            received to help the next circle.
          </p>
        </div>
      </section>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        {/* Left: What changed hands + Rate Atomic Habits */}
        <div className="lg:col-span-7 space-y-6">
          <div className="bg-white rounded-2xl border border-[#EAE0D5] p-6 space-y-4">
            <h2 className="font-display text-xl font-bold text-[#2A2226]">
              What changed hands
            </h2>
            <div className="space-y-2.5">
              {participants.map((p, idx) => {
                const next = participants[(idx + 1) % participants.length];
                return (
                  <div
                    key={p.user_id}
                    className="rounded-xl bg-[#FAF5EF] border border-[#EDE4D8] px-4 py-3 flex items-center justify-between gap-3 text-sm"
                  >
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="font-semibold text-[#2A2226]">
                        {p.display_name}
                      </span>
                      <span className="text-[#8B7D83]">→</span>
                      <span className="font-semibold text-[#2A2226]">
                        {next.display_name}
                      </span>
                      <span className="text-[#5E5258]">
                        · {p.offered_item.item_name}
                      </span>
                    </div>
                    <span className="px-2.5 py-0.5 rounded-full bg-[#DDE8D9] text-[#2B4026] text-[11px] font-medium shrink-0">
                      Received
                    </span>
                  </div>
                );
              })}
            </div>
          </div>

          <div className="bg-white rounded-2xl border border-[#EAE0D5] p-6 space-y-4">
            <div className="space-y-1">
              <h2 className="font-display text-xl font-bold text-[#2A2226]">
                Rate Atomic Habits
              </h2>
              <p className="text-xs text-[#6E6067]">
                How did the condition match Meera&apos;s listing, which said 3 of
                5?
              </p>
            </div>

            <div className="flex items-center gap-2">
              {[1, 2, 3, 4, 5].map((num) => (
                <button
                  key={num}
                  type="button"
                  onClick={() => {
                    setRating(num);
                    setSubmitted(true);
                  }}
                  className={`w-10 h-10 rounded-xl text-sm font-semibold border transition-colors cursor-pointer ${
                    rating === num
                      ? "bg-[#5C3B5E] text-white border-[#5C3B5E]"
                      : "bg-white text-[#5E5258] border-[#DDD2C7] hover:bg-[#FAF5EF]"
                  }`}
                >
                  {num}
                </button>
              ))}
            </div>

            <p className="text-xs font-medium text-[#2A2226]">
              {RATING_LABELS[rating]}
              {submitted && (
                <span className="ml-2 text-[#2B4026]">· Saved</span>
              )}
            </p>
          </div>
        </div>

        {/* Right: Your impact so far */}
        <div className="lg:col-span-5 bg-white rounded-2xl border border-[#EAE0D5] p-6 space-y-5">
          <h2 className="font-display text-xl font-bold text-[#2A2226]">
            Your impact so far
          </h2>

          <div className="flex items-center gap-4">
            <div className="relative w-24 h-24 shrink-0 flex items-center justify-center">
              <svg className="w-24 h-24 -rotate-90" viewBox="0 0 100 100">
                <circle
                  cx="50"
                  cy="50"
                  r="40"
                  fill="none"
                  stroke="#EAE0D5"
                  strokeWidth="10"
                />
                <circle
                  cx="50"
                  cy="50"
                  r="40"
                  fill="none"
                  stroke="#6A8562"
                  strokeWidth="10"
                  strokeDasharray="251.2"
                  strokeDashoffset="48"
                  strokeLinecap="round"
                />
              </svg>
              <div className="absolute inset-0 flex flex-col items-center justify-center text-center">
                <span className="text-lg font-bold leading-none text-[#2A2226]">
                  {impact.estimated_co2_saved_kg}
                </span>
                <span className="text-[10px] text-[#7E7177] mt-0.5">
                  kg CO₂ saved*
                </span>
              </div>
            </div>

            <div className="grid grid-cols-2 gap-2.5 flex-1">
              <div className="rounded-xl bg-[#EAE3F2] p-3">
                <div className="text-xl font-bold text-[#3B263D]">
                  {impact.items_reused}
                </div>
                <div className="text-xs text-[#5E5258]">Items reused</div>
              </div>
              <div className="rounded-xl bg-[#E2ECE0] p-3">
                <div className="text-xl font-bold text-[#2B4026]">
                  {impact.circles_closed}
                </div>
                <div className="text-xs text-[#5E5258]">Circles closed</div>
              </div>
            </div>
          </div>

          <p className="text-xs text-[#6E6067] leading-relaxed">
            This circle added about 4 kg of CO₂ savings,{" "}
            <strong className="font-medium text-[#2A2226]">
              an estimate based on the category of each item.
            </strong>
          </p>

          <div className="flex flex-wrap gap-2.5 pt-1">
            <button
              type="button"
              onClick={() => onNavigate("my-items")}
              className="px-5 py-2.5 rounded-full bg-[#5C3B5E] text-white text-sm font-medium hover:bg-[#4B2F4D] transition-colors cursor-pointer"
            >
              Start a new circle
            </button>
            <button
              type="button"
              onClick={() => onNavigate("home")}
              className="px-5 py-2.5 rounded-full bg-white border border-[#D8CBBF] text-sm font-medium text-[#2A2226] hover:bg-[#FAF5EF] transition-colors cursor-pointer"
            >
              Back home
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
