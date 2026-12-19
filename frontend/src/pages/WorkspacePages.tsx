import { useState } from "react";
import type { FormEvent, ReactNode } from "react";
import type { UserListing, WantedCandidate } from "../types/swapcircle";

export const CATEGORIES = ["Electronics", "Books", "Furniture", "Clothing", "Sports", "Stationery", "Home appliances", "Musical instruments", "Other"];
const CONDITIONS = ["Usable with defects", "Fair", "Fair", "Good", "Like new"] as const;
export const panel = "rounded-2xl border border-[#EAE0D5] bg-white p-5 sm:p-6 space-y-4";
export const field = "w-full rounded-xl border border-[#DDD2C7] bg-white px-3 py-2 text-sm text-[#2A2226]";
export const button = "rounded-full bg-[#5C3B5E] px-4 py-2 text-sm font-medium text-white disabled:opacity-50";
export const secondary = "rounded-full border border-[#D8CBBF] bg-white px-4 py-2 text-sm text-[#2A2226]";
export function Heading({ title, children }: { title: string; children?: ReactNode }) {
  return <header className="space-y-2"><h1 className="font-display text-3xl font-bold text-[#2A2226]">{title}</h1>{children && <p className="text-sm text-[#5E5258]">{children}</p>}</header>;
}

export function ListingsWorkspace({ listings, onSave, onRemove, onAvailability }: {
  listings: UserListing[]; onSave: (item: UserListing) => void;
  onRemove: (id: string) => void; onAvailability: (id: string) => void;
}) {
  const [editing, setEditing] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [category, setCategory] = useState(CATEGORIES[0]);
  const [condition, setCondition] = useState<UserListing["condition"]>(4);
  const [notes, setNotes] = useState("");
  const [description, setDescription] = useState("");
  const [wanted, setWanted] = useState("");
  const [photos, setPhotos] = useState<string[]>([]);
  const [error, setError] = useState("");
  const reset = () => { setEditing(null); setName(""); setCategory(CATEGORIES[0]); setCondition(4); setNotes(""); setDescription(""); setWanted(""); setPhotos([]); setError(""); };
  const edit = (item: UserListing) => {
    setEditing(item.item_id); setName(item.item_name); setCategory(item.category);
    setCondition(item.condition); setNotes(item.notes); setDescription(item.description ?? "");
    setWanted((item.wanted ?? []).join(", ")); setPhotos(item.photos ?? []); setError("");
  };
  const readPhotos = async (files: FileList | null) => {
    if (!files) return;
    const selected = Array.from(files);
    if (selected.some(f => !f.type.startsWith("image/") || f.size > 5 * 1024 * 1024)) {
      setError("Choose image files smaller than 5 MB each."); return;
    }
    try {
      const result = await Promise.all(selected.map(f => new Promise<string>((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result));
        reader.onerror = reject;
        reader.readAsDataURL(f);
      })));
      setPhotos(result); setError("");
    } catch { setError("Could not read the selected photos."); }
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !notes.trim() || !wanted.trim() || photos.length < 2) {
      setError("Enter a name, defect details, wanted items and at least two photos."); return;
    }
    const existing = listings.find(i => i.item_id === editing);
    onSave({
      item_id: editing ?? `item-${Date.now()}`, item_name: name.trim(), category,
      condition, condition_label: CONDITIONS[condition - 1], notes: notes.trim(),
      availability_status: "Unavailable",
      reserved_circle_code: existing?.reserved_circle_code, icon_key: existing?.icon_key ?? "lamp",
      tint: existing?.tint ?? "sand", photos, description: description.trim(),
      wanted: wanted.split(",").map(s => s.trim()).filter(Boolean), verification_status: "Pending",
    });
    reset();
  };
  return <div className="space-y-6">
    <Heading title="My items">Manage your listings and the items you want in return.</Heading>
    <section className={panel}><h2 className="text-xl font-bold">Your listings</h2>
      {listings.map(item => <article key={item.item_id} className="rounded-xl bg-[#FAF5EF] p-4 space-y-2">
        <div className="font-semibold">{item.item_name}</div>
        <p className="text-sm">{item.category} · {item.condition_label} · {item.availability_status}</p>
        <p className="text-sm">{item.description} {item.notes}</p>
        <p className="text-xs">Verification: {item.verification_status ?? "Demo listing"}</p>
        <p className="text-xs">Wanted: {item.wanted?.join(", ") || "Not specified"}</p>
        <div className="flex flex-wrap gap-2">
          <button className={secondary} onClick={() => edit(item)} disabled={item.availability_status === "Reserved" || item.availability_status === "Exchanged"}>Edit</button>
          <button className={secondary} onClick={() => onAvailability(item.item_id)} disabled={item.availability_status === "Reserved" || item.availability_status === "Exchanged" || (!!item.verification_status && item.verification_status !== "Verified")}>Mark {item.availability_status === "Available" ? "unavailable" : "available"}</button>
          <button className={secondary} onClick={() => onRemove(item.item_id)} disabled={item.availability_status === "Reserved"}>Remove</button>
        </div>
      </article>)}
      {!listings.length && <p>No listings yet.</p>}
    </section>
    <form className={panel} onSubmit={submit}>
      <h2 className="text-xl font-bold">{editing ? "Edit listing" : "Create listing"}</h2>
      <label className="block text-sm">Item name<input className={field} value={name} onChange={e => setName(e.target.value)} required /></label>
      <label className="block text-sm">Category<select className={field} value={category} onChange={e => setCategory(e.target.value)}>{[...new Set([...CATEGORIES, category])].map(c => <option key={c}>{c}</option>)}</select></label>
      <label className="block text-sm">Condition<select className={field} value={condition} onChange={e => setCondition(Number(e.target.value) as UserListing["condition"])}>{CONDITIONS.map((c, i) => <option key={i} value={i + 1}>{i + 1} · {c}</option>)}</select></label>
      <label className="block text-sm">Description<textarea className={field} value={description} onChange={e => setDescription(e.target.value)} /></label>
      <label className="block text-sm">Defects and details<textarea className={field} value={notes} onChange={e => setNotes(e.target.value)} required placeholder="Describe defects or enter none" /></label>
      <label className="block text-sm">Wanted items or categories, separated by commas<input className={field} value={wanted} onChange={e => setWanted(e.target.value)} required /></label>
      <label className="block text-sm">Photos, including a geotagged original<input className={field} type="file" accept="image/*" multiple onChange={e => void readPhotos(e.target.files)} /></label>
      <p className="text-xs text-[#5E5258]">Photo metadata requires verification by the backend. This preview cannot verify it.</p>
      <div className="flex flex-wrap gap-2">{photos.map((src, i) => <img key={i} src={src} alt={`Selected photo ${i + 1}`} className="h-20 w-20 rounded-lg object-cover" />)}</div>
      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
      <div className="flex gap-2"><button className={button} type="submit">Save listing</button>{editing && <button className={secondary} type="button" onClick={reset}>Cancel edit</button>}</div>
    </form>
  </div>;
}

export function DiscoveryWorkspace({ candidates, onSelect }: { candidates: WantedCandidate[]; onSelect: (id: string) => void }) {
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("All");
  const [radius, setRadius] = useState(20);
  const [condition, setCondition] = useState("All");
  const [locality, setLocality] = useState("");
  const [locationMessage, setLocationMessage] = useState("");
  const results = candidates.filter(c => (category === "All" || c.category === category) && (condition === "All" || String(c.condition) === condition) && `${c.item_name} ${c.owner_name}`.toLowerCase().includes(search.toLowerCase()) && (c.distance_km ?? 0) <= radius);
  return <div className="space-y-6"><Heading title="Nearby discovery">Explore sample listings and select items you would like to receive.</Heading>
    <section className={panel}>
      <label className="block text-sm">Search<input className={field} value={search} onChange={e => setSearch(e.target.value)} /></label>
      <label className="block text-sm">Category<select className={field} value={category} onChange={e => setCategory(e.target.value)}><option>All</option>{[...new Set(candidates.map(c => c.category))].map(c => <option key={c}>{c}</option>)}</select></label>
      <label className="block text-sm">Condition<select className={field} value={condition} onChange={e => setCondition(e.target.value)}><option>All</option>{CONDITIONS.map((c, i) => <option key={i} value={i + 1}>{i + 1} · {c}</option>)}</select></label>
      <label className="block text-sm">Distance<select className={field} value={radius} onChange={e => setRadius(Number(e.target.value))}>{[5, 10, 20, 30, 50].map(n => <option key={n} value={n}>{n} km</option>)}</select></label>
      <label className="block text-sm">Locality<input className={field} value={locality} onChange={e => setLocality(e.target.value)} placeholder="Enter a locality" /></label>
      <button className={secondary} onClick={() => setLocationMessage(locality.trim() ? `Selected locality: ${locality}. Sample distances remain unchanged.` : "Enter a locality first.")}>Select locality</button>
      {locationMessage && <p role="status" className="text-xs">{locationMessage}</p>}
    </section>
    <section className="grid gap-4 sm:grid-cols-2">{results.map(c => <article className={panel} key={c.id}>
      <h2 className="font-bold">{c.item_name}</h2><p className="text-sm">{c.category} · {c.owner_name} · condition {c.condition ?? "unlisted"} · about {c.distance_km ?? 0} km</p>
      <button className={secondary} onClick={() => onSelect(c.id)}>{c.selected ? "Remove from wanted" : "Add to wanted"}</button>
    </article>)}</section>{!results.length && <p>No listings match these filters.</p>}
  </div>;
}
