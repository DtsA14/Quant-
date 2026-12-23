export type BaseCurrency = "IDR" | "USD";
export type FlowStatus = "POSITIVE" | "NEUTRAL" | "NEGATIVE" | "UNKNOWN";

export interface ProvenanceMetric {
  metric_id: string;
  dimension: "STOCK" | "FLOW" | "POSITIONING" | "PRICE_ACTION";
  provider: string;
  value: number | null;
  unit: string;
  weekly_flow: number | null;
  observation_date: string;
  published_at: string;
  source_url: string;
  is_stale: boolean;
  change_30d_usd_b?: number;
  drawdown_from_1y_ath_pct?: number;
}

export interface LiveTick {
  ticker: string;
  symbol: string;
  price: number;
  open_24h: number;
  high_24h: number;
  low_24h: number;
  volume_24h: number;
  updated_at_utc: string;
  funding_rate_pct?: number;
  open_interest?: number;
  mark_price?: number;
}

export interface FxCarrySimulation {
  pair: string;
  reference_rate: number | null;
  assumed_asset_carry_pct: number;
  scenarios: {
    label: string;
    fx_shift_pct: number;
    projected_rate: number | null;
    net_return_in_base_pct: number;
  }[];
}

export interface InstrumentItem {
  ticker: string;
  name: string;
  bucket: "CAPITAL_PRESERVATION" | "EARLY_CAPITAL_ROTATION" | "INDONESIA_ROTATION" | "SPECULATIVE_ASYMMETRIC";
  currency: string;
  is_custom?: boolean;
  fx_exposure_note?: string;
  fx_carry_simulation?: FxCarrySimulation | null;
  live_tick?: LiveTick;
  price_action: {
    last_close?: number;
    observation_date?: string;
    trading_days_old?: number;
    is_stale: boolean;
    history_bars?: number;
    history_status?: "FULL" | "INSUFFICIENT_HISTORY";
    available_trend_indicators?: string[];
    ema20?: number;
    sma50?: number | null;
    sma200?: number | null;
    atr14?: number;
    realized_vol_60d_pct?: number;
    adtv_20d?: number | null;
    relative_strength?: {
      rs_20d: number | null;
      rs_60d: number | null;
      rs_120d: number | null;
      rs_composite_score: number;
      available_horizons?: string[];
    };
  };
  flow_and_positioning: {
    flow_20d_status: FlowStatus;
    flow_score: number | null;
    detail?: string;
  };
  execution_levels: {
    current_price?: number;
    pullback_entry: number | null;
    breakout_entry: number | null;
    target_1?: number | null;
    target_2?: number | null;
    stop_loss?: number | null;
    rr_current: number | null;
    rr_pullback: number | null;
    rr_breakout: number | null;
  };
  scores: {
    opportunity_score: number | null;
    momentum_score: number | null;
    risk_score: number | null;
    evidence_confidence: "HIGH" | "MEDIUM" | "LOW";
    risk_gate_triggered?: boolean;
  };
  formula_breakdown?: {
    opportunity?: string;
    momentum?: string;
    risk?: string;
  };
  alert_status?: string;
  verdict: string;
}

export interface SbnBondResult {
  ticker: string;
  name: string;
  bucket: string;
  sub_category: string;
  currency: string;
  observation_date: string;
  source_url: string;
  bond_specs: {
    clean_price_pct: number;
    accrued_interest_pct?: number;
    dirty_price_pct?: number;
    coupon_rate_pct: number;
    maturity_date: string;
    years_to_maturity: number;
    tax_rate_pct: number;
    ytm_gross_pct: number;
    net_current_yield_pct: number;
    macaulay_duration_yrs: number;
    modified_duration_yrs: number;
    convexity: number;
  };
  ownership_stock: {
    foreign_holding_idr_t: number | null;
    foreign_mom_change_idr_t: number | null;
    note: string;
  };
  scenario_math: {
    horizon_months: number;
    target_yield_shift_bps: number;
    target_yield_pct: number;
    target_total_return_net_pct: number;
    stop_yield_shift_bps: number;
    stop_yield_pct: number;
    stop_mtm_drawdown_pct: number;
    risk_reward_ratio: number | null;
  };
  scores: {
    opportunity_score: number;
    momentum_score: number;
    risk_score: number;
    evidence_confidence: string;
  };
  verdict: string;
  warning: string;
}

export interface FlowReconciliationItem {
  provider: string;
  asset_class: string;
  period: string;
  dimension: "FLOW" | "STOCK";
  net_flow_usd_b: number;
  stock_usd_t?: number | null;
  universe_note: string;
  interpretation: string;
  confidence: "HIGH" | "MEDIUM" | "LOW";
  source_url?: string | null;
}

export interface Matrix4DRow {
  market: string;
  stock_ownership: string;
  net_flow: string;
  positioning: string;
  price_action: string;
}

export interface IndonesiaDeepDive {
  macro_kpis: {
    ihsg_close: number;
    ihsg_1d_pct: number | null;
    ihsg_prev_obs_date?: string | null;
    ihsg_ytd_pct: number;
    ihsg_obs_date?: string;
    net_foreign_1d_idr_b: number;
    net_foreign_ytd_idr_t: number;
    net_foreign_obs_date?: string;
    net_foreign_ytd_obs_date?: string;
    bi_rate_pct: number;
    sbn_10y_yield_pct: number;
    fx_reserves_usd_b: number;
    usdidr: number;
  };
  idx_stocks: {
    ticker: string;
    name: string;
    last_close: number | null;
    flow_20d_status: string;
    flow_score: number | null;
    verdict: string;
    net_1d_idr_b: number | null;
    net_5d_idr_b: number | null;
    net_20d_idr_b: number | null;
    net_ytd_idr_t: number | null;
    note: string;
    has_manual_override: boolean;
  }[];
  hsc_blacklist?: {
    ticker: string;
    sector: string;
    risk: string;
  }[];
  index_review_calendar: {
    index_provider: string;
    event: string;
    target_date: string;
    impact: string;
    status: string;
  }[];
}

export interface CftcTffEntry {
  observation_date?: string;
  asset_mgr_net?: number;
  asset_mgr_52w_index?: number;
  asset_mgr_3y_index?: number;
  lev_funds_net?: number;
  lev_funds_52w_index?: number;
  lev_funds_3y_index?: number;
  divergence_score?: number;
  error?: string;
}

export interface AlertTrigger {
  ticker: string;
  severity: "OPPORTUNITY" | "WATCH" | "RISK";
  trigger_type: string;
  current_price: number;
  trigger_level: number;
  distance_pct: number;
  verdict: string;
  message: string;
}

export interface ChecklistAutoItem {
  id: string;
  cadence: "daily" | "weekly" | "monthly";
  status: "OK" | "WATCH" | "ACTION";
  auto_checked: boolean;
  summary: string;
}

export interface SnapshotHistoryItem {
  id: number;
  generated_at_utc: string;
  base_currency: string;
  mode: string;
}

export interface RadarSnapshot {
  meta: {
    engine_version: string;
    mode: string;
    generated_at_utc: string;
    base_currency: BaseCurrency;
    db_overrides_applied?: number;
    disclaimer?: string;
  };
  macro_plumbing: Record<string, ProvenanceMetric>;
  cftc_cot: Record<
    string,
    {
      managed_money_52w_index: number;
      managed_money_3y_index?: number;
      producers_52w_index: number;
      producers_3y_index?: number;
      divergence_score: number;
      divergence_3y_score?: number;
      observation_date?: string;
    }
  >;
  cftc_tff?: Record<string, CftcTffEntry>;
  flow_reconciliation?: FlowReconciliationItem[];
  matrix_4d?: Matrix4DRow[];
  indonesia_deep_dive?: IndonesiaDeepDive;
  alert_triggers?: AlertTrigger[];
  data_health?: {
    status: "OK" | "WARN";
    checked_at_utc: string;
    warnings_count: number;
    warnings: {
      source: string;
      target: string;
      severity: "WARN" | "ERROR";
      observation_date?: string | null;
      message: string;
    }[];
  };
  checklist_auto?: ChecklistAutoItem[];
  fixed_income_sbn: SbnBondResult[];
  instruments: InstrumentItem[];
}

export interface HealthStatus {
  status: string;
  version: string;
  mode: string;
  database_backend: string;
  cache_backend: string;
  scheduler_running: boolean;
  binance_ws_connected: boolean;
  live_crypto_symbols: string[];
  last_snapshot_utc: string | null;
}

export type AIProvider = "deepseek" | "openrouter";

export interface NewsFeedItem {
  title: string;
  link: string;
  published: string;
  source: string;
  topic: string;
  snippet: string;
}

export interface DeterministicValidation {
  status: "PASS" | "QUARANTINE" | "REJECT";
  source_tier: string;
  corroborating_sources?: number;
  reasons: string[];
}

export interface ExtractedFlowOverride {
  ticker: string;
  flow_score: number;
  flow_20d_status: "POSITIVE" | "NEUTRAL" | "NEGATIVE";
  fundamental_score?: number | null;
  note: string;
  source_url?: string | null;
  evidence_quote?: string;
  validation?: DeterministicValidation;
}

export interface ExtractedFundFlow extends FlowReconciliationItem {
  evidence_quote?: string;
  validation?: DeterministicValidation;
}

export type AssetDiscoveryCategory = "AUTO" | "INDONESIA" | "GLOBAL" | "COMMODITIES" | "CRYPTO";

export interface SuggestedBeiTicker {
  ticker: string;
  name: string;
  category?: "INDONESIA" | "GLOBAL" | "COMMODITIES" | "CRYPTO";
  currency?: "IDR" | "USD";
  signal_direction: string;
  reason: string;
  evidence_quote?: string;
  source_url?: string | null;
  source_tier?: string;
  last_price?: number | null;
  last_price_idr?: number | null;
  ret_20d_pct?: number | null;
  median_turnover_idr_b?: number | null;
  median_turnover_usd_m?: number | null;
  history_days?: number;
  discovered_at_utc?: string;
}

export interface CustomBeiInstrument {
  ticker: string;
  name: string;
  category?: "INDONESIA" | "GLOBAL" | "COMMODITIES" | "CRYPTO";
  bucket: string;
  currency: string;
  benchmark: string;
  asset_class: string;
  is_custom?: boolean;
  reason?: string;
  source_url?: string | null;
  added_at_utc?: string;
}

export interface AIExtractResponse {
  provider: string;
  model: string;
  used_native_web_search: boolean;
  summary: string;
  flow_overrides: ExtractedFlowOverride[];
  fund_flows: ExtractedFundFlow[];
  suggested_bei_tickers?: SuggestedBeiTicker[];
  warnings: string[];
  citations: { title: string; url: string; published: string }[];
  usage?: Record<string, unknown> | null;
}

export interface AIBriefResponse {
  provider: string;
  model: string;
  generated_at_utc: string;
  snapshot_generated_at?: string;
  base_currency?: BaseCurrency;
  regime_label: string;
  headline: string;
  macro_pulse: string[];
  news_sentiment_catalysts?: string[];
  rss_headlines_used?: number;
  top_actionable_setups: { ticker: string; verdict: string; rationale: string }[];
  risks_and_red_flags: string[];
  daily_action_checklist: string[];
  usage?: Record<string, unknown> | null;
}

export interface ValidatedAutoRecord {
  id: string;
  kind: "flow_override" | "fund_flow";
  task: string;
  created_at_utc: string;
  resolved_at_utc?: string;
  resolved_action?: string;
  data: Record<string, unknown>;
  validation: {
    final_decision: "PASS" | "QUARANTINE" | "REJECT";
    deterministic_status: string;
    source_tier: string;
    corroborating_sources: number;
    deterministic_reasons: string[];
    critic_decision: string;
    critic_reason: string;
    layer_c_decision?: string;
    layer_c_reason?: string;
    layer_c_corroborating_url?: string | null;
  };
}

export interface AutoPipelineStatus {
  storage_backend: string;
  updated_at_utc: string | null;
  last_run: {
    run_id: string;
    ran_at_utc: string;
    mode: string;
    provider: string;
    model: string;
    base_currency: string;
    stats: {
      auto_applied_count: number;
      quarantined_count: number;
      rejected_count: number;
      layer_c_checked?: number;
      layer_c_promoted?: number;
      layer_c_rejected?: number;
      suggested_bei_count?: number;
    };
    task_summaries: {
      task: string;
      status: string;
      summary: string;
      extracted_overrides?: number;
      extracted_fund_flows?: number;
      citations_count?: number;
    }[];
  } | null;
  latest_brief: AIBriefResponse | null;
  quarantine_queue: ValidatedAutoRecord[];
  auto_applied_log: ValidatedAutoRecord[];
  rejected_log: ValidatedAutoRecord[];
  custom_universe?: CustomBeiInstrument[];
  suggested_bei_tickers?: SuggestedBeiTicker[];
  dismissed_bei_tickers?: string[];
}
