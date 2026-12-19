import React, { useState } from "react";
import { ArrowRight, Camera, Check } from "lucide-react";
import { NavTab, UserListing, WantedCandidate } from "../types/swapcircle";

interface MyItemsPageProps {
  listings: UserListing[];
  wantedCandidates: WantedCandidate[];
  onAddListing: (name: string, condition: 1 | 2 | 3 | 4 | 5, notes: string) => void;
  onToggleWanted: (id: string) => void;
  onNavigate: (tab: NavTab) => void;
}

const CONDITION_TEXT: Record<number, string> = {
  1: "1 · Usable with defects",
  2: "2 · Fair, visible wear",
  3: "3 · Fair, normal use",
  4: "4 · Good, light wear",
  5: "5 · Like new",
};

const TINT_BADGE: Record<WantedCandidate["tint"], string> = {
  lavender: "bg-[#EAE3F2] text-[#3B263D]",
  peach: "bg-[#F5E0D3] text-[#5B2E1A]",
  sage: "bg-[#DDE8D9] text-[#2B4026]",
  sand: "bg-[#EFE6DC] text-[#5B4F55]",
};

export const MyItemsPage: React.FC<MyItemsPageProps> = ({
  listings,
  wantedCandidates,
  onAddListing,
  onToggleWanted,
  onNavigate,
}) => {
  const [itemName, setItemName] = useState("");
  const [condition, setCondition] = useState<1 | 2 | 3 | 4 | 5>(4);
  const [notes, setNotes] = useState("");
  const [geotagAttached, setGeotagAttached] = useState(false);

  const selectedCount = wantedCandidates.filter((w) => w.selected).length;

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!itemName.trim()) return;
    onAddListing(itemName.trim(), condition, notes.trim() || "No defects noted");
    setItemName("");
    setNotes("");
    setCondition(4);
    setGeotagAttached(false);
  };

  return (
    <div className="space-y-6">
      <div className="space-y-2 max-w-2xl">
        <h1 className="font-display text-3xl sm:text-4xl font-bold text-[#2A2226]">
          What you have, what you want
        </h1>
        <p className="text-sm sm:text-base text-[#5E5258]">
          Offer one or more items and choose up to three you would love in
          return. Every night we look for two other people whose lists close the
          loop with yours.
        </p>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        {/* Left: I'm offering */}
        <div className="lg:col-span-6 bg-white rounded-2xl border border-[#EAE0D5] p-6 space-y-5">
          <h2 className="font-display text-xl font-bold text-[#2A2226]">
            I&apos;m offering
          </h2>

          <div className="space-y-3">
            {listings.slice(0, 3).map((item) => (
              <div
                key={item.item_id}
                className="rounded-xl bg-[#FAF5EF] border border-[#EDE4D8] p-4 flex items-center justify-between gap-3"
              >
                <div>
                  <div className="font-semibold text-sm text-[#2A2226]">
                    {item.item_name}
                  </div>
                  <div className="text-xs text-[#6E6067] mt-0.5">
                    Condition {item.condition} of 5 · {item.notes}
                  </div>
                  {item.availability_status === "Reserved" && (
                    <span className="inline-block mt-2 px-2.5 py-0.5 rounded-full bg-[#E6DFF0] text-[#4C3250] text-[11px] font-medium">
                      Reserved in circle {item.reserved_circle_code}
                    </span>
                  )}
                </div>
                {item.availability_status !== "Reserved" && (
                  <span className="px-2.5 py-1 rounded-full bg-[#DDE8D9] text-[#2B4026] text-[11px] font-medium shrink-0">
                    {item.availability_status}
                  </span>
                )}
              </div>
            ))}
          </div>

          <hr className="border-[#EDE4D8]" />

          <form onSubmit={handleSubmit} className="space-y-4">
            <h3 className="font-semibold text-sm text-[#2A2226]">
              Add another item
            </h3>

            <div className="space-y-1.5">
              <label className="block text-xs font-medium text-[#5E5258]">
                Item name
              </label>
              <input
                type="text"
                value={itemName}
                onChange={(e) => setItemName(e.target.value)}
                placeholder="e.g. Desk lamp"
                className="w-full px-3.5 py-2 rounded-xl border border-[#DDD2C7] bg-white text-sm focus:outline-none focus:ring-2 focus:ring-[#5C3B5E]/30"
              />
            </div>

            <div className="space-y-1.5">
              <label className="block text-xs font-medium text-[#5E5258]">
                Condition rating
              </label>
              <div className="flex items-center gap-2">
                {([1, 2, 3, 4, 5] as const).map((num) => (
                  <button
                    key={num}
                    type="button"
                    onClick={() => setCondition(num)}
                    className={`w-9 h-9 rounded-xl text-sm font-semibold border transition-colors cursor-pointer ${
                      condition === num
                        ? "bg-[#5C3B5E] text-white border-[#5C3B5E]"
                        : "bg-white text-[#5E5258] border-[#DDD2C7] hover:bg-[#FAF5EF]"
                    }`}
                  >
                    {num}
                  </button>
                ))}
              </div>
              <p className="text-xs text-[#7E7177]">{CONDITION_TEXT[condition]}</p>
            </div>

            <div className="space-y-1.5">
              <label className="block text-xs font-medium text-[#5E5258]">
                Notes for the other two people (defects &amp; details)
              </label>
              <textarea
                rows={3}
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                placeholder="Any scratches, missing parts, or how it was used"
                className="w-full px-3.5 py-2 rounded-xl border border-[#DDD2C7] bg-white text-sm focus:outline-none focus:ring-2 focus:ring-[#5C3B5E]/30"
              />
            </div>

            <button
              type="button"
              onClick={() => setGeotagAttached((v) => !v)}
              className={`w-full flex items-center justify-center gap-2 px-3.5 py-2 rounded-xl border border-dashed text-xs font-medium cursor-pointer transition-colors ${
                geotagAttached
                  ? "border-[#4F6E47] bg-[#E2ECE0]/60 text-[#2B4026]"
                  : "border-[#CFC3B8] text-[#5E5258] hover:bg-[#FAF5EF]"
              }`}
            >
              {geotagAttached ? (
                <>
                  <Check className="w-4 h-4" /> Geotagged photo attached (EXIF ready)
                </>
              ) : (
                <>
                  <Camera className="w-4 h-4" /> Attach geotagged item photo
                </>
              )}
            </button>

            <button
              type="submit"
              className="px-5 py-2.5 rounded-full bg-[#5C3B5E] text-white text-sm font-medium hover:bg-[#4B2F4D] transition-colors cursor-pointer"
            >
              Add to my listings
            </button>
          </form>
        </div>

        {/* Right: I'd love to receive */}
        <div className="lg:col-span-6 bg-white rounded-2xl border border-[#EAE0D5] p-6 space-y-5">
          <div className="flex items-center justify-between">
            <h2 className="font-display text-xl font-bold text-[#2A2226]">
              I&apos;d love to receive
            </h2>
            <span className="text-xs font-medium text-[#6E6067]">
              {selectedCount} of 3 chosen
            </span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {wantedCandidates.map((cand) => {
              const disabled = !cand.selected && selectedCount >= 3;
              return (
                <button
                  key={cand.id}
                  type="button"
                  disabled={disabled}
                  onClick={() => onToggleWanted(cand.id)}
                  className={`text-left rounded-2xl p-3.5 border transition-all flex items-start gap-3 cursor-pointer ${
                    cand.selected
                      ? "border-[#5C3B5E] bg-[#F5F0F8]"
                      : disabled
                      ? "border-[#EDE4D8] bg-[#FAF5EF]/60 opacity-55 cursor-not-allowed"
                      : "border-[#EDE4D8] bg-white hover:border-[#CBBDC9]"
                  }`}
                >
                  <span
                    className={`w-9 h-9 rounded-xl flex items-center justify-center font-bold text-sm shrink-0 ${TINT_BADGE[cand.tint]}`}
                  >
                    {cand.initial}
                  </span>
                  <div className="min-w-0">
                    <div className="font-semibold text-sm text-[#2A2226] truncate">
                      {cand.item_name}
                    </div>
                    <div className="text-[11px] text-[#6E6067]">
                      {cand.category} · offered by {cand.owner_name}
                    </div>
                    <div
                      className={`text-[11px] font-medium mt-1.5 ${
                        cand.selected ? "text-[#5C3B5E]" : "text-[#8B7D83]"
                      }`}
                    >
                      {cand.selected ? "Selected" : "Tap to select"}
                    </div>
                  </div>
                </button>
              );
            })}
          </div>

          <p className="text-xs text-[#6E6067] leading-relaxed">
            Choosing more items widens your chances. A circle only forms when
            each person in it gets something they picked.
          </p>

          <button
            type="button"
            onClick={() => onNavigate("circles")}
            className="inline-flex items-center gap-2 px-5 py-2.5 rounded-full bg-[#5C3B5E] text-white text-sm font-medium hover:bg-[#4B2F4D] transition-colors cursor-pointer"
          >
            Find circles <ArrowRight className="w-4 h-4" />
          </button>
        </div>
      </div>
    </div>
  );
};
