export type InsuranceCategory = 'medical' | 'critical_illness' | 'life' | 'accident';

export interface Product {
  id: number;
  name: string;
  clause_name: string;
  category: InsuranceCategory;
  insurer: string;
  image_url: string | null;
  description: string | null;
  min_premium: number | string | null;
  max_premium: number | string | null;
  target_group: string | null;
  highlights: string[] | null;
  status: string;
}

export interface UserSummary {
  id: number;
  username: string;
  email: string;
  displayName: string | null;
}

export interface AuthSession {
  accessToken: string;
  user: UserSummary;
}

export interface ChatThread {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface ChatMessage {
  role: 'user' | 'assistant';
  content: string;
  additionalInfo?: AdditionalInfo[];
  additional_info?: unknown;
}

export interface ChatHistory {
  thread_id: string;
  messages: ChatMessage[];
  interrupt: PlanInterrupt | null;
  additional_info?: unknown;
}

export interface PlanInterrupt {
  plan: unknown;
  confirm_info: string;
  action: Array<'approve' | 'reject'>;
}

export interface ClauseSource {
  source_id: string;
  clause_name?: string | null;
  document_name?: string | null;
  section_path?: string | string[] | null;
  clause_no?: string | null;
  content?: string | null;
  score?: number | null;
  [key: string]: unknown;
}

export interface AdditionalProduct {
  id?: number | string;
  plan_id?: string | null;
  product_id?: number | string;
  name?: string;
  product_name?: string;
  category?: string;
  image_url?: string | null;
  description?: string | null;
  min_premium?: number | string | null;
  annual_premium_budget?: number | string | null;
  target_group?: string | null;
  highlights?: string[];
  recommendation_reason?: string | null;
  reason?: string | null;
  status?: string | null;
  [key: string]: unknown;
}

export interface AdditionalPolicy {
  id?: string;
  policy_number?: string | null;
  application_no?: string | null;
  status?: string | null;
  effective_at?: string | null;
  expires_at?: string | null;
  holder_name?: string | null;
  insured_name?: string | null;
  insured_id_no_masked?: string | null;
  insured_phone?: string | null;
  coverage_amount?: number | string | null;
  premium_amount?: number | string | null;
  payment_frequency?: string | null;
  product_id?: number | string;
  product?: AdditionalProduct;
  coverage_snapshot?: Record<string, unknown> | null;
  policy_snapshot?: Record<string, unknown> | null;
  [key: string]: unknown;
}

export interface PolicyProductSummary {
  id: number;
  name: string;
  category: string;
}

export interface PolicyRecord {
  id: string;
  user_id: number;
  product_id: number;
  policy_number: string;
  application_no: string | null;
  status: string;
  effective_at: string | null;
  expires_at: string | null;
  holder_name: string | null;
  insured_name: string | null;
  insured_id_no_masked: string | null;
  insured_phone: string | null;
  coverage_amount: number | string | null;
  premium_amount: number | string | null;
  payment_frequency: string | null;
  beneficiary: Record<string, unknown> | unknown[] | null;
  policy_snapshot: Record<string, unknown>;
  coverage_snapshot: Record<string, unknown>;
  paid_at: string | null;
  issued_at: string | null;
  created_at: string;
  updated_at: string;
  product: PolicyProductSummary | null;
}

export interface PolicyListResponse {
  items: PolicyRecord[];
}

export interface ClaimPolicySummary {
  id: string;
  policy_number: string;
}

export interface ClaimRecord {
  id: string;
  user_id: number;
  policy_id: string | null;
  claim_number: string;
  claim_type: string;
  amount: number | string | null;
  description: string | null;
  status: string;
  status_message: string;
  policy: ClaimPolicySummary | null;
  submitted_at: string;
  updated_at: string;
}

export interface ClaimListResponse {
  items: ClaimRecord[];
}

export interface ClaimGuideStep {
  title: string;
  description: string;
}

export interface ClaimGuideMaterial {
  name: string;
  required: boolean;
  remark: string;
}

export interface ClaimGuideResponse {
  policy_id: string;
  product_id: number;
  product_name: string;
  download_uri: string;
  steps: ClaimGuideStep[];
  materials: ClaimGuideMaterial[];
  notes: string[];
}

export type AdditionalInfo =
  | { type: 'clause_sources'; sources: ClauseSource[] }
  | { type: 'products'; title: string; products: AdditionalProduct[] }
  | { type: 'policies'; title: string; policies: AdditionalPolicy[] };
