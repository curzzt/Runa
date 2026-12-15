export type TaskStatus =
  | 'CREATED'
  | 'PLANNING'
  | 'EXECUTING'
  | 'WAITING_APPROVAL'
  | 'WAITING_HUMAN'
  | 'VERIFYING'
  | 'UNKNOWN_OUTCOME'
  | 'RECONCILING'
  | 'SUCCEEDED'
  | 'PARTIAL'
  | 'FAILED'
  | 'CANCELLED'

export type WorkspaceTab = 'tasks' | 'quotes' | 'sentinel' | 'nodes' | 'skills'

export type GatewayMode = 'sandbox' | 'openclaw' | 'wecom'

export type PlatformKey = '12306' | 'ctrip' | 'fliggy' | 'meituan' | 'atour'

export interface WeComStatus {
  wecom_enabled: boolean
  wecom_corp_id: string
  wecom_agent_id: string
  wecom_corp_secret_configured: boolean
  wecom_corp_secret_masked?: string | null
  wecom_token_configured: boolean
  wecom_encoding_aes_key_configured: boolean
  wecom_callback_ready: boolean
  wecom_push_ready: boolean
  wecom_allowed_users: string[]
  wecom_default_to_user: string
  callback_path?: string
  wechat_plugin_compatible?: boolean
  checked_at?: string
}


export interface HotelRecommendationSegment {
  check_in_date?: string
  nights?: number
  location?: string
  hotel_type?: string
  preference?: string
  suggested_property_name?: string
  backup_property_name?: string
  backup_reason?: string
  booking_tip?: string
  highlight_tags?: string[]
  room_type?: string | null
  reference_price_range?: string
  selection_reason?: string
}

export interface TaskConstraints {
  origin?: string | null
  destination?: string | null
  transport_mode?: 'self_drive' | 'hotel_only' | 'rail_only' | 'bundle' | string
  depart_window?: string
  depart_date?: string
  return_window?: string | null
  return_date?: string | null
  passenger_count?: number | null
  budget_limit_cny?: number | string | null
  tldr_summary?: string | null
  itinerary_plan?: string | null
  ai_insight?: string | null
  hotel_requests?: HotelRecommendationSegment[]
  hotel_recommendations?: HotelRecommendationSegment[]
  preferences?: string[]
  [key: string]: unknown
}

export interface TaskStep {
  id: string
  task_id?: string
  step_index: number
  step_key: string
  name: string
  stage: string
  tool_name: string
  executor_tier: string
  risk_level: string
  status: string
  is_side_effect?: boolean
  idempotency_key?: string | null
  node_id?: string | null
  depends_on_json?: string[]
  input_payload?: Record<string, unknown>
  output_payload?: Record<string, unknown>
  evidence_json?: Record<string, unknown>
  retry_count?: number
  duration_ms?: number | null
  error_detail?: string | null
  started_at?: string | null
  finished_at?: string | null
  created_at?: string
}

export interface PriceQuote {
  id: string
  task_id?: string | null
  step_id?: string | null
  platform: string
  source_url: string
  access_tier: string
  account_label?: string | null
  observed_at: string
  item_type: 'flight' | 'train' | 'hotel' | 'bundle' | 'other' | string
  item_id: string
  title: string
  specification?: Record<string, unknown>
  currency?: string
  listed_price?: number | string | null
  final_price?: number | string | null
  taxes_and_fees?: number | string | null
  availability?: string
  remaining_stock?: number | null
  discount_conditions?: string[]
  cancellation_terms?: string | null
  evidence_ref?: string
  verification_status: 'verified' | 'stale' | 'unverified' | 'failed' | string
  is_recommended?: boolean
  created_at?: string
}

export interface QuoteComparisonGroup {
  group_key: string
  item_type: string
  lowest_final_price?: number | string | null
  recommended_quote_id?: string | null
  quotes: PriceQuote[]
}

export interface QuotesBundle {
  total: number
  uncovered_sources: string[]
  comparison_groups: QuoteComparisonGroup[]
  quotes: PriceQuote[]
}

export interface Approval {
  id: string
  task_id: string
  step_id?: string | null
  action_type: string
  risk_level?: string
  status: 'PENDING' | 'APPROVED' | 'REJECTED' | 'EXPIRED' | 'CONSUMED' | 'INVALIDATED_PARAM_DRIFT' | string
  summary_text: string
  amount_cny: number | string
  budget_limit_cny?: number | string | null
  canonical_params_json?: Record<string, unknown>
  params_hash: string
  approval_nonce: string
  one_time_token?: string | null
  decision_by?: string | null
  decision_channel?: string | null
  decision_note?: string | null
  expires_at: string
  decided_at?: string | null
  consumed_at?: string | null
  created_at?: string
}

export interface ExternalOrder {
  id: string
  task_id: string
  step_id?: string | null
  approval_id?: string | null
  quote_id?: string | null
  idempotency_key: string
  platform: string
  item_type: string
  item_summary: string
  external_order_no?: string | null
  status: string
  payment_status: string
  amount_cny: number | string
  currency?: string
  order_payload_json?: Record<string, unknown>
  verification_evidence_json?: Record<string, unknown>
  reconcile_attempts?: number
  last_reconciled_at?: string | null
  created_at?: string
  updated_at?: string
}

export interface AuditLogRecord {
  id: string
  trace_id?: string
  task_id?: string | null
  step_id?: string | null
  actor: string
  event_type: string
  severity: 'INFO' | 'WARN' | 'HIGH' | 'CRITICAL' | string
  target_resource?: string | null
  decision: string
  redacted_payload_json?: Record<string, unknown>
  evidence_hash?: string | null
  created_at: string
}

export interface TaskSummary {
  id: string
  title: string
  raw_input: string
  source_channel?: string
  sender_id?: string
  intent_type?: string
  status: TaskStatus
  priority?: string
  constraints_json?: TaskConstraints
  plan_json?: Record<string, unknown>
  result_summary_json?: {
    recommended_bundle?: string
    final_conclusion?: string | null
    itinerary_plan?: string | null
    hotel_recommendations?: HotelRecommendationSegment[]
    ai_insight?: string | null
    weather_summary?: string | null
    member_savings_cny?: number | string | null
    uncovered_sources?: string[]
    remediation_actions?: string[]
    [key: string]: unknown
  }
  budget_limit_cny?: number | string | null
  total_estimated_cny?: number | string | null
  skill_id?: string | null
  fault_injection?: string | null
  error_code?: string | null
  error_message?: string | null
  version?: number
  created_at: string
  updated_at?: string
  completed_at?: string | null
}

export interface TaskDetail extends TaskSummary {
  steps: TaskStep[]
  quotes: PriceQuote[]
  approvals: Approval[]
  external_orders: ExternalOrder[]
  recent_audit_logs: AuditLogRecord[]
}

export interface ReconcileResponse {
  task_id: string
  previous_status: string
  reconciled_status: string
  duplicate_side_effects: number
  reconciled_orders: ExternalOrder[]
  summary: string
}

export interface ChatMessage {
  id: string
  conversation_id?: string
  channel?: string
  direction: 'INBOUND' | 'OUTBOUND' | string
  sender_id?: string
  msg_type: string
  content: string
  structured_card_json?: Record<string, unknown>
  related_task_id?: string | null
  related_approval_id?: string | null
  external_msg_id?: string | null
  created_at?: string
}

export interface WeChatPairingStatus {
  gateway_provider: string
  pairing_status: string
  bound_account?: string | null
  qr_session_id?: string | null
  qr_code_url?: string | null
  qr_image_data_url?: string | null
  pairing_message?: string | null
  long_connection_alive?: boolean
  last_heartbeat_at?: string | null
}

export interface DeviceNode {
  id: string
  name: string
  node_type: 'BROWSER_PROFILE' | 'DESKTOP_MAC' | 'DESKTOP_WIN' | 'ANDROID_DEVICE' | 'WECHAT_GATEWAY' | string
  platform_scopes: string[]
  capabilities: string[]
  session_status: 'AUTHORIZED' | 'EXPIRED' | 'SESSION_EXPIRED' | 'LOCKED_CAPTCHA' | 'REVOKED' | 'OFFLINE' | string
  isolation_profile: string
  account_hint?: string | null
  last_heartbeat_at?: string | null
  metadata_json?: Record<string, unknown>
  created_at?: string
  updated_at?: string
}

export interface SkillRecord {
  id: string
  slug: string
  version: string
  name: string
  description: string
  source_task_id?: string | null
  status: string
  input_schema_json?: Record<string, unknown>
  required_permissions_json?: string[] | Record<string, unknown>
  workflow_template_json?: unknown
  success_count?: number
  failure_count?: number
  last_executed_at?: string | null
  created_at?: string
  updated_at?: string
}

export interface ScheduledMonitor {
  id: string
  name: string
  monitor_type: string
  cron_expr: string
  xxl_job_id?: number | null
  xxl_handler: string
  target_criteria_json?: {
    origin?: string
    destination?: string
    depart_date?: string
    item_type?: string
    threshold_cny?: number | string
    passenger_count?: number
    platforms?: string[]
    [key: string]: unknown
  }
  notify_channel?: string
  auto_create_approval?: boolean
  status: 'ACTIVE' | 'PAUSED' | 'TRIGGERED' | 'EXPIRED' | string
  last_run_at?: string | null
  next_run_at?: string | null
  last_observed_price_cny?: number | string | null
  last_result_json?: Record<string, unknown>
  run_count?: number
  created_at?: string
  updated_at?: string
}

export interface MonitorTriggerResult {
  monitor_id: string
  triggered_at: string
  observed_lowest_price_cny?: number | string | null
  threshold_cny?: number | string | null
  alert_triggered?: boolean
  notified_wechat_msg_id?: string | null
  quote_id?: string | null
  message?: string
}

export interface InjectionScanResult {
  is_malicious: boolean
  decision: 'BLOCK' | 'ALLOW' | 'SAFE' | string
  risk_score: number
  matched_rules: string[]
  sanitized_content: string
  extracted_facts?: Record<string, unknown>
  audit_log_id?: string | null
}

export interface ComponentHealth {
  status?: string
  engine?: string
  mode?: string
  primary?: string
  fallback?: string
  xxl_registered?: boolean
  active_mode?: string
  fallback_ready?: boolean
  model?: string
  latency_ms?: number
  available?: boolean
  [key: string]: unknown
}

export interface SystemHealth {
  status: string
  service?: string
  version?: string
  timestamp?: string
  components?: {
    database?: ComponentHealth
    postgres?: ComponentHealth
    redis?: ComponentHealth
    kafka?: ComponentHealth
    scheduler?: ComponentHealth
    xxljob?: ComponentHealth
    xxl_job?: ComponentHealth
    planner?: ComponentHealth
    llm?: ComponentHealth
    playwright?: ComponentHealth
    [key: string]: ComponentHealth | undefined
  }
}

export interface SystemConfig {
  planner_mode: string
  effective_planner?: string
  llm_base_url: string
  llm_model: string
  llm_model_display_name?: string
  llm_thinking_enabled?: boolean
  llm_reasoning_effort?: 'low' | 'high' | 'max' | string
  llm_api_key_configured: boolean
  llm_api_key_masked?: string | null
  default_budget_limit_cny?: number | string
  approval_ttl_seconds?: number
  sentinel_strict_mode?: boolean
}

export interface WsEventEnvelope {
  event_id?: string
  topic?: string
  event_type: string
  trace_id?: string
  task_id?: string
  timestamp?: string
  payload?: Record<string, unknown>
}

export interface ToastMessage {
  id: string
  tone: 'success' | 'warn' | 'error'
  text: string
}

export interface WeChatChannelSlot {
  id: string
  account_id: string
  account_name?: string | null
  channel_type: 'OPENCLAW_WEIXIN' | 'WECOM' | 'WECHAT_SANDBOX' | string
  external_user_id: string
  slot_label: string
  bridge_url?: string | null
  pairing_status: 'CONNECTED' | 'AWAITING_SCAN' | 'DISCONNECTED' | string
  bound_account?: string | null
  qr_session_id?: string | null
  qr_code_url?: string | null
  qr_image_data_url?: string | null
  conversation_id: string
  last_heartbeat_at?: string | null
  created_at: string
  updated_at: string
}

export interface AccountProfile {
  id: string
  username: string
  display_name: string
  role: 'OWNER' | 'MEMBER' | string
  is_active: boolean
  default_conversation_id: string
  soul?: MuseSoulConfig
  bindings_count: number
  bindings: WeChatChannelSlot[]
  created_at: string
  updated_at: string
}

export interface AccountMeResponse {
  account: AccountProfile
  memory?: {
    short_term_turn_count: number
    short_term_message_count: number
    max_history_messages: number
    preferences: Array<{ id: string; key: string; content: string; updated_at: string }>
  }
  browser_profiles?: {
    available: boolean
    account_id: string
    profiles_dir: string
    isolated_profiles: number
    initialized_profiles: number
    profiles: Record<string, boolean>
  }
}

export interface AuthTokenResponse {
  access_token: string
  token_type: string
  account: AccountProfile
}

export interface MemoryItem {
  id: string
  key: string
  category?: string
  content: string
  updated_at?: string
}

export interface MemorySnapshot {
  conversation_id: string
  short_term_turn_count: number
  short_term_message_count: number
  max_history_messages: number
  reset_at?: string | null
  preferences: MemoryItem[]
}

export type MuseRoom =
  | 'chat'
  | 'goals'
  | 'library'
  | 'ideas'
  | 'feed'
  | 'sentinel'

export type MusePersonaId = 'marlo' | 'nova' | 'cloud' | 'aura'

export interface MuseSoulConfig {
  agentName: string
  persona: MusePersonaId
  tone: 'warm' | 'concise' | 'executive'
  proactivity: 'high' | 'balanced' | 'quiet'
  bio: string
}

export interface SideChatThread {
  id: string
  title: string
  conversation_id: string
  emoji: string
  createdAt: string
}

export interface MuseToolTrace {
  tool: string
  label: string
  icon: string
  summary: string
  ok: boolean
  duration_ms?: number
}

export interface MuseArtifact {
  id: string
  account_id: string
  task_id?: string | null
  conversation_id?: string | null
  artifact_type: 'HTML_APP' | 'MARKDOWN_DOC' | 'CSV_TABLE' | 'JSON_DATA' | string
  title: string
  summary: string
  mime_type: string
  preview_url: string
  content?: string
  metadata?: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface MuseIdeaItem {
  id: string
  tag: string
  emoji?: string
  title: string
  desc: string
  prompt?: string
  scenario?: 'travel' | 'injection' | 'monitor' | 'self_drive'
}

export interface MuseBriefingResult {
  generated_at: string
  headline: string
  weather_summary: string
  content: string
  artifact: MuseArtifact
}



