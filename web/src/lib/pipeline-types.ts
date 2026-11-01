/**
 * Hand-written mirrors of the Python pipeline's dataclasses/Pydantic
 * models, for the response shapes the backend does not declare as a
 * FastAPI `response_model` (the SSE stream and the `/optimize/draft`
 * dict) -- see api/main.py's own docstring on why those stay thin
 * (reusing analysis/optimizer dataclasses directly rather than adding a
 * parallel Pydantic response-schema layer). Field names match the JSON
 * observed from the live backend exactly.
 */

export interface Ratio {
  numerator: number;
  denominator: number;
  rate: number | null;
}

export interface AveragePosition {
  value: number | null;
  sample_size: number;
}

export interface SourceVisibility {
  total_responses: number;
  usable_responses: number;
  target_mentions: number;
  mention_rate: Ratio;
  recommendation_rate: Ratio;
  citation_rate: Ratio;
}

export interface VisibilityMetrics {
  target_brand: string;
  competitors: string[];
  total_responses: number;
  usable_responses: number;
  mention_rate: Ratio;
  recommendation_rate: Ratio;
  average_mention_position: AveragePosition;
  citation_rate: Ratio;
  share_of_voice: Record<string, Ratio>;
  by_source: Record<string, SourceVisibility>;
}

export type DetectionMethod = "deterministic" | "llm_grounded";

export type GapCategory =
  | "CONTENT_GAP"
  | "PRODUCT_INFORMATION_GAP"
  | "FAQ_GAP"
  | "EVIDENCE_GAP"
  | "CITATION_GAP"
  | "STRUCTURED_DATA_GAP"
  | "COMPETITOR_CONTENT_GAP"
  | "CRAWLER_ACCESS_GAP"
  | "ON_PAGE_BASICS_GAP";

export type GapStatus = "OBSERVED" | "NOT_OBSERVED" | "UNAVAILABLE";

export interface GapFinding {
  category: GapCategory;
  status: GapStatus;
  summary: string;
  evidence: string[];
  competitor: string | null;
  detection_method: DetectionMethod;
}

export interface GapReport {
  target_brand: string;
  competitors: string[];
  findings: GapFinding[];
}

export type Priority = "HIGH" | "MEDIUM" | "LOW";
export type ImpactLevel = "HIGH" | "MEDIUM" | "LOW" | "UNKNOWN";
export type ActionKind = "OPTIMIZATION" | "EVIDENCE_COLLECTION";

export interface OptimizationAction {
  category: GapCategory;
  area: string;
  title: string;
  description: string;
  reason: string;
  priority: Priority;
  expected_impact: ImpactLevel;
  kind: ActionKind;
  competitor: string | null;
}

export interface ActionPlan {
  target_brand: string;
  competitors: string[];
  actions: OptimizationAction[];
}

export interface Headings {
  h1: string[];
  h2: string[];
  h3: string[];
}

export interface PageEvidence {
  url: string;
  title: string | null;
  meta_description: string | null;
  headings: Headings;
  sections: string[];
  internal_links: string[];
  external_links: string[];
  canonical: string | null;
  robots: string | null;
  json_ld: unknown[];
  schema_types: string[];
  content_present: boolean;
}

export interface PromptItem {
  prompt_id: string;
  prompt: string;
  intent: string | null;
}

export interface AIResponse {
  source_type: string;
  model_name: string | null;
  prompt_id: string;
  prompt: string;
  answer: string | null;
  citations: unknown[];
  brand_mentions: unknown[];
  timestamp: string;
  success: boolean;
  error_message: string | null;
}

/** The pipeline's own `PipelineState`, as serialized by `jsonable_encoder`. */
export interface PipelineState {
  target_brand: string;
  category?: string | null;
  website?: string | null;
  competitors: string[];
  competitor_sites: Record<string, string>;
  prompt_count?: number;
  prompts?: PromptItem[];
  ai_responses?: AIResponse[];
  analyzed_responses?: AIResponse[];
  visibility_results?: VisibilityMetrics | null;
  website_data?: PageEvidence[];
  competitor_data?: Record<string, PageEvidence[]>;
  attribution_results?: unknown;
  gap_results?: GapReport | null;
  action_plan?: ActionPlan | null;
}

export interface PipelineEvent {
  stage: string;
  state: PipelineState;
}

export interface DraftedContent {
  category: GapCategory;
  faq_pairs: [string, string][];
  json_ld_suggestion: string | null;
  meta_description: string | null;
  source_pages: string[];
  needs_fact_check: boolean;
  error: string | null;
}

export interface FanOutResult {
  label: string;
  seed_prompt: string;
  sub_queries: PromptItem[];
  fan_out_coverage: Ratio;
}
