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

export interface Citation {
  url: string | null;
  title: string | null;
  domain: string | null;
  excerpt?: string | null;
  start_index?: number | null;
  end_index?: number | null;
}

export interface ResponseAttribution {
  prompt_id: string;
  source_type: string;
  usable: boolean;
  target_mentioned: boolean;
  citation_state: "present" | "none" | "unavailable";
  cites_target: boolean;
  citations: { url: string | null; domain: string | null; points_to: string; competitor_brand: string | null }[];
}

export interface AIResponse {
  source_type: string;
  model_name: string | null;
  prompt_id: string;
  prompt: string;
  answer: string | null;
  citations: Citation[];
  citations_known?: boolean | null;
  country?: string | null;
  brand_mentions: { brand_name: string; mentioned: boolean; recommended?: boolean | null; context_snippet?: string | null }[];
  timestamp: string;
  success: boolean;
  error_message: string | null;
}

/** The pipeline's own `PipelineState`, as serialized by `jsonable_encoder`. */
export interface PipelineState {
  question_sources?: Record<string, import("./api").QuestionProvenance>;
  target_brand: string;
  category?: string | null;
  mode?: "demo" | "model" | "search" | "evidence";
  case_study?: "noise" | null;
  verified_edit?: { prompt_id: string; url: string; title: string; excerpt: string; placement: string; copy: string };
  country?: string | null;
  website?: string | null;
  competitors: string[];
  competitor_sites: Record<string, string>;
  prompt_count?: number;
  prompts?: PromptItem[];
  ai_responses?: AIResponse[];
  analyzed_responses?: AIResponse[];
  visibility_results?: VisibilityMetrics | null;
  edit_page?: { prompt_id: string; url: string };
  website_data?: PageEvidence[];
  competitor_data?: Record<string, PageEvidence[]>;
  branded_prompt_ids?: string[];
  prompt_cohorts?: Record<"discovery" | "branded", VisibilityMetrics>;
  attribution_results?: {
    target_citation_count: number;
    citation_unavailable_count: number;
    responses: ResponseAttribution[];
  };
  gap_results?: GapReport | null;
  action_plan?: ActionPlan | null;
}

export type PipelineEvent =
  | { stage: "collection_progress"; collected: number; expected: number }
  | { stage: "generate_prompts" | "collect_ai_responses" | "identify_competitors" | "analyze_responses" | "visibility"
      | "acquire_website_evidence" | "diagnose" | "optimize"; state: PipelineState };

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
