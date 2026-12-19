import { useState } from "react";
import type { FormEvent } from "react";
import { Heading, panel, field, button, secondary } from "./WorkspacePages";
import type { UserListing } from "../types/swapcircle";

export interface ProfileData { name: string; bio: string; locality: string }
export interface ReportData { id: string; category: string; description: string; status: string; evidence: string[]; appeal?: string }
export interface ReviewData { rating: number; text: string }

export function ProfileWorkspace({ profile, onSave }: { profile: ProfileData; onSave: (p: ProfileData) => void }) {
  const [draft, setDraft] = useState(profile);
  const [saved, setSaved] = useState(false);
  return <div className="space-y-6"><Heading title="Your profile">Manage the information shown on your profile.</Heading>
    <form className={panel} onSubmit={e => { e.preventDefault(); onSave(draft); setSaved(true); }}>
      <label className="block text-sm">Display name<input className={field} required value={draft.name} onChange={e => { setDraft({ ...draft, name: e.target.value }); setSaved(false); }} /></label>
      <label className="block text-sm">General locality<input className={field} value={draft.locality} onChange={e => { setDraft({ ...draft, locality: e.target.value }); setSaved(false); }} /></label>
      <label className="block text-sm">About you<textarea className={field} value={draft.bio} onChange={e => { setDraft({ ...draft, bio: e.target.value }); setSaved(false); }} /></label>
      <button className={button}>Save profile</button>{saved && <p role="status">Profile saved for this demo session.</p>}
    </form>
    <section className={panel}><h2 className="text-xl font-bold">Profile preview</h2><p>{profile.name} · {profile.locality}</p><p>{profile.bio}</p><p className="text-sm">Verified reviews and misconduct indicators appear when provided by the backend.</p></section>
  </div>;
}

export function ActivityWorkspace({ reports, onReport, onAppeal, completed, review, onReview, notifications, onRead }: {
  reports: ReportData[]; onReport: (r: ReportData) => void; onAppeal: (id: string, text: string) => void;
  completed: boolean; review: ReviewData | null; onReview: (r: ReviewData) => void;
  notifications: { text: string; read: boolean }[]; onRead: () => void;
}) {
  const [category, setCategory] = useState("Handover problem");
  const [description, setDescription] = useState("");
  const [evidence, setEvidence] = useState<string[]>([]);
  const [rating, setRating] = useState(3);
  const [reviewText, setReviewText] = useState("");
  const [appeal, setAppeal] = useState("");
  const [appealId, setAppealId] = useState("");
  const submitReport = (e: FormEvent) => {
    e.preventDefault();
    if (!description.trim()) return;
    onReport({ id: `report-${Date.now()}`, category, description: description.trim(), status: "Open", evidence });
    setDescription(""); setEvidence([]);
  };
  return <div className="space-y-6"><Heading title="Activity and support">Notifications, reviews and exchange reports for this demo.</Heading>
    <section className={panel}><h2 className="text-xl font-bold">Notifications</h2>{notifications.map((n, i) => <p key={i} className="text-sm">{n.read ? "Read" : "New"} · {n.text}</p>)}<button className={secondary} onClick={onRead}>Mark all read</button></section>
    <section className={panel}><h2 className="text-xl font-bold">Exchange history</h2><p>{completed ? "Circle #1042 · Completed" : "No completed exchanges yet."}</p></section>
    {completed && <form className={panel} onSubmit={e => { e.preventDefault(); onReview({ rating, text: reviewText }); }}>
      <h2 className="text-xl font-bold">Review Meera</h2>
      {review ? <p>Review saved · {review.rating}/5 · {review.text}</p> : <>
        <label className="block text-sm">Condition accuracy<select className={field} value={rating} onChange={e => setRating(Number(e.target.value))}>{[1,2,3,4,5].map(n => <option key={n}>{n}</option>)}</select></label>
        <label className="block text-sm">Written review<textarea className={field} value={reviewText} onChange={e => setReviewText(e.target.value)} /></label>
        <button className={button}>Submit review</button>
      </>}
    </form>}
    <form className={panel} onSubmit={submitReport}><h2 className="text-xl font-bold">Report an exchange problem</h2>
      <label className="block text-sm">Category<select className={field} value={category} onChange={e => setCategory(e.target.value)}>{["Handover problem", "Item condition", "Communication", "Other"].map(c => <option key={c}>{c}</option>)}</select></label>
      <label className="block text-sm">Explanation<textarea className={field} required value={description} onChange={e => setDescription(e.target.value)} /></label>
      <label className="block text-sm">Evidence filenames<input className={field} type="file" accept="image/*" multiple onChange={e => setEvidence(Array.from(e.target.files ?? []).map(f => f.name))} /></label>
      <button className={button}>Submit demo report</button>
    </form>
    <section className={panel}><h2 className="text-xl font-bold">Reports and appeals</h2>
      {!reports.length && <p>No reports submitted.</p>}
      {reports.map(r => <article key={r.id} className="space-y-2 rounded-xl bg-[#FAF5EF] p-3"><p>{r.category} · {r.status}</p><p className="text-sm">{r.description}</p><p className="text-xs">{r.evidence.join(", ")}</p>
        {r.appeal ? <p>Appeal submitted · {r.appeal}</p> : <button className={secondary} onClick={() => setAppealId(r.id)}>Prepare appeal</button>}
      </article>)}
      {appealId && <form onSubmit={e => { e.preventDefault(); if (appeal.trim()) { onAppeal(appealId, appeal.trim()); setAppeal(""); setAppealId(""); } }}>
        <label className="block text-sm">Appeal explanation<textarea className={field} required value={appeal} onChange={e => setAppeal(e.target.value)} /></label><button className={button}>Submit appeal</button>
      </form>}
    </section>
  </div>;
}

export function AdminWorkspace({ reports, listings, onDecision, onListingReview }: {
  reports: ReportData[]; listings: UserListing[]; onDecision: (id: string, status: string) => void;
  onListingReview: (id: string, status: "Verified" | "Failed" | "Requires review") => void;
}) {
  const [section, setSection] = useState("Overview");
  const [config, setConfig] = useState("20");
  const [saved, setSaved] = useState(false);
  const sections = ["Overview", "Users", "Verification queue", "Listings", "Disputes", "Misconduct", "Appeals", "Exchanges", "Audit log", "Configuration"];
  return <div className="space-y-6"><Heading title="Admin dashboard">Interface preview with sample data. Administrative operations require the team’s backend.</Heading>
    <div className="flex flex-wrap gap-2">{sections.map(s => <button key={s} className={section === s ? button : secondary} onClick={() => setSection(s)}>{s}</button>)}</div>
    <section className={panel}><h2 className="text-xl font-bold">{section}</h2>
      {section === "Overview" ? <p>{reports.length} demo reports · 1 sample exchange</p>
      : section === "Disputes" ? reports.map(r => <article key={r.id} className="space-y-2"><p>{r.category} · {r.status}</p><p>{r.description}</p><button className={secondary} onClick={() => onDecision(r.id, "Under review")}>Review</button> <button className={secondary} onClick={() => onDecision(r.id, "Resolved")}>Resolve demo report</button></article>)
      : section === "Appeals" ? reports.filter(r => r.appeal).map(r => <article key={r.id}><p>{r.appeal}</p><button className={secondary} onClick={() => onDecision(r.id, "Appeal reviewed")}>Review appeal</button></article>)
      : section === "Audit log" ? reports.filter(r => r.status !== "Open").map(r => <p key={r.id}>{r.id} · {r.status}</p>)
      : section === "Verification queue" ? listings.filter(i => i.verification_status === "Pending" || i.verification_status === "Requires review").map(i => <article key={i.item_id} className="space-y-2">
        <p>{i.item_name} · {i.verification_status}</p>
        <div className="flex flex-wrap gap-2">{(["Verified", "Failed", "Requires review"] as const).map(s => <button key={s} className={secondary} onClick={() => onListingReview(i.item_id, s)}>{s} (demo)</button>)}</div>
      </article>)
      : section === "Listings" ? listings.map(i => <p key={i.item_id}>{i.item_name} · {i.availability_status} · {i.verification_status ?? "Sample"}</p>)
      : section === "Users" ? <p>You · Sample profile</p>
      : section === "Exchanges" ? <p>Circle #1042 · Sample exchange</p>
      : section === "Configuration" ? <form onSubmit={e => { e.preventDefault(); setSaved(true); }}><label className="block text-sm">Default discovery radius (km)<input className={field} type="number" min="1" value={config} onChange={e => { setConfig(e.target.value); setSaved(false); }} /></label><button className={button}>Save preview</button>{saved && <p>Preview saved.</p>}</form>
      : <p className="text-sm">No {section.toLowerCase()} records available in this preview.</p>}
    </section>
  </div>;
}
