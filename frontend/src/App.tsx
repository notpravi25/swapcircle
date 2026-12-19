import React, { useState } from "react";
import { Navbar } from "./components/layout/Navbar";
import {
  INITIAL_CHAT_MESSAGES,
  INITIAL_CIRCLE_PARTICIPANTS,
  INITIAL_IMPACT,
  INITIAL_LISTINGS,
  INITIAL_WANTED_CANDIDATES,
} from "./mocks/circleData";
import { CirclesPage } from "./pages/CirclesPage";
import { ExchangePage } from "./pages/ExchangePage";
import { HomePage } from "./pages/HomePage";
import { ImpactPage } from "./pages/ImpactPage";
import { MyItemsPage } from "./pages/MyItemsPage";
import {
  ChatMessage,
  CircleParticipant,
  ImpactStats,
  NavTab,
  UserListing,
  WantedCandidate,
} from "./types/swapcircle";

const CONDITION_LABELS: Record<number, string> = {
  1: "Usable with defects",
  2: "Fair",
  3: "Fair",
  4: "Good",
  5: "Like new",
};

export function App() {
  const [activeTab, setActiveTab] = useState<NavTab>("home");
  const [listings, setListings] = useState<UserListing[]>(INITIAL_LISTINGS);
  const [wantedCandidates, setWantedCandidates] = useState<WantedCandidate[]>(
    INITIAL_WANTED_CANDIDATES
  );
  const [participants, setParticipants] = useState<CircleParticipant[]>(
    INITIAL_CIRCLE_PARTICIPANTS
  );
  const [messages, setMessages] = useState<ChatMessage[]>(INITIAL_CHAT_MESSAGES);
  const [impact, setImpact] = useState<ImpactStats>(INITIAL_IMPACT);

  const handleAddListing = (
    name: string,
    condition: 1 | 2 | 3 | 4 | 5,
    notes: string
  ) => {
    const newItem: UserListing = {
      item_id: `item-${Date.now()}`,
      item_name: name,
      category: "Home",
      condition,
      condition_label: CONDITION_LABELS[condition],
      notes,
      availability_status: "Available",
      icon_key: "lamp",
      tint: "sand",
    };
    setListings((prev) => [newItem, ...prev]);
  };

  const handleToggleWanted = (id: string) => {
    setWantedCandidates((prev) =>
      prev.map((item) =>
        item.id === id ? { ...item, selected: !item.selected } : item
      )
    );
  };

  const handleAcceptParticipant = (userId: string) => {
    setParticipants((prev) =>
      prev.map((p) =>
        p.user_id === userId ? { ...p, acceptance_status: "accepted" } : p
      )
    );
  };

  const handleConfirmHandoverSelf = () => {
    setParticipants((prev) =>
      prev.map((p) => ({
        ...p,
        handover_confirmation: true,
        receipt_confirmation: true,
      }))
    );
    setImpact((prev) => ({
      estimated_co2_saved_kg: prev.estimated_co2_saved_kg + 4,
      items_reused: prev.items_reused + 1,
      circles_closed: prev.circles_closed + 1,
    }));
    setActiveTab("impact");
  };

  const handleCancelCircle = () => {
    setParticipants(INITIAL_CIRCLE_PARTICIPANTS);
    setActiveTab("circles");
  };

  const handleSendMessage = (text: string) => {
    const nextMsg: ChatMessage = {
      message_id: `m-${Date.now()}`,
      sender_name: "You",
      is_self: true,
      message_text: text,
      created_at: new Date().toLocaleTimeString([], {
        hour: "2-digit",
        minute: "2-digit",
      }),
    };
    setMessages((prev) => [...prev, nextMsg]);
  };

  return (
    <div className="min-h-screen flex flex-col bg-[#FAF5EF]">
      <Navbar activeTab={activeTab} onSelectTab={setActiveTab} />

      <main className="flex-1 max-w-5xl w-full mx-auto px-4 sm:px-6 py-8">
        {activeTab === "home" && (
          <HomePage
            listings={listings}
            impact={impact}
            onNavigate={setActiveTab}
          />
        )}

        {activeTab === "my-items" && (
          <MyItemsPage
            listings={listings}
            wantedCandidates={wantedCandidates}
            onAddListing={handleAddListing}
            onToggleWanted={handleToggleWanted}
            onNavigate={setActiveTab}
          />
        )}

        {activeTab === "circles" && (
          <CirclesPage
            participants={participants}
            onReviewAndAccept={() => setActiveTab("exchange")}
            onNavigate={setActiveTab}
          />
        )}

        {activeTab === "exchange" && (
          <ExchangePage
            participants={participants}
            messages={messages}
            onAcceptSelf={() => handleAcceptParticipant("u-you")}
            onSimulateKabirAccept={() => handleAcceptParticipant("u-kabir")}
            onConfirmHandoverSelf={handleConfirmHandoverSelf}
            onCancelCircle={handleCancelCircle}
            onSendMessage={handleSendMessage}
          />
        )}

        {activeTab === "impact" && (
          <ImpactPage
            participants={participants}
            impact={impact}
            onNavigate={setActiveTab}
          />
        )}
      </main>
    </div>
  );
}

export default App;
