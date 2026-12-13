export type Channel = "whatsapp" | "website" | "telegram";

export type ConversationStatus =
  | "AI_HANDLING"
  | "NEEDS_ATTENTION"
  | "HUMAN_HANDLING"
  | "RESOLVED";

export type Priority = "URGENT" | "MEDIUM" | "NORMAL";

export type HandoffReason =
  | "customer_request"
  | "complaint"
  | "health_referral"
  | "missing_information"
  | "repeated_misunderstanding"
  | "needs_authority"
  | "unsupported_message"
  | "system_error";

export type SenderType = "customer" | "ai" | "human" | "system";

export type MessageStatus =
  | "received"
  | "queued"
  | "sending"
  | "sent"
  | "failed";

export interface Message {
  id: string;
  sender: SenderType;
  text: string;
  at: string;
  status?: MessageStatus;
  deliveryError?: string | null;
  sources?: string[];
  /** Staff-only note: visible in the inbox, never sent to the customer. */
  isInternal?: boolean;
  /** Current staff member's rating of this AI reply, when present. */
  feedback?: "up" | "down" | null;
}

export interface Conversation {
  id: number;
  customerId?: number;
  customerName: string;
  channel: Channel;
  customerRef: string;
  status: ConversationStatus;
  priority: Priority;
  handoffReason: HandoffReason | null;
  assignee: string | null;
  updatedAt: string;
  withinServiceWindow: boolean;
  messages: Message[];
  lastMessagePreview?: string | null;
  aiSources?: string[];
  customerConversations?: number;
  snoozedUntil?: string | null;
  tags?: string[];
}

export interface Product {
  id: number;
  name: string;
  brand: string | null;
  category: string | null;
  price: number | null;
  currency: string;
  productUrl: string | null;
  updatedAt: string;
}

export interface DailyPoint {
  label: string;
  ai: number;
  human: number;
}

export interface HandoffReasonCount {
  reason: HandoffReason;
  count: number;
}

export interface AnalyticsSnapshot {
  range: "7d" | "30d";
  daily: DailyPoint[];
  reasons: HandoffReasonCount[];
  aiFirstResponseSeconds: number;
  humanFirstResponseMinutes: number;
}

export const STATUS_LABEL: Record<ConversationStatus, string> = {
  AI_HANDLING: "الـ AI يرد",
  NEEDS_ATTENTION: "تحتاج تدخل",
  HUMAN_HANDLING: "عند موظف",
  RESOLVED: "تم الحل",
};

export const PRIORITY_LABEL: Record<Priority, string> = {
  URGENT: "عاجل",
  MEDIUM: "متوسط",
  NORMAL: "عادي",
};

export const PRIORITY_HINT: Record<Priority, string> = {
  URGENT: "غضب أو شكوى من منتج أو رد فعل ضار",
  MEDIUM: "طلب موظف أو سؤال صحي",
  NORMAL: "معلومة ناقصة أو مساعدة في طلب",
};

export const REASON_LABEL: Record<HandoffReason, string> = {
  customer_request: "العميل طلب موظف",
  complaint: "شكوى",
  health_referral: "سؤال صحي",
  missing_information: "معلومة غير متوفرة",
  repeated_misunderstanding: "سوء فهم متكرر",
  needs_authority: "يخص طلب موجود",
  unsupported_message: "رسالة غير نصية",
  system_error: "خطأ في النظام",
};

export const CHANNEL_LABEL: Record<Channel, string> = {
  whatsapp: "واتساب",
  website: "الموقع",
  telegram: "تليجرام",
};

export const STATUS_FILTERS: { value: ConversationStatus | "all"; label: string }[] =
  [
    { value: "all", label: "الكل" },
    { value: "NEEDS_ATTENTION", label: "تحتاج تدخل" },
    { value: "HUMAN_HANDLING", label: "عند موظف" },
    { value: "AI_HANDLING", label: "الـ AI يرد" },
    { value: "RESOLVED", label: "تم الحل" },
  ];
