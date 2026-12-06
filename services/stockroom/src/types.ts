import type { UserState, CompanyMeter } from "./durable";
import type { SalesReportWorkflow } from "./workflow";

export type Role = "owner" | "admin" | "member";
export type PlanId = "free" | "pro" | "team";

export interface Identity {
  userId: string;
  companyId: string;
  role: Role;
  scopes: string[];
  clientId: string;
  expiresAt?: number;
  email?: string;
}

export interface AppEnv {
  DB: D1Database;
  CACHE: KVNamespace;
  USER_STATE: DurableObjectNamespace<UserState>;
  COMPANY_METER: DurableObjectNamespace<CompanyMeter>;
  IMPORTS: Queue<ImportMessage>;
  EVENTS: Queue<EventMessage>;
  REPORTS: Workflow<ReportParams>;
  NEON?: Hyperdrive;
  DEV_TOKEN?: string;
  AUTH_IDENTITY_URL?: string;
  AUTH?: Fetcher;
  AUTH_AUDIENCE?: string;
  INTERNAL_TOKEN?: string;
  STRIPE_SECRET_KEY?: string;
  STRIPE_SECRET?: string;
  STRIPE_PUBLISHABLE_KEY?: string;
  STRIPE_WEBHOOK_SECRET?: string;
  STRIPE_PRICE_PRO?: string;
  STRIPE_PRICE_TEAM?: string;
  CHECKOUT_BASE_URL?: string;
  CLAW_STOCKROOM_URL?: string;
  CLAW_STOCKROOM_INTERNAL_KEY?: string;
  CLAW_STOCKROOM_TIMEOUT?: number;
}

export interface ReportParams {
  runId: string;
  companyId: string;
  userId: string;
  role: Role;
  year: number;
  months: number;
}

export interface ImportMessage {
  importId: string;
  companyId: string;
  userId: string;
  role: Role;
  rows: ImportRow[];
  totalRows: number;
  createdAt: string;
}

export interface EventMessage {
  companyId: string;
  event: BusinessEvent;
}

export interface ImportRow {
  rowNumber: number;
  customer: string;
  totalCents: number;
  currency: string;
  note: string;
  createdAt: string;
  error?: string;
}

export interface DraftLine {
  product: string;
  quantity: number;
  unitCents: number;
}

export interface Draft {
  companyId: string;
  userId: string;
  customer: string;
  currency: string;
  lines: DraftLine[];
  updatedAt: string;
}

export interface SalesSummary {
  year: number;
  months: number;
  totalCents: number;
  orderCount: number;
  byMonth: Array<{ month: string; totalCents: number; orderCount: number }>;
  byCustomer: Array<{ customer: string; totalCents: number; orderCount: number }>;
  targetCents?: number;
  hitTarget?: boolean;
  approvedBy?: string;
}

export interface ReportRecord {
  runId: string;
  companyId: string;
  userId: string;
  status: "working" | "input_required" | "completed" | "failed" | "cancelled";
  step: string | null;
  summary: SalesSummary | null;
  error: string | null;
  createdAt: string;
  updatedAt: string;
}

export interface BusinessEvent {
  id: string;
  companyId: string;
  type: "order.created" | "sales.threshold_reached" | "orders.imported";
  payload: Record<string, unknown>;
  createdAt: string;
}

export interface ToolContext {
  env: AppEnv;
  identity: Identity;
  requestUrl: string;
  userState: () => DurableObjectStub<UserState>;
  companyMeter: () => DurableObjectStub<CompanyMeter>;
}

export interface AuditEntry {
  tool: string;
  ok: boolean;
  durationMs: number;
  errorType?: string;
}

export type WidgetName =
  | "kpi"
  | "table"
  | "chart"
  | "form"
  | "report"
  | "plan"
  | "dashboard";
