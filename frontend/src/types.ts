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
  highlights: string[];
  status: string;
}

export interface PricingOption {
  value: string | number;
  label: string;
  description?: string;
}

export interface PricingSchemaField {
  key: string;
  label: string;
  type: string;
  required?: boolean;
  min?: number;
  max?: number;
  options_ref?: string;
  options?: Array<PricingOption | string | number>;
}

export interface PricingSchemaDefinition {
  title?: string;
  fields: PricingSchemaField[];
  plan_options?: PricingOption[];
  rules?: unknown[];
  [key: string]: unknown;
}

export interface PricingSchemaResponse {
  product_id: number;
  scenario: string;
  schema_version: string;
  schema: PricingSchemaDefinition;
}

export type PricingAnswers = Record<string, string | number>;

export interface PremiumCalculateRequest {
  product_id: number;
  scenario?: string;
  answers: PricingAnswers;
}

export interface PremiumBreakdownItem {
  item: string;
  name: string;
  premium: string;
  source: Record<string, unknown>;
}

export interface PremiumCalculateResponse {
  quote_id: string;
  product_id: number;
  plan_code: string;
  pricing_mode: string;
  annual_premium: string;
  payment_frequency: string;
  breakdown: PremiumBreakdownItem[];
  warnings: string[];
  expires_at: string;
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

export interface AuthResponse {
  access_token: string;
  token_type: 'Bearer';
  user: Omit<UserSummary, 'displayName'> & { display_name: string | null };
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

export type AdditionalInfo =
  | { type: 'clause_sources'; sources: ClauseSource[] }
  | { type: 'products'; title: string; products: AdditionalProduct[] }
  | { type: 'policies'; title: string; policies: AdditionalPolicy[] };
