export type NavTab = "home" | "my-items" | "circles" | "exchange" | "impact" | "discover" | "profile" | "activity" | "admin";

export type AcceptanceStatus = "pending" | "accepted" | "rejected";

export type ExchangeStatus =
  | "Proposed"
  | "Awaiting participant acceptance"
  | "Awaiting owner availability confirmation"
  | "Reserved"
  | "Ready for handover"
  | "Handover in progress"
  | "Completed"
  | "Cancelled"
  | "Expired"
  | "Disputed";

export interface UserListing {
  item_id: string;
  item_name: string;
  category: string;
  condition: 1 | 2 | 3 | 4 | 5;
  condition_label: string;
  notes: string;
  availability_status: "Available" | "Unavailable" | "Reserved" | "Exchanged";
  reserved_circle_code?: string;
  icon_key: "headphones" | "shirt" | "book" | "bottle" | "lamp";
  tint: "lavender" | "peach" | "sage" | "sand";
  photos?: string[];
  verification_status?: "Pending" | "Verified" | "Failed" | "Requires review";
  description?: string;
  wanted?: string[];
  locality?: string;
}

export interface WantedCandidate {
  id: string;
  item_name: string;
  category: string;
  owner_name: string;
  initial: string;
  tint: "lavender" | "peach" | "sage" | "sand";
  selected: boolean;
  distance_km?: number;
  condition?: number;
}

export interface CircleParticipant {
  user_id: string;
  display_name: string;
  initial: string;
  accent: "peach" | "sage" | "lavender";
  offered_item: {
    item_id: string;
    item_name: string;
    condition: number;
    icon_key: "headphones" | "bottle" | "book";
  };
  received_item: {
    item_id: string;
    item_name: string;
    from_name: string;
  };
  acceptance_status: AcceptanceStatus;
  availability_confirmation?: boolean;
  handover_confirmation: boolean;
  receipt_confirmation: boolean;
}

export interface ChatMessage {
  message_id: string;
  sender_name: string;
  is_self?: boolean;
  message_text: string;
  created_at: string;
}

export interface ImpactStats {
  estimated_co2_saved_kg: number;
  items_reused: number;
  circles_closed: number;
}
