export type AdminTab =
  | 'overview'
  | 'tenants'
  | 'users'
  | 'agents'
  | 'config'
  | 'audit'
  | 'growth';

export interface AdminOverviewData {
  operator_email: string;
  maintenance_mode: boolean;
  revenue: {
    mrr_usd: number;
    estimated_ai_cost_usd_30d: number;
    gross_margin_usd: number;
    pending_payments_count: number;
    pending_payments_amount_usd: number;
  };
  tenants: {
    total: number;
    active: number;
    suspended: number;
    trialing: number;
    total_clients: number;
    total_memberships: number;
    by_tier: Record<string, number>;
  };
  agent_fleet: {
    total_agents: number;
    active_agents: number;
    runs_24h: number;
    failed_runs_24h: number;
    tokens_24h: number;
    messages_24h: number;
  };
  subsystems: {
    database: { status: string; provider: string };
    email_gateway: { status: string; provider: string; agent_domain: string };
    whatsapp_gateway: { status: string; configured_number: string | null };
    llm_router: { status: string; provider: string };
    zoho_books: { status: string };
  };
  recent_audits: AdminAuditLogEntry[];
}

export interface PlatformSuperAdmin {
  id: string;
  email: string;
  name?: string | null;
  is_active: boolean;
  is_root: boolean;
  notes?: string | null;
  added_by?: string | null;
  last_login_at?: string | null;
  created_at?: string | null;
}

export interface CrossTenantUserMembership {
  id: string;
  organization_id: string;
  organization_name: string;
  org_type: string;
  role: string;
  title?: string | null;
  is_primary: boolean;
}

export interface CrossTenantUser {
  id: string;
  email: string;
  name?: string | null;
  role: string;
  is_platform_admin: boolean;
  last_seen_at?: string | null;
  membership_count: number;
  memberships: CrossTenantUserMembership[];
}

export interface AdminTenantDetail {
  organization: {
    id: string;
    name: string;
    org_type: string;
    plan_tier: string;
    subscription_status: string;
    is_active: boolean;
    max_clients: number;
    booster_packs_count: number;
    trial_ends_at?: string | null;
    billing_email?: string | null;
    white_label_logo_url?: string | null;
    custom_portal_subdomain?: string | null;
    storage_strategy?: string | null;
    custom_gdrive_folder_id?: string | null;
    created_at?: string | null;
  };
  clients: Array<{
    id: string;
    name: string;
    industry?: string | null;
    status: string;
    agent_enabled: boolean;
    agent_email?: string | null;
    created_at?: string | null;
  }>;
  members_count: number;
  memberships: Array<{
    id: string;
    user_id: string;
    email?: string | null;
    name?: string | null;
    role: string;
    title?: string | null;
    is_primary: boolean;
    created_at?: string | null;
  }>;
  firm_members: Array<{
    id: string;
    name: string;
    email: string;
    role: string;
    status: string;
  }>;
  payments: Array<{
    id: string;
    plan_tier: string;
    amount_usd: number;
    currency: string;
    payment_method: string;
    status: string;
    reference_number?: string | null;
    created_at?: string | null;
  }>;
  telemetry_30d: {
    agent_runs: number;
    tokens_used: number;
    estimated_cost_usd: number;
  };
  recent_audits: AdminAuditLogEntry[];
}

export interface AdminAgentFleetEntry {
  id?: string;
  name?: string;
  section?: string;
  preferred_channel?: string;
  autonomy_level?: string;
  runs_7d?: number;
  failed_7d?: number;
  latest_run_status?: string | null;
  latest_run_at?: string | null;
  latest_run_id?: string | null;
  client_id: string;
  client_name: string;
  organization_id?: string | null;
  organization_name: string;
  agent_enabled?: boolean;
  agent_email?: string | null;
  agent_whatsapp_number?: string | null;
  agent_persona_name?: string | null;
  agent_tone?: string | null;
  agent_autonomy_mode?: string | null;
  total_runs?: number;
  failed_runs?: number;
  inbound_messages?: number;
  outbound_messages?: number;
  last_run?: {
    id: string;
    trigger_type: string;
    status: string;
    summary?: string | null;
    started_at?: string | null;
  } | null;
}

export interface AdminAgentRunEntry {
  id: string;
  client_id: string;
  client_name: string;
  trigger_type: string;
  status: string;
  summary?: string | null;
  actions_taken: any[];
  reasoning_trace: any[];
  tokens_used: number;
  estimated_cost_usd: number;
  started_at?: string | null;
  finished_at?: string | null;
  error_message?: string | null;
}

export interface AdminAgentMessageEntry {
  id: string;
  client_id: string;
  client_name: string;
  channel: string;
  direction: string;
  sender_address?: string | null;
  recipient_address?: string | null;
  subject?: string | null;
  body_preview?: string | null;
  status: string;
  created_at?: string | null;
}

export interface GatewayHealthData {
  email_gateway: {
    status: string;
    provider?: string;
    webhook_secret_configured?: boolean;
    domain?: string;
    webhook_url?: string;
    mailjet_configured?: boolean;
    smtp_configured: boolean;
    smtp_host?: string | null;
    smtp_port?: number | null;
    imap_configured?: boolean;
    imap_host?: string | null;
    agent_email_domain?: string | null;
    poll_interval_seconds?: number;
    recent_outbound_24h?: number;
    recent_inbound_24h?: number;
    failed_24h?: number;
    mx_configured?: boolean;
    mx_records?: string[];
    expected_mx?: string;
    parse_route_configured?: boolean;
    parse_route_url?: string | null;
    parse_route_email?: string | null;
    all_parse_routes?: Array<{ id?: any; email: string; url: string; api_key?: string | null }>;
    error?: string | null;
    last_inbound_at?: string | null;
    recent_unroutable_emails?: Array<{
      recipient: string;
      sender?: string | null;
      reason?: string | null;
      created_at?: string | null;
    }>;
    recent_inbound_emails?: Array<{
      client_id: string;
      agent_id: string;
      sender: string;
      recipient: string;
      subject?: string | null;
      attachments_count: number;
      triage_category?: string | null;
      delivery_dispatched?: boolean | null;
      created_at?: string | null;
    }>;
  };
  whatsapp_gateway: {
    status: string;
    provider: string;
    platform_number?: string | null;
    phone_number_id_configured: boolean;
    access_token_configured: boolean;
    verify_token_configured: boolean;
    recent_outbound_24h: number;
    recent_inbound_24h: number;
    failed_24h: number;
  };
}

export interface AdminAuditLogEntry {
  id: string;
  timestamp?: string | null;
  client_id?: string | null;
  actor_email: string;
  action: string;
  source_type?: string | null;
  source_reference?: string | null;
  details: Record<string, any>;
}

export interface TenantTelemetryBreakdown {
  period_days: number;
  summary: {
    total_tenants: number;
    total_mrr_usd: number;
    total_tokens: number;
    total_ai_cost_usd: number;
    gross_margin_usd: number;
  };
  tenants: Array<{
    organization_id: string;
    organization_name: string;
    plan_tier: string;
    subscription_status: string;
    is_active: boolean;
    client_count: number;
    max_clients: number;
    agent_runs: number;
    failed_runs: number;
    tokens_used: number;
    estimated_ai_cost_usd: number;
    mrr_usd: number;
    gross_margin_usd: number;
    margin_pct: number;
  }>;
}

export interface StockAgentTemplate {
  template_id: string;
  name: string;
  short_name: string;
  section: string;
  category: string;
  description: string;
  icon: string;
  badge: string;
  capabilities: string[];
  default_tools: string[];
  requires_vendor_master: boolean;
  default_autonomy: string;
  suggested_channels: string[];
  live_deployments_count: number;
  id?: string;
  is_stock_template?: boolean;
  client_id?: string;
  client_name?: string;
  source_type?: string;
  source_identifier?: string;
  schedule?: string;
  human_instructions?: string;
  agent_email?: string;
  total_runs_count?: number;
  last_run_at?: string;
  last_run_status?: string;
  is_active?: boolean;
}

export interface ClientVendorRecord {
  id?: number;
  client_id: string;
  vendor_name: string;
  vendor_code?: string | null;
  tin_number?: string | null;
  bank_name?: string | null;
  bank_branch?: string | null;
  account_number?: string | null;
  account_name?: string | null;
  momo_number?: string | null;
  momo_network?: string | null;
  default_wht_rate: number;
  payment_terms: string;
  contact_email?: string | null;
  contact_phone?: string | null;
  telegram_chat_id?: string | null;
  preferred_channel: string;
  status: string;
}

export interface DeployStockAgentPayload {
  client_id: string;
  agent_template_id: string;
  agent_name?: string;
  autonomy_level: string;
  preferred_channel: string;
  telegram_space_bindings?: Array<{
    chat_id: string;
    space_type: string;
    space_title?: string;
    linked_party_id?: string;
  }>;
  vendors?: Array<{
    vendor_name: string;
    tin_number?: string;
    bank_name?: string;
    bank_branch?: string;
    account_number?: string;
    account_name?: string;
    momo_number?: string;
    momo_network?: string;
    default_wht_rate?: number;
    payment_terms?: string;
    contact_email?: string;
    contact_phone?: string;
    preferred_channel?: string;
  }>;
  custom_prompt?: string;
}
