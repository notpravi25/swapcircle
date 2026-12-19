import { useEffect, useState } from "react";
import { Navbar } from "./components/layout/Navbar";
import { INITIAL_CHAT_MESSAGES, INITIAL_CIRCLE_PARTICIPANTS, INITIAL_IMPACT, INITIAL_LISTINGS, INITIAL_WANTED_CANDIDATES } from "./mocks/circleData";
import { HomePage } from "./pages/HomePage";
import { DiscoveryWorkspace, ListingsWorkspace } from "./pages/WorkspacePages";
import { ActivityWorkspace, AdminWorkspace, ProfileWorkspace } from "./pages/CommunityWorkspace";
import type { ProfileData, ReportData, ReviewData } from "./pages/CommunityWorkspace";
import { ExchangeWorkspace, MatchesWorkspace } from "./pages/ExchangeWorkspace";
import type { DemoExchange } from "./pages/ExchangeWorkspace";
import type { CircleParticipant, NavTab, UserListing, WantedCandidate } from "./types/swapcircle";

function makeExchange(size: number): DemoExchange {
  const base = INITIAL_CIRCLE_PARTICIPANTS.map(p => ({
    ...p, acceptance_status: "pending" as const, availability_confirmation: false,
    handover_confirmation: false, receipt_confirmation: false,
  }));
  const participants: CircleParticipant[] = size === 2 ? [base[0], base[2]] : size === 4 ? [
    ...base, {
      user_id: "u-isha", display_name: "Isha", initial: "I", accent: "peach",
      offered_item: { item_id: "item-isha", item_name: "Rain Jacket", condition: 4, icon_key: "book" },
      received_item: { item_id: base[0].offered_item.item_id, item_name: base[0].offered_item.item_name, from_name: "You" }, acceptance_status: "pending",
      handover_confirmation: false, receipt_confirmation: false,
    },
  ] : base;
  // Each participant receives the item offered by the preceding participant.
  const linked = participants.map((p, i) => {
    const previous = participants[(i + participants.length - 1) % participants.length];
    return { ...p, received_item: { item_id: previous.offered_item.item_id, item_name: previous.offered_item.item_name, from_name: previous.display_name } };
  });
  // Three-person example follows the original You → Kabir → Meera → You order.
  const ordered = size === 3 ? base : linked;
  return { participants: ordered, phase: "proposed", messages: size === 3 ? INITIAL_CHAT_MESSAGES : [] };
}

const tabs: NavTab[] = ["home", "my-items", "discover", "circles", "exchange", "impact", "activity", "profile", "admin"];
function currentTab(): NavTab {
  const value = window.location.hash.slice(1) as NavTab;
  return tabs.includes(value) ? value : "home";
}
export function App() {
  const [tab, updateTab] = useState<NavTab>(currentTab);
  useEffect(() => {
    const handleHash = () => updateTab(currentTab());
    window.addEventListener("hashchange", handleHash);
    return () => window.removeEventListener("hashchange", handleHash);
  }, []);
  const setTab = (next: NavTab) => { window.location.hash = next; updateTab(next); };
  const [listings, setListings] = useState<UserListing[]>(INITIAL_LISTINGS.map(i => i.availability_status === "Reserved" ? { ...i, availability_status: "Available", reserved_circle_code: undefined } : i));
  const [candidates, setCandidates] = useState<WantedCandidate[]>(INITIAL_WANTED_CANDIDATES.map((c, i) => ({ ...c, distance_km: [4, 8, 12, 18, 24, 32][i], condition: [3, 4, 4, 5, 4, 3][i] })));
  const [exchange, setExchange] = useState<DemoExchange>(() => makeExchange(3));
  const [impact, setImpact] = useState(INITIAL_IMPACT);
  const [profile, setProfile] = useState<ProfileData>({ name: "You", bio: "", locality: "" });
  const [reports, setReports] = useState<ReportData[]>([]);
  const [review, setReview] = useState<ReviewData | null>(null);
  const [notifications, setNotifications] = useState([{ text: "A sample circle is ready to review.", read: false }]);
  const saveListing = (item: UserListing) => setListings(prev => prev.some(i => i.item_id === item.item_id) ? prev.map(i => i.item_id === item.item_id ? item : i) : [item, ...prev]);
  const changeExchange = (next: DemoExchange) => {
    if (next.phase === "reserved" && exchange.phase !== "reserved") {
      setListings(prev => prev.map(i => i.item_id === next.participants[0].offered_item.item_id
        ? { ...i, availability_status: "Reserved", reserved_circle_code: "#1042" } : i));
    }
    if (next.phase === "cancelled") {
      setListings(prev => prev.map(i => i.availability_status === "Reserved" && i.reserved_circle_code === "#1042"
        ? { ...i, availability_status: "Available", reserved_circle_code: undefined } : i));
    }
    if (next.phase === "completed" && exchange.phase !== "completed") {
      setImpact(prev => ({ estimated_co2_saved_kg: prev.estimated_co2_saved_kg + 4, items_reused: prev.items_reused + next.participants.length, circles_closed: prev.circles_closed + 1 }));
      setListings(prev => prev.map(i => i.item_id === next.participants[0].offered_item.item_id ? { ...i, availability_status: "Exchanged", reserved_circle_code: undefined } : i));
      setNotifications(prev => [{ text: "Circle completed. You can review your exchange.", read: false }, ...prev]);
    }
    setExchange(next);
  };
  const startExchange = (size: number) => {
    setListings(prev => prev.map(i => i.availability_status === "Reserved" && i.reserved_circle_code === "#1042" ? { ...i, availability_status: "Available", reserved_circle_code: undefined } : i));
    setExchange(makeExchange(size)); setReview(null); setTab("exchange");
  };
  const toggleCandidate = (id: string) => setCandidates(prev => prev.map(c => c.id === id ? { ...c, selected: !c.selected } : c));
  return <div className="min-h-screen flex flex-col bg-[#FAF5EF]">
    <Navbar activeTab={tab} onSelectTab={setTab} hasUnreadMatch={notifications.some(n => !n.read)} />
    <main className="flex-1 max-w-5xl w-full mx-auto px-4 sm:px-6 py-8">
      {tab === "home" && <HomePage listings={listings} impact={impact} exchange={exchange} onNavigate={setTab} />}
      {tab === "my-items" && <ListingsWorkspace listings={listings} onSave={saveListing}
        onRemove={id => setListings(prev => prev.filter(i => i.item_id !== id))}
        onAvailability={id => setListings(prev => prev.map(i => i.item_id === id ? { ...i, availability_status: i.availability_status === "Available" ? "Unavailable" : "Available" } : i))} />}
      {tab === "discover" && <DiscoveryWorkspace candidates={candidates} onSelect={toggleCandidate} />}
      {tab === "circles" && <MatchesWorkspace onStart={startExchange} />}
      {tab === "exchange" && <ExchangeWorkspace exchange={exchange} onChange={changeExchange} onReport={() => setTab("activity")} />}
      {tab === "impact" && <div className="space-y-4"><h1 className="text-3xl font-bold">Your impact</h1><p>{impact.items_reused} items reused · {impact.circles_closed} circles closed</p><p>Estimated CO₂ savings {impact.estimated_co2_saved_kg} kg</p>
        {exchange.phase === "completed" && <section className="rounded-2xl bg-white p-5 space-y-2"><h2 className="text-xl font-bold">Circle complete</h2>{exchange.participants.map(p => <p key={p.user_id}>{p.display_name} received {p.received_item.item_name} from {p.received_item.from_name}</p>)}</section>}
        <button className="rounded-full border px-4 py-2" onClick={() => setTab(exchange.phase === "completed" ? "activity" : "exchange")}>{exchange.phase === "completed" ? "Write a review" : "View current exchange"}</button></div>}
      {tab === "profile" && <ProfileWorkspace profile={profile} onSave={setProfile} />}
      {tab === "activity" && <ActivityWorkspace reports={reports} onReport={r => { setReports(prev => [r, ...prev]); setNotifications(prev => [{ text: "Report submitted in demo.", read: false }, ...prev]); }}
        onAppeal={(id, appeal) => setReports(prev => prev.map(r => r.id === id ? { ...r, appeal } : r))}
        completed={exchange.phase === "completed"} review={review} onReview={setReview}
        notifications={notifications} onRead={() => setNotifications(prev => prev.map(n => ({ ...n, read: true })))} />}
      {tab === "admin" && <AdminWorkspace reports={reports} listings={listings}
        onListingReview={(id, status) => setListings(prev => prev.map(i => i.item_id === id ? { ...i, verification_status: status, availability_status: "Unavailable" } : i))}
        onDecision={(id, status) => setReports(prev => prev.map(r => r.id === id ? { ...r, status } : r))} />}
    </main>
    <footer className="px-4 py-3 text-center text-xs text-[#6E6067]">SwapCircle · Local interface demonstration</footer>
  </div>;
}
export default App;
