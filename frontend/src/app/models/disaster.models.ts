export type ResourceKey = 'boats' | 'ambulances' | 'helicopters' | 'shelters' | 'relief_packs';

export const RESOURCE_KEYS: ResourceKey[] = [
  'boats',
  'ambulances',
  'helicopters',
  'shelters',
  'relief_packs',
];

export const RESOURCE_LABELS: Record<ResourceKey, string> = {
  boats: 'Boats',
  ambulances: 'Ambulances',
  helicopters: 'Helicopters',
  shelters: 'Shelters',
  relief_packs: 'Relief Packs',
};

export type EventType =
  | 'ALERT_RECEIVED'
  | 'RISK_ASSESSED'
  | 'ALLOCATION_PROPOSED'
  | 'NEGOTIATION_REQUEST'
  | 'ALLOCATION_FINALIZED'
  | 'FALLBACK_USED';

export type PriorityTier = 'CRITICAL' | 'HIGH' | 'MEDIUM' | 'LOW';

export interface ResourceBundle {
  boats: number;
  ambulances: number;
  helicopters: number;
  shelters: number;
  relief_packs: number;
}

export interface DistrictPoolState {
  district: string;
  province: string;
  sinhala_name: string;
  neighbors: string[];
  initial: ResourceBundle;
  remaining: ResourceBundle;
  allocated_local: ResourceBundle;
  lent_out: ResourceBundle;
  borrowed_in: ResourceBundle;
}

export interface CentralReserveState {
  name: string;
  initial: ResourceBundle;
  remaining: ResourceBundle;
  dispatched: ResourceBundle;
}

export interface StructuredIncidentInput {
  location: string;
  district: string;
  disaster_type: string;
  displaced_count: number;
  delay_hours: number;
  injured_count: number;
  trapped_or_isolated: boolean;
  description: string;
  language: string;
}

export interface ScoreBreakdown {
  disaster_type_weight: number;
  displaced_weight: number;
  delay_weight: number;
  severity_bonus: number;
  total_score: number;
}

export interface AssessedIncident {
  incident_id: string;
  location: string;
  district: string;
  disaster_type: string;
  displaced_count: number;
  delay_hours: number;
  injured_count: number;
  trapped_or_isolated: boolean;
  language: string;
  raw_excerpt: string;
  risk_score: number;
  priority_tier: PriorityTier;
  priority_rank: number;
  district_rank: number;
  reasoning_notes: string;
  score_breakdown: ScoreBreakdown | null;
  triage_mode: 'llm_gemini' | 'rule_fallback';
}

export interface AllocationRecord {
  incident_id: string;
  location: string;
  district: string;
  disaster_type: string;
  risk_score: number;
  priority_tier: PriorityTier;
  priority_rank: number;
  district_rank: number;
  requested: ResourceBundle;
  allocated_local: ResourceBundle;
  allocated_negotiated: ResourceBundle;
  allocated_total: ResourceBundle;
  initial_deficit: ResourceBundle;
  final_deficit: ResourceBundle;
  fulfillment_pct: number;
  negotiation_sources: string[];
}

export interface NegotiationRound {
  round_id: number;
  timestamp: string;
  incident_id: string;
  location: string;
  requesting_district: string;
  donor_source: string;
  donor_tier: 'neighbor_district' | 'secondary_district' | 'central_reserve';
  resource_type: ResourceKey;
  requested_qty: number;
  donor_available_before: number;
  donor_reserve_floor: number;
  offered_qty: number;
  accepted_qty: number;
  donor_remaining_after: number;
  status: 'GRANTED' | 'PARTIAL' | 'DECLINED_RESERVE_PROTECTED' | 'DECLINED_NO_STOCK';
  reason: string;
}

export interface AgentMessage {
  id: number;
  timestamp: string;
  event_type: EventType;
  sender: string;
  recipient: string;
  incident_id: string | null;
  district: string | null;
  summary: string;
  payload: Record<string, unknown>;
}

export interface PhaseTrace {
  phase: 'OBSERVE' | 'THINK' | 'ACT_ALLOCATE' | 'ACT_NEGOTIATE';
  agent: string;
  mode: string;
  timestamp: string;
  summary: string;
  details: Record<string, unknown>;
}

export interface PresetScenario {
  id: string;
  title: string;
  subtitle: string;
  language_tag: string;
  highlights: string[];
  raw_alert: string | null;
  incidents: StructuredIncidentInput[] | null;
}

export interface SystemStateResponse {
  districts: Record<string, DistrictPoolState>;
  central_reserve: CentralReserveState;
  incidents: AssessedIncident[];
  allocations: AllocationRecord[];
  negotiations: NegotiationRound[];
  message_bus: AgentMessage[];
  mode: 'idle' | 'llm_gemini' | 'rule_fallback';
  fallback_reason: string | null;
  llm_configured: boolean;
  last_run_id: string | null;
  last_scenario_name: string | null;
  runs_count: number;
  presets: PresetScenario[];
}

export interface SimulateRequest {
  raw_alert?: string | null;
  incidents?: StructuredIncidentInput[] | null;
  use_llm: boolean;
  scenario_name?: string | null;
}

export interface SimulateResponse {
  run_id: string;
  timestamp: string;
  scenario_name: string;
  mode: 'llm_gemini' | 'rule_fallback';
  fallback_reason: string | null;
  phases: PhaseTrace[];
  state: SystemStateResponse;
}

export interface RunsHistoryResponse {
  count: number;
  runs: Array<{
    run_id: string;
    timestamp: string;
    scenario_name: string;
    mode: string;
    fallback_reason: string | null;
    incidents: AssessedIncident[];
    allocations: AllocationRecord[];
    negotiations: NegotiationRound[];
  }>;
}
