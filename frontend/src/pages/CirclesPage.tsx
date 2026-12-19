import React from "react";
import { ArrowRight, RefreshCw } from "lucide-react";
import { CircleParticipant, NavTab } from "../types/swapcircle";
import { ItemIcon } from "../components/common/ItemIcon";

interface CirclesPageProps {
  participants: CircleParticipant[];
  onReviewAndAccept: () => void;
  onNavigate: (tab: NavTab) => void;
}

const NODE_STYLES: Record<
  CircleParticipant["accent"],
  { bg: string; avatar: string }
> = {
  peach: { bg: "bg-[#F5E0D3]", avatar: "bg-[#5C3B5E]" },
  sage: { bg: "bg-[#DDE8D9]", avatar: "bg-[#2B4026]" },
  lavender: { bg: "bg-[#E6DFF0]", avatar: "bg-[#4C3250]" },
};

export const CirclesPage: React.FC<CirclesPageProps> = ({
  participants,
  onReviewAndAccept,
  onNavigate,
}) => {
  const [you, kabir, meera] = participants;

  const renderParticipantCard = (p: CircleParticipant, giveLabel: string) => {
    const style = NODE_STYLES[p.accent];
    return (
      <div className={`${style.bg} rounded-2xl p-4 space-y-3`}>
        <div className="flex items-center gap-2.5">
          <span
            className={`w-7 h-7 rounded-full ${style.avatar} text-white text-xs font-bold flex items-center justify-center`}
          >
            {p.initial}
          </span>
          <span className="font-semibold text-sm text-[#2A2226]">
            {p.display_name}
          </span>
        </div>

        <div className="bg-white/90 rounded-xl p-3 flex items-center gap-3">
          <ItemIcon iconKey={p.offered_item.icon_key} className="w-5 h-5 text-[#4B3F46]" />
          <div>
            <div className="text-[11px] text-[#7E7177]">{giveLabel}</div>
            <div className="text-sm font-semibold text-[#2A2226]">
              {p.offered_item.item_name}
            </div>
            <div className="text-[11px] text-[#6E6067]">
              Condition {p.offered_item.condition} of 5
            </div>
          </div>
        </div>

        <p className="text-xs text-[#4E4349]">
          {p.display_name} {p.display_name === "You" ? "receive" : "receives"}{" "}
          <strong className="text-[#2A2226]">{p.received_item.item_name}</strong>{" "}
          from {p.received_item.from_name}
        </p>
      </div>
    );
  };

  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <span className="inline-block px-3 py-1 rounded-full bg-[#F5E0D3] text-[#8E4322] text-xs font-medium">
          Circle #1042 · three-way match · no money involved
        </span>
        <h1 className="font-display text-3xl sm:text-4xl font-bold text-[#2A2226]">
          We found a circle for you
        </h1>
        <p className="text-sm sm:text-base text-[#5E5258] max-w-2xl">
          Meera doesn&apos;t want your headphones, and you can&apos;t swap with
          Kabir directly either. Together, the three of you each get exactly what
          you asked for.
        </p>
      </div>

      {/* 3-Way Cycle Diagram */}
      <section className="bg-white rounded-3xl border border-[#EAE0D5] p-6 space-y-5">
        <div className="grid grid-cols-1 md:grid-cols-11 gap-4 items-center">
          <div className="md:col-span-5">{renderParticipantCard(you, "You give")}</div>

          <div className="md:col-span-1 flex flex-col items-center justify-center text-center py-1">
            <ArrowRight className="w-5 h-5 text-[#7E7177] rotate-90 md:rotate-0" />
            <span className="text-[11px] font-medium text-[#6E6067] mt-1">
              Headphones
            </span>
          </div>

          <div className="md:col-span-5">{renderParticipantCard(kabir, "Kabir gives")}</div>
        </div>

        <div className="max-w-md mx-auto">
          {renderParticipantCard(meera, "Meera gives")}
        </div>

        <div className="rounded-xl bg-[#FAF5EF] border border-[#EDE4D8] px-4 py-2.5 flex items-center justify-center gap-2 text-xs text-[#5E5258]">
          <RefreshCw className="w-3.5 h-3.5 text-[#C86D44]" />
          <span>
            <strong className="text-[#2A2226]">Atomic Habits</strong> travels
            from Meera back to you, and the circle closes.
          </span>
        </div>
      </section>

      {/* What happens next + Also possible */}
      <section className="grid grid-cols-1 md:grid-cols-12 gap-6">
        <div className="md:col-span-7 bg-white rounded-2xl border border-[#EAE0D5] p-6 space-y-3">
          <h2 className="font-display text-xl font-bold text-[#2A2226]">
            What happens next
          </h2>
          <ol className="list-decimal list-inside space-y-2 text-sm text-[#5E5258]">
            <li>
              All three of you review the circle and accept. Nobody is committed
              until everyone says yes.
            </li>
            <li>
              The moment someone accepts, the three items are reserved so they
              can&apos;t be offered elsewhere.
            </li>
            <li>
              You hand over your item and collect yours, then each mark it
              received.
            </li>
          </ol>
          <p className="text-xs text-[#7E7177] pt-1">
            If anyone declines or the circle times out after 48 hours, all items
            return to Available.
          </p>
        </div>

        <div className="md:col-span-5 bg-white rounded-2xl border border-[#EAE0D5] p-6 space-y-3">
          <h2 className="font-display text-xl font-bold text-[#2A2226]">
            Also possible
          </h2>
          <div className="rounded-2xl bg-[#EAE3F2]/70 border border-[#DDD3EA] p-4 space-y-1.5">
            <div className="font-semibold text-sm text-[#3B263D]">
              4-person circle
            </div>
            <p className="text-xs text-[#5E5258] leading-relaxed">
              You give Headphones, get Rain Jacket from Isha. Includes you,
              Isha, Meera and Kabir.
            </p>
            <div className="text-[11px] font-medium text-[#6E6067] pt-1">
              More people, slightly longer to arrange
            </div>
          </div>
        </div>
      </section>

      {/* Actions */}
      <div className="flex flex-wrap items-center gap-3">
        <button
          type="button"
          onClick={onReviewAndAccept}
          className="inline-flex items-center gap-2 px-6 py-2.5 rounded-full bg-[#5C3B5E] text-white text-sm font-medium hover:bg-[#4B2F4D] transition-colors cursor-pointer"
        >
          Review and accept <ArrowRight className="w-4 h-4" />
        </button>
        <button
          type="button"
          onClick={() => onNavigate("my-items")}
          className="px-5 py-2.5 rounded-full bg-white border border-[#D8CBBF] text-sm font-medium text-[#2A2226] hover:bg-[#FAF5EF] transition-colors cursor-pointer"
        >
          Not this one
        </button>
      </div>
    </div>
  );
};
