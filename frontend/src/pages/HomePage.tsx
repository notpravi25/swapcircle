import React from "react";
import { ArrowRight, RefreshCw } from "lucide-react";
import { ImpactStats, NavTab, UserListing } from "../types/swapcircle";
import { ConditionDots } from "../components/common/ConditionDots";
import { ItemIcon } from "../components/common/ItemIcon";

interface HomePageProps {
  listings: UserListing[];
  impact: ImpactStats;
  onNavigate: (tab: NavTab) => void;
}

const TINT_CLASSES: Record<UserListing["tint"], string> = {
  lavender: "bg-[#EAE3F2]",
  peach: "bg-[#F6E3D7]",
  sage: "bg-[#E2ECE0]",
  sand: "bg-[#F2EAE0]",
};

export const HomePage: React.FC<HomePageProps> = ({
  listings,
  impact,
  onNavigate,
}) => {
  return (
    <div className="space-y-8">
      {/* Hero Banner (PDF Page 1) */}
      <section className="rounded-3xl bg-gradient-to-br from-[#EFE7F3] via-[#F4ECEE] to-[#F5E6DC] border border-[#E7DCEB] p-6 sm:p-10 flex flex-col md:flex-row items-center justify-between gap-8">
        <div className="max-w-lg space-y-4">
          <h1 className="font-display text-3xl sm:text-5xl font-bold leading-[1.1] tracking-tight text-[#2A2226]">
            Swap in a <span className="text-[#5C3B5E]">circle.</span>
            <br />
            Spend nothing.
          </h1>
          <p className="text-sm sm:text-base text-[#5E5258] leading-relaxed">
            List what you have, pick what you want. When two people can&apos;t
            swap directly, we find a third whose wants close the loop. No money,
            no waiting for a perfect match.
          </p>
          <div className="flex flex-wrap items-center gap-3 pt-2">
            <button
              type="button"
              onClick={() => onNavigate("circles")}
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-full bg-[#5C3B5E] text-white text-sm font-medium hover:bg-[#4B2F4D] transition-colors cursor-pointer"
            >
              See my circle <ArrowRight className="w-4 h-4" />
            </button>
            <button
              type="button"
              onClick={() => onNavigate("my-items")}
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-full bg-white/80 border border-[#D8CBBF] text-[#2A2226] text-sm font-medium hover:bg-white transition-colors cursor-pointer"
            >
              List an item
            </button>
          </div>
        </div>

        {/* 3-Circle Venn Diagram */}
        <div className="relative w-64 h-56 shrink-0 select-none" aria-hidden="true">
          <div className="absolute top-2 left-2 w-32 h-32 rounded-full bg-[#DE9A78]/55 border border-[#C86D44]/40 flex items-center justify-center">
            <span className="text-xs font-semibold text-[#5B2E1A] -translate-x-2 -translate-y-2">
              You
            </span>
          </div>
          <div className="absolute top-2 right-2 w-32 h-32 rounded-full bg-[#A88CB8]/55 border border-[#5C3B5E]/40 flex items-center justify-center">
            <span className="text-xs font-semibold text-[#3B263D] translate-x-2 -translate-y-2">
              Meera
            </span>
          </div>
          <div className="absolute bottom-1 left-1/2 -translate-x-1/2 w-32 h-32 rounded-full bg-[#9BB694]/60 border border-[#4F6E47]/40 flex items-center justify-center">
            <span className="text-xs font-semibold text-[#2B4026] translate-y-4">
              Kabir
            </span>
          </div>
          <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-8 h-8 rounded-full bg-white shadow-sm border border-[#E5DBD0] flex items-center justify-center text-[#C86D44]">
            <RefreshCw className="w-4 h-4" />
          </div>
        </div>
      </section>

      {/* New Match + Your Impact Row */}
      <section className="grid grid-cols-1 md:grid-cols-12 gap-6">
        <div className="md:col-span-7 bg-white rounded-2xl border border-[#EAE0D5] p-6 flex flex-col justify-between space-y-4">
          <div className="space-y-3">
            <div className="flex items-center gap-2.5 text-xs">
              <span className="px-2.5 py-0.5 rounded-full bg-[#F5E0D3] text-[#9A4C2A] font-medium">
                New match
              </span>
              <span className="text-[#7E7177]">Found today at 09:12</span>
            </div>
            <h2 className="font-display text-2xl font-bold text-[#2A2226]">
              A circle is ready for you
            </h2>
            <div className="flex flex-wrap items-center gap-2 text-xs font-medium">
              <span className="px-3 py-1 rounded-full bg-[#F5E0D3] text-[#5B2E1A]">
                You
              </span>
              <span className="text-[#9E9096]">→</span>
              <span className="px-3 py-1 rounded-full bg-[#DDE8D9] text-[#2B4026]">
                Kabir
              </span>
              <span className="text-[#9E9096]">→</span>
              <span className="px-3 py-1 rounded-full bg-[#E6DFF0] text-[#3B263D]">
                Meera
              </span>
              <span className="text-[#9E9096]">→</span>
              <span className="px-3 py-1 rounded-full bg-[#F5E0D3] text-[#5B2E1A]">
                You
              </span>
            </div>
            <p className="text-sm text-[#5E5258] leading-relaxed">
              You give <strong className="text-[#2A2226]">Wireless Headphones</strong>{" "}
              and receive <strong className="text-[#2A2226]">Atomic Habits</strong>.
              All three people must accept before anything is locked in.
            </p>
          </div>
          <div>
            <button
              type="button"
              onClick={() => onNavigate("circles")}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-full bg-[#5C3B5E] text-white text-sm font-medium hover:bg-[#4B2F4D] transition-colors cursor-pointer"
            >
              Review circle <ArrowRight className="w-4 h-4" />
            </button>
          </div>
        </div>

        <div className="md:col-span-5 bg-white rounded-2xl border border-[#EAE0D5] p-6 flex flex-col justify-between space-y-4">
          <h2 className="font-display text-xl font-bold text-[#2A2226]">
            Your impact
          </h2>
          <div className="flex items-center gap-4">
            {/* CO2 Ring */}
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
                  strokeDashoffset="55"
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
          <p className="text-[11px] text-[#8B7D83]">
            *Estimated CO₂ savings based on item categories.
          </p>
        </div>
      </section>

      {/* Your Listings */}
      <section className="space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="font-display text-2xl font-bold text-[#2A2226]">
            Your listings
          </h2>
          <button
            type="button"
            onClick={() => onNavigate("my-items")}
            className="text-sm font-medium text-[#5C3B5E] hover:underline cursor-pointer"
          >
            Manage items →
          </button>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {listings.map((item) => (
            <div
              key={item.item_id}
              className="bg-white rounded-2xl border border-[#EAE0D5] p-4 flex flex-col justify-between space-y-3"
            >
              <div
                className={`h-24 rounded-xl ${TINT_CLASSES[item.tint]} flex items-center justify-center`}
              >
                <ItemIcon iconKey={item.icon_key} className="w-7 h-7 text-[#4B3F46]" />
              </div>
              <div className="space-y-1.5">
                <h3 className="font-semibold text-sm text-[#2A2226]">
                  {item.item_name}
                </h3>
                <div className="flex items-center gap-2 text-xs text-[#6E6067]">
                  <span>Condition: {item.condition_label}</span>
                  <ConditionDots rating={item.condition} />
                </div>
              </div>
              <div>
                {item.availability_status === "Reserved" ? (
                  <span className="inline-block px-2.5 py-1 rounded-full bg-[#E6DFF0] text-[#4C3250] text-[11px] font-medium">
                    Reserved in circle {item.reserved_circle_code}
                  </span>
                ) : (
                  <span className="inline-block px-2.5 py-1 rounded-full bg-[#DDE8D9] text-[#2B4026] text-[11px] font-medium">
                    {item.availability_status}
                  </span>
                )}
              </div>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
};
