export type Role = "user" | "legal_reviewer" | "approver" | "admin";

export interface Me {
  user_id: string;
  email: string;
  display_name: string;
  tenant_id: string;
  roles: Role[];
  team: string | null;
}

export interface Evidence {
  quote: string;
  locator?: Record<string, unknown>;
  missing?: boolean;
  unit_id?: string;
}

export interface Finding {
  id: string;
  rule_id: string;
  rule_name: string;
  category: string;
  severity: "low" | "medium" | "high" | "critical";
  points: number;
  status: string;
  gate_required: boolean;
  explanation: string;
  evidence: Evidence[];
  basis: Array<Record<string, unknown>>;
  suggestion?: {
    summary: string;
    recommended_wording: string;
    basis: Array<Record<string, unknown>>;
    original_quote?: string;
    status: string;
  };
}

export interface ExtractedField {
  key: string;
  name: string;
  type: string;
  required: boolean;
  value: unknown;
  normalized_value: unknown;
  status: string;
  evidence: Evidence[];
}

export interface DiffRow {
  id: string;
  template_text: string | null;
  document_text: string | null;
  template_locator?: Record<string, unknown> | null;
  document_locator?: Record<string, unknown> | null;
  similarity: number;
  status: string;
  materiality: string;
}

export interface ReviewResult {
  pack: string;
  summary: {
    score: number;
    risk_level: string;
    requires_legal_review: boolean;
    gate_reasons: string[];
    finding_count: number;
  };
  extraction: { fields: ExtractedField[] };
  extraction_prompt: Record<string, unknown>;
  markdown: string;
  template: Record<string, unknown> | null;
  diff: DiffRow[];
  policy_hits: Array<Record<string, unknown>>;
  rule_results: Array<Record<string, unknown>>;
  review_items: Array<Record<string, unknown>>;
  findings: Finding[];
  risk: { score: number; level: string; category_scores: Record<string, number> };
  gate_reasons: string[];
  resolutions: Record<string, unknown>;
  trace_id: string;
  legal_review?: Record<string, unknown>;
  approval?: Record<string, unknown>;
}

export interface Review {
  id: string;
  title: string;
  pack: string;
  status: string;
  score: number | null;
  risk_level: string | null;
  requires_legal_review: boolean;
  document_id: string;
  owner_id: string;
  trace_id: string | null;
  created_at: string;
  updated_at: string;
  result: ReviewResult;
  manifest: Record<string, unknown>;
}

export interface KnowledgeItem {
  id: string;
  title: string;
  kind: string;
  category: string;
  tags: string[];
  scope: string;
  status: string;
  owner_id: string;
  version: number | null;
  filename: string | null;
  content: string | null;
  markdown: string | null;
  created_at: string;
  updated_at: string;
}

export interface RuleItem {
  id: string;
  name: string;
  category: string;
  requirement: string;
  compiled: Record<string, unknown>;
  kind: string;
  severity: string;
  points: number;
  gate_required: boolean;
  scope: string;
  status: string;
  version: number;
  owner_id: string;
  created_at: string;
  compile_explanation?: string;
}

export interface TraceSpan {
  id: string;
  span_id: string;
  parent_span_id: string | null;
  kind: string;
  name: string;
  status: string;
  started_at: string;
  ended_at: string | null;
  duration_ms: number | null;
  attributes: Record<string, unknown>;
  error: string | null;
  resource_type: string;
  resource_id: string;
  review_id: string | null;
}

export interface TraceGroup {
  trace_id: string;
  resource_type: string;
  resource_id: string;
  review_id: string | null;
  status: string;
  root_name: string;
  started_at: string;
  duration_ms: number | null;
  span_count: number;
  spans: TraceSpan[];
}
