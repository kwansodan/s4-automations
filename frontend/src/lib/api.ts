/**
 * Typed REST API client for S4 Accounting Automations Suite.
 * Built with dual-layer resilient fallback (Relative Proxy -> Direct Backend).
 */

import type { OtpRequestResponse, OtpVerifyResponse, AuthUser } from '../types/auth';
import type { DashboardStats, PipelineProgress } from '../types/pipeline';
import type { SheetsReviewData } from '../types/sheets';
import type { SystemConfig, DiagnosticsResult } from '../types/config';
import type {
  PipelineSimulationResult,
  BankTransactionRecord,
  MonthEndCloseChecklist,
  CloseChecklistItem,
  SubledgerTieOutSummary,
  PreFlightDiscoverySummary,
  PostCloseVerificationSummary,
  AvailableStockAgentItem,
  IngestionPipeline,
} from '../types/client';
import type {
  ClientContact,
  FirmTeamMember,
  ContactStats,
  InviteClientContactPayload,
  InviteTeamMemberPayload,
} from '../types/contacts';

import type {
  AdminOverviewData,
  PlatformSuperAdmin,
  CrossTenantUser,
  AdminTenantDetail,
  AdminAgentFleetEntry,
  AdminAgentRunEntry,
  AdminAgentMessageEntry,
  GatewayHealthData,
  AdminAuditLogEntry,
  TenantTelemetryBreakdown,
  StockAgentTemplate,
  ClientVendorRecord,
  DeployStockAgentPayload,
} from '../types/admin';

const DIRECT_BACKEND_URL = 'https://autapi.service4gh.com';

function resolveApiBase(): string {
  if (typeof window !== 'undefined') {
    try {
      const saved = localStorage.getItem('S4_API_URL');
      if (saved) {
        const clean = saved.replace(/\/$/, '');
        // Purge dummy or unresolvable placeholder hosts stored from earlier templates
        if (clean.includes('yourdomain.com') || clean.includes('example.com') || clean.includes('localhost:8000')) {
          localStorage.removeItem('S4_API_URL');
        } else {
          return clean;
        }
      }
    } catch {
      // Ignore localStorage access restrictions
    }
  }

  if (typeof import.meta !== 'undefined' && import.meta.env?.VITE_API_URL) {
    const envUrl = import.meta.env.VITE_API_URL.replace(/\/$/, '');
    if (!envUrl.includes('yourdomain.com') && !envUrl.includes('example.com')) {
      return envUrl;
    }
  }

  return '';
}


const API_BASE = resolveApiBase();

function getAuthHeaders(additionalHeaders: Record<string, string> = {}): Record<string, string> {
  const headers: Record<string, string> = { ...additionalHeaders };
  if (typeof localStorage !== 'undefined') {
    const token = localStorage.getItem('S4_AUTH_TOKEN');
    if (token) {
      headers['Authorization'] = `Bearer ${token}`;
    }
    const impersonateOrgId = localStorage.getItem('S4_IMPERSONATE_ORG_ID');
    if (impersonateOrgId) {
      headers['X-Impersonate-Org-Id'] = impersonateOrgId;
    }
  }
  return headers;
}

/**
 * Builds the ordered list of URLs to try for a given path.
 *
 * Both directions matter, so the fallback is bidirectional:
 *  - An absolute base (VITE_API_URL / S4_API_URL) fails when the client's DNS resolver
 *    hijacks or sinkholes the backend host, while the same-origin proxy still works
 *    because the rewrite is resolved server-side.
 *  - A relative base fails when no proxy sits in front of the app, while the direct
 *    backend is reachable.
 */
function buildCandidateUrls(path: string): string[] {
  const candidates = [`${API_BASE}${path}`];

  // If we started from an absolute base, retry through the same-origin proxy.
  if (API_BASE) candidates.push(path);

  // Always keep the known production backend as a last resort.
  candidates.push(`${DIRECT_BACKEND_URL}${path}`);

  return candidates.filter((url, i) => Boolean(url) && candidates.indexOf(url) === i);
}

function describeHost(url: string): string {
  try {
    const base = typeof window !== 'undefined' ? window.location.origin : 'http://localhost';
    return new URL(url, base).host;
  } catch {
    return url;
  }
}

export class ApiError extends Error {
  status: number;
  statusText: string;
  url: string;
  method: string;
  requestPayload?: any;
  responseData?: any;
  traceback?: string;
  errorType?: string;
  troubleshootingHint?: string;

  constructor({
    message,
    status,
    statusText,
    url,
    method,
    requestPayload,
    responseData,
    traceback,
    errorType,
    troubleshootingHint,
  }: {
    message: string;
    status: number;
    statusText: string;
    url: string;
    method: string;
    requestPayload?: any;
    responseData?: any;
    traceback?: string;
    errorType?: string;
    troubleshootingHint?: string;
  }) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.statusText = statusText;
    this.url = url;
    this.method = method;
    this.requestPayload = requestPayload;
    this.responseData = responseData;
    this.traceback = traceback;
    this.errorType = errorType;
    this.troubleshootingHint = troubleshootingHint;
  }
}

/**
 * Fetch with bidirectional fallback across every candidate URL with telemetry.
 */
async function resilientFetch(path: string, options: RequestInit = {}): Promise<Response> {
  const method = (options.method || 'GET').toUpperCase();
  const candidates = buildCandidateUrls(path);
  const failedHosts: string[] = [];

  // Normalize headers and guarantee Content-Type for JSON payloads
  const headersRecord: Record<string, string> = {};
  if (options.headers) {
    if (options.headers instanceof Headers) {
      options.headers.forEach((v, k) => {
        headersRecord[k] = v;
      });
    } else if (Array.isArray(options.headers)) {
      options.headers.forEach(([k, v]) => {
        headersRecord[k] = v;
      });
    } else {
      Object.assign(headersRecord, options.headers);
    }
  }

  const hasContentType = Object.keys(headersRecord).some(
    (k) => k.toLowerCase() === 'content-type'
  );
  if (
    !hasContentType &&
    typeof options.body === 'string' &&
    (options.body.trim().startsWith('{') || options.body.trim().startsWith('['))
  ) {
    headersRecord['Content-Type'] = 'application/json';
  }

  // Automatically attach Bearer token and active impersonation header from localStorage if not explicitly supplied
  const hasAuth = Object.keys(headersRecord).some(
    (k) => k.toLowerCase() === 'authorization'
  );
  const hasImpersonate = Object.keys(headersRecord).some(
    (k) => k.toLowerCase() === 'x-impersonate-org-id'
  );
  if (typeof localStorage !== 'undefined') {
    if (!hasAuth) {
      const token = localStorage.getItem('S4_AUTH_TOKEN');
      if (token) {
        headersRecord['Authorization'] = `Bearer ${token}`;
      }
    }
    if (!hasImpersonate) {
      const impersonateOrgId = localStorage.getItem('S4_IMPERSONATE_ORG_ID');
      if (impersonateOrgId) {
        headersRecord['X-Impersonate-Org-Id'] = impersonateOrgId;
      }
    }
  }

  const effectiveOptions: RequestInit = {
    ...options,
    headers: headersRecord,
  };

  let requestBodyParsed: any = undefined;
  if (options.body && typeof options.body === 'string') {
    try {
      requestBodyParsed = JSON.parse(options.body);
    } catch {
      requestBodyParsed = options.body;
    }
  }

  for (let i = 0; i < candidates.length; i++) {
    const url = candidates[i];
    const candidateStart = performance.now();
    try {
      const response = await fetch(url, effectiveOptions);
      const durationMs = Math.round(performance.now() - candidateStart);

      // Report to in-app Network Inspector
      if (typeof window !== 'undefined' && (window as any).__S4_REPORT_NETWORK__) {
        (window as any).__S4_REPORT_NETWORK__({
          id: `req_${Date.now()}_${Math.random().toString(36).substr(2, 5)}`,
          timestamp: new Date().toISOString(),
          timeDisplay: new Date().toLocaleTimeString(),
          method,
          url,
          status: response.status,
          statusText: response.statusText,
          durationMs,
          requestBody: requestBodyParsed,
          isError: !response.ok,
        });
      }

      return response;
    } catch (err: any) {
      const durationMs = Math.round(performance.now() - candidateStart);
      failedHosts.push(describeHost(url));
      console.warn(`⚠️ [S4 API] ${url} failed at the network layer (${err?.message || err}).`);

      if (typeof window !== 'undefined' && (window as any).__S4_REPORT_NETWORK__) {
        (window as any).__S4_REPORT_NETWORK__({
          id: `req_${Date.now()}_${Math.random().toString(36).substr(2, 5)}`,
          timestamp: new Date().toISOString(),
          timeDisplay: new Date().toLocaleTimeString(),
          method,
          url,
          status: 0,
          statusText: 'Network Failed',
          durationMs,
          requestBody: requestBodyParsed,
          isError: true,
          errorMsg: err?.message || String(err),
        });
      }
    }
  }

  const networkErrMessage = `Cannot reach S4 backend - tried ${failedHosts.join(', ')}. The browser network request could not complete.`;

  if (typeof window !== 'undefined' && (window as any).__S4_REPORT_ERROR__) {
    (window as any).__S4_REPORT_ERROR__({
      severity: 'critical',
      category: 'network',
      title: `Network Failure: ${method} ${path}`,
      message: networkErrMessage,
      endpoint: path,
      method,
      requestPayload: requestBodyParsed,
      troubleshootingHint: 'Verify the FastAPI backend is running on port 8000 and CORS allows requests from this origin.',
    });
  }

  throw new ApiError({
    message: networkErrMessage,
    status: 0,
    statusText: 'Network Refused',
    url: path,
    method,
    requestPayload: requestBodyParsed,
    troubleshootingHint: 'Check if backend server is running and reachable.',
  });
}

async function handleResponse<T>(
  res: Response,
  context = 'API request',
  payload?: any,
  options?: { silent?: boolean }
): Promise<T> {
  const method = res.url ? 'HTTP' : 'API';
  if (!res.ok) {
    let errorDetail = '';
    let responseJson: any = null;
    let traceback: string | undefined = undefined;
    let errorType = 'HttpError';
    let formattedErrors: string[] = [];

    try {
      responseJson = await res.json();
      errorDetail = responseJson.message || responseJson.detail || JSON.stringify(responseJson);
      traceback = responseJson.traceback;
      errorType = responseJson.error_type || errorType;
      if (Array.isArray(responseJson.formatted_errors)) {
        formattedErrors = responseJson.formatted_errors;
      } else if (Array.isArray(responseJson.detail)) {
        formattedErrors = responseJson.detail.map((d: any) => `[${(d.loc || []).join('.')}]: ${d.msg}`);
      }
    } catch {
      errorDetail = await res.text().catch(() => '');
    }

    let hint = 'Review the detailed error response and request payload below.';
    if (res.status === 401 || res.status === 403) {
      hint = 'Authentication or authorization failed. Check your API keys, OAuth tokens, or Service Account permissions.';
    } else if (res.status === 404) {
      hint = 'Resource or endpoint not found. Verify the client ID, date, or folder path.';
    } else if (res.status === 422) {
      hint = formattedErrors.length ? `Schema validation failed: ${formattedErrors.join(', ')}` : 'Payload failed field validation.';
    } else if (res.status >= 500) {
      hint = 'Server exception occurred. Inspect the Python traceback below to pinpoint the failing line in the backend.';
    }

    const fullMessage = `${context} failed (${res.status}): ${errorDetail || res.statusText}`;

    // Auto-purge expired session tokens and notify AuthContext
    if (res.status === 401 && typeof window !== 'undefined' && typeof localStorage !== 'undefined') {
      const hadToken = Boolean(localStorage.getItem('S4_AUTH_TOKEN'));
      if (hadToken) {
        localStorage.removeItem('S4_AUTH_TOKEN');
        localStorage.removeItem('S4_AUTH_USER');
        window.dispatchEvent(new CustomEvent('s4:auth:expired', { detail: { message: errorDetail } }));
      }
    }

    // Auto-report to in-app ErrorContext & pop notification (unless explicitly silenced)
    if (!options?.silent && typeof window !== 'undefined' && (window as any).__S4_REPORT_ERROR__) {
      (window as any).__S4_REPORT_ERROR__({
        severity: res.status >= 500 ? 'critical' : res.status === 422 ? 'warning' : 'error',
        category: res.status === 422 ? 'validation' : 'api',
        title: `${context} Error (${res.status} ${res.statusText})`,
        message: fullMessage,
        status: res.status,
        endpoint: res.url,
        method,
        requestPayload: payload,
        responseData: responseJson || errorDetail,
        traceback,
        troubleshootingHint: hint,
      });
    }

    throw new ApiError({
      message: fullMessage,
      status: res.status,
      statusText: res.statusText,
      url: res.url,
      method,
      requestPayload: payload,
      responseData: responseJson || errorDetail,
      traceback,
      errorType,
      troubleshootingHint: hint,
    });
  }

  const contentType = res.headers.get('content-type') || '';
  if (contentType.includes('application/json')) {
    return res.json() as Promise<T>;
  }
  return (await res.text()) as unknown as T;
}

// -------------------------------------------------------------------------
// Auth API Endpoints
// -------------------------------------------------------------------------

export async function requestOtpApi(email: string): Promise<OtpRequestResponse> {
  const res = await resilientFetch('/api/auth/otp/request', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email }),
  });
  return handleResponse<OtpRequestResponse>(res, 'Request OTP');
}

export async function verifyOtpApi(email: string, otp: string): Promise<OtpVerifyResponse> {
  const res = await resilientFetch('/api/auth/otp/verify', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, otp }),
  });
  return handleResponse<OtpVerifyResponse>(res, 'Verify OTP');
}

export async function loginWithPasswordApi(email: string, password: string): Promise<OtpVerifyResponse> {
  const res = await resilientFetch('/api/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password }),
  });
  return handleResponse<OtpVerifyResponse>(res, 'Login with password');
}

export async function fetchCurrentUser(): Promise<{ authenticated: boolean; user: AuthUser }> {
  const res = await resilientFetch('/api/auth/me', {
    headers: getAuthHeaders(),
  });
  return handleResponse<{ authenticated: boolean; user: AuthUser }>(res, 'Fetch current user');
}

export async function switchActiveOrganization(organizationId: string): Promise<{ success: boolean; message: string; user: AuthUser }> {
  const res = await resilientFetch('/api/auth/switch-org', {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ organization_id: organizationId }),
  });
  return handleResponse<{ success: boolean; message: string; user: AuthUser }>(res, 'Switch organization context');
}

export async function fetchUserOrganizations(): Promise<{ organizations: any[]; current_organization: any }> {
  const res = await resilientFetch('/api/auth/organizations', {
    headers: getAuthHeaders(),
  });
  return handleResponse<{ organizations: any[]; current_organization: any }>(res, 'Fetch user organizations');
}

// -------------------------------------------------------------------------
// Dashboard & Pipeline Endpoints
// -------------------------------------------------------------------------

export async function fetchHealth(): Promise<{ status: string; service: string; mock_mode: boolean }> {
  const res = await resilientFetch('/health');
  return handleResponse<{ status: string; service: string; mock_mode: boolean }>(res, 'Health check');
}

export async function fetchPipelineStats(month?: string, year?: number): Promise<DashboardStats> {
  return fetchStats(month, year);
}


export async function fetchPipelineProgress(): Promise<PipelineProgress> {
  let res = await resilientFetch('/api/pipeline/progress', {
    headers: getAuthHeaders(),
  });
  if (res.status === 404) {
    res = await resilientFetch('/api/pipeline/status', {
      headers: getAuthHeaders(),
    });
  }
  return handleResponse<PipelineProgress>(res, 'Fetch pipeline progress');
}


export async function triggerDailyBillingPipeline(dryRun = false): Promise<{ message: string; event_id: string }> {
  const res = await resilientFetch('/api/pipeline/trigger', {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ dry_run: dryRun }),
  });
  return handleResponse<{ message: string; event_id: string }>(res, 'Trigger pipeline');
}

export async function triggerZohoInvoiceBatch(dryRun = false): Promise<{ message: string; event_id: string }> {
  const res = await resilientFetch('/api/pipeline/trigger-invoices', {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ dry_run: dryRun }),
  });
  return handleResponse<{ message: string; event_id: string }>(res, 'Trigger invoice batch');
}

export async function stopPipeline(reason?: string): Promise<{ success: boolean; message: string; state: any }> {
  const res = await resilientFetch('/api/pipeline/stop', {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ reason: reason || 'Stopped by operator' }),
  });
  return handleResponse<{ success: boolean; message: string; state: any }>(res, 'Stop pipeline');
}

export async function resetPipeline(): Promise<{ success: boolean; message: string; state: any }> {
  const res = await resilientFetch('/api/pipeline/reset', {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
  });
  return handleResponse<{ success: boolean; message: string; state: any }>(res, 'Reset pipeline');
}

// -------------------------------------------------------------------------
// Sheets Review Data Endpoints
// -------------------------------------------------------------------------

export async function fetchSheetsReviewData(): Promise<SheetsReviewData> {
  const res = await resilientFetch('/api/sheets/data', {
    headers: getAuthHeaders(),
  });
  return handleResponse<SheetsReviewData>(res, 'Fetch sheets review data');
}

export async function updateTransactionStatus(
  transactionId: string,
  status: 'PENDING' | 'APPROVED' | 'REJECTED' | 'MODIFIED',
  notes?: string
): Promise<{ success: boolean; message: string }> {
  const res = await resilientFetch(`/api/sheets/transactions/${transactionId}/status`, {
    method: 'PATCH',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ status, notes }),
  });
  return handleResponse<{ success: boolean; message: string }>(res, 'Update transaction status');
}

// -------------------------------------------------------------------------
// Multi-Platform Accounting Catalog Endpoints
// -------------------------------------------------------------------------

export async function fetchAccountingCatalog(software = 'zoho_books', orgId?: string, config?: any): Promise<any> {
  const res = await resilientFetch('/api/clients/accounting/fetch-catalog', {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({
      software,
      org_id: orgId || undefined,
      config: config || {},
    }),
  });
  return handleResponse<any>(res, `Fetch catalog for ${software}`);
}

export async function fetchZohoCatalog(organizationId?: string): Promise<any> {
  return fetchAccountingCatalog('zoho_books', organizationId);
}

// -------------------------------------------------------------------------
// Configuration & Diagnostics Endpoints
// -------------------------------------------------------------------------

export async function fetchSystemConfig(): Promise<SystemConfig> {
  const res = await resilientFetch('/api/config', {
    headers: getAuthHeaders(),
  });
  return handleResponse<SystemConfig>(res, 'Fetch system config');
}

export async function runDiagnostics(): Promise<DiagnosticsResult> {
  let res = await resilientFetch('/api/config/test', {
    method: 'POST',
    headers: getAuthHeaders(),
  });
  if (res.status === 404) {
    res = await resilientFetch('/api/config/diagnostics', {
      method: 'POST',
      headers: getAuthHeaders(),
    });
  }
  return handleResponse<DiagnosticsResult>(res, 'Run diagnostics');
}

export async function runSystemAudit(): Promise<any> {
  const res = await resilientFetch('/api/config/audit', {
    headers: getAuthHeaders(),
  });
  return handleResponse<any>(res, 'Run system audit');
}

export async function repairSystemAudit(): Promise<any> {
  const res = await resilientFetch('/api/config/audit/repair', {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
  });
  return handleResponse<any>(res, 'Repair system placeholders');
}

// -------------------------------------------------------------------------
// Multi-Client API Endpoints
// -------------------------------------------------------------------------

export async function fetchClients(organizationId?: string): Promise<any[]> {
  const query = (organizationId && organizationId !== 's4_advisory')
    ? `?organization_id=${encodeURIComponent(organizationId)}`
    : '';
  const res = await resilientFetch(`/api/clients${query}`, {
    headers: getAuthHeaders(),
  });
  let data = await handleResponse<any[]>(res, 'Fetch clients');

  // Fallback: if filtered query returned empty, fetch all clients
  if ((!data || data.length === 0) && query) {
    try {
      const fallbackRes = await resilientFetch('/api/clients', { headers: getAuthHeaders() });
      const fallbackData = await handleResponse<any[]>(fallbackRes, 'Fetch all clients fallback');
      if (Array.isArray(fallbackData) && fallbackData.length > 0) {
        return fallbackData;
      }
    } catch (e) {
      console.warn('Fallback fetching all clients failed:', e);
    }
  }

  return data || [];
}

export async function createClient(payload: any): Promise<any> {
  const res = await resilientFetch('/api/clients', {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse<any>(res, 'Create new client');
}

export async function fetchClientById(clientId: string): Promise<any> {
  const res = await resilientFetch(`/api/clients/${clientId}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse<any>(res, `Fetch client ${clientId}`);
}

export async function runClientStrategy(clientId: string, dryRun = false, payload?: any): Promise<any> {
  const body = typeof payload === 'object' ? { dry_run: dryRun, ...payload } : { dry_run: dryRun };
  const res = await resilientFetch(`/api/clients/${clientId}/run`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(body),
  });
  return handleResponse<any>(res, `Run strategy for ${clientId}`);
}

export async function fetchClientConfig(clientId: string): Promise<any> {
  const res = await resilientFetch(`/api/clients/${clientId}/config`, {
    headers: getAuthHeaders(),
  });
  return handleResponse<any>(res, `Fetch configuration for ${clientId}`);
}

export async function saveClientConfig(clientId: string, payload: any): Promise<any> {
  const res = await resilientFetch(`/api/clients/${clientId}/config`, {
    method: 'PUT',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse<any>(res, `Save configuration for ${clientId}`);
}

export async function updateClientIngestion(clientId: string, payload: { source_type: string; folder_id?: string; source_email?: string; source_config?: any }): Promise<any> {
  const res = await resilientFetch(`/api/clients/${clientId}/ingestion`, {
    method: 'PUT',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse<any>(res, `Update ingestion for ${clientId}`);
}

export async function fetchClientAgents(clientId: string): Promise<any[]> {
  const res = await resilientFetch(`/api/v1/clients/${clientId}/agents`, {
    headers: getAuthHeaders(),
  });
  return handleResponse<any[]>(res, `Fetch agents for ${clientId}`);
}

export async function saveClientAgent(clientId: string, agentData: any): Promise<any[]> {
  const res = await resilientFetch(`/api/v1/clients/${clientId}/agents`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(agentData),
  });
  return handleResponse<any[]>(res, `Save agent for ${clientId}`);
}

export async function deleteClientAgent(clientId: string, agentId: string): Promise<any[]> {
  const res = await resilientFetch(`/api/v1/clients/${clientId}/agents/${agentId}`, {
    method: 'DELETE',
    headers: getAuthHeaders(),
  });
  return handleResponse<any[]>(res, `Delete agent ${agentId} for ${clientId}`);
}

export async function triggerClientAgent(clientId: string, agentId: string, payload?: any): Promise<any> {
  const res = await resilientFetch(`/api/v1/clients/${clientId}/agents/${agentId}/trigger`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload || {}),
  });
  return handleResponse<any>(res, `Trigger agent ${agentId} for ${clientId}`);
}

export async function fetchClientPipelines(clientId: string): Promise<any[]> {
  return fetchClientAgents(clientId);
}

export async function saveClientPipeline(clientId: string, pipelineData: any): Promise<any[]> {
  return saveClientAgent(clientId, pipelineData);
}

export async function deleteClientPipeline(clientId: string, pipelineId: string): Promise<any[]> {
  return deleteClientAgent(clientId, pipelineId);
}

export async function triggerClientPipeline(clientId: string, pipelineId: string, payload?: any): Promise<any> {
  return triggerClientAgent(clientId, pipelineId, payload);
}

export async function testClientIngestion(clientId: string): Promise<any> {
  const res = await resilientFetch(`/api/clients/${clientId}/ingestion/test`, {
    method: 'POST',
    headers: getAuthHeaders(),
  });
  return handleResponse<any>(res, `Test ingestion for ${clientId}`);
}

export async function probeExternalConnection(payload: {
  source_type: string;
  folder_id?: string;
  source_email?: string;
  zoho_org_id?: string;
  zoho_contact_id?: string;
  source_config?: any;
}): Promise<any> {
  const res = await resilientFetch('/api/clients/probe-external', {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse<any>(res, 'Probe external connection');
}

export async function dryRunSampleOcr(payload: {
  engine_type: string;
  sample_preset?: string;
  sample_image_base64?: string;
}): Promise<any> {
  const res = await resilientFetch('/api/clients/dry-run-ocr', {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse<any>(res, 'Execute dry-run OCR extraction');
}

export interface ClientTransactionSummaryRow {
  row_index: number;
  item_name: string;
  total_picked_up: number;
  total_delivered: number;
  linen_discrepancy: number;
  unit_rate: number;
  unit_price?: number;
  total_billed: number;
  slips_count: number;
  reviewed_count: number;
  approved_count: number;
  is_fully_reviewed: boolean;
  is_fully_approved: boolean;
  transaction_ids: number[];
  dates_seen: string[];
}

export interface ClientTransactionSummaryResponse {
  client_id: string;
  month?: string;
  year?: number;
  customer_name?: string;
  pipeline_type: string;
  total_items: number;
  total_picked_up: number;
  total_delivered: number;
  total_discrepancy: number;
  total_billed: number;
  summary: ClientTransactionSummaryRow[];
}

export async function fetchClientTransactions(
  clientId: string,
  status?: string,
  month?: string,
  year?: number,
  pipelineType?: string,
  limit: number = 5000
): Promise<any[]> {
  const params = new URLSearchParams();
  if (status) params.append('status', status);
  if (month) params.append('month', month);
  if (year) params.append('year', year.toString());
  if (pipelineType) params.append('pipeline_type', pipelineType);
  if (limit) params.append('limit', limit.toString());
  const qStr = params.toString() ? `?${params.toString()}` : '';
  const res = await resilientFetch(`/api/clients/${clientId}/transactions${qStr}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse<any[]>(res, `Fetch transactions for ${clientId}`);
}

export async function fetchClientTransactionsSummary(
  clientId: string,
  month?: string,
  year?: number,
  pipelineType: string = 'AR',
  customerName?: string
): Promise<ClientTransactionSummaryResponse> {
  const params = new URLSearchParams();
  if (month) params.append('month', month);
  if (year) params.append('year', year.toString());
  if (pipelineType) params.append('pipeline_type', pipelineType);
  if (customerName && customerName !== 'ALL') params.append('customer_name', customerName);
  const qStr = params.toString() ? `?${params.toString()}` : '';
  const res = await resilientFetch(`/api/clients/${clientId}/transactions/summary${qStr}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse<ClientTransactionSummaryResponse>(res, `Fetch transactions summary for ${clientId}`);
}

export interface SourceMetricsSummary {
  property_name: string;
  source_total_slips: number;
  source_unprocessed_slips: number;
  source_processed_slips: number;
  ledger_slips_count: number;
  ledger_items_count: number;
  ledger_approved_slips: number;
  ledger_pending_slips: number;
  is_fully_processed: boolean;
}

export interface ClientSourceMetricsResponse {
  client_id: string;
  month?: string;
  year?: number;
  selected_property: string;
  metrics: SourceMetricsSummary;
  properties: Record<string, SourceMetricsSummary>;
}

export async function fetchClientSourceMetrics(
  clientId: string,
  month?: string,
  year?: number,
  property?: string,
  pipelineType: string = 'AR'
): Promise<ClientSourceMetricsResponse> {
  const params = new URLSearchParams();
  if (month) params.append('month', month);
  if (year) params.append('year', year.toString());
  if (property && property !== 'ALL') params.append('property', property);
  if (pipelineType) params.append('pipeline_type', pipelineType);
  const qStr = params.toString() ? `?${params.toString()}` : '';
  const res = await resilientFetch(`/api/clients/${clientId}/source-metrics${qStr}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse<ClientSourceMetricsResponse>(res, `Fetch source metrics for ${clientId}`);
}

export async function toggleClientTransaction(
  clientId: string,
  transactionId: number,
  field: 'reviewed' | 'approved',
  value?: boolean
): Promise<{ success: boolean; transaction: any }> {
  const res = await resilientFetch(`/api/clients/${clientId}/transactions/${transactionId}/toggle`, {
    method: 'PATCH',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ field, value }),
  });
  return handleResponse<{ success: boolean; transaction: any }>(res, `Toggle ${field} on transaction ${transactionId}`);
}

export async function batchToggleTransactions(
  clientId: string,
  transactionIds: number[],
  field: 'reviewed' | 'approved',
  value?: boolean
): Promise<{ success: boolean; updated_count: number }> {
  const res = await resilientFetch(`/api/clients/${clientId}/transactions/batch-toggle`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ transaction_ids: transactionIds, field, value }),
  });
  return handleResponse<{ success: boolean; updated_count: number }>(res, `Batch toggle ${field} on transactions`);
}

export async function updateClientTransaction(
  clientId: string,
  transactionId: number,
  payload: {
    item_or_description?: string;
    quantity_or_debit?: number;
    credit_amount?: number;
    rate_or_price?: number;
    total_amount?: number;
    discrepancy_amount?: number;
    discrepancy_reason?: string;
    reviewed?: boolean;
    approved?: boolean;
    status?: string;
    transaction_date?: string;
  }
): Promise<{ success: boolean; transaction: any }> {
  const res = await resilientFetch(`/api/clients/${clientId}/transactions/${transactionId}`, {
    method: 'PATCH',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse<{ success: boolean; transaction: any }>(res, `Update transaction ${transactionId}`);
}

export async function createClientTransaction(
  clientId: string,
  payload: {
    item_or_description: string;
    quantity_or_debit?: number;
    credit_amount?: number;
    rate_or_price?: number;
    total_amount?: number;
    discrepancy_amount?: number;
    transaction_date?: string;
    source_file_name?: string;
    source_identifier?: string;
    pipeline_id?: string;
    pipeline_name?: string;
    pipeline_type?: string;
    entity_type?: string;
    category_or_account?: string;
    accounting_ref_id?: string;
    reviewed?: boolean;
    approved?: boolean;
    status?: string;
    metadata_json?: Record<string, any>;
  }
): Promise<{ success: boolean; transaction: any; message: string }> {
  const res = await resilientFetch(`/api/clients/${clientId}/transactions`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse<{ success: boolean; transaction: any; message: string }>(
    res,
    `Create transaction for ${clientId}`
  );
}


export interface CatalogItem {
  item_id: string;
  name: string;
  rate?: number;
  description?: string;
  status?: string;
  category_or_account?: string;
  accounting_ref_id?: string;
}

export async function fetchItemCatalog(clientId?: string, zohoOrgId?: string): Promise<CatalogItem[]> {
  try {
    const params = new URLSearchParams();
    if (clientId) params.append('client_id', clientId);
    if (zohoOrgId) params.append('zoho_org_id', zohoOrgId);
    const qStr = params.toString() ? `?${params.toString()}` : '';
    const res = await resilientFetch(`/api/v1/catalog${qStr}`, {
      headers: getAuthHeaders(),
    });
    if (res.ok) {
      const data = await res.json();
      if (Array.isArray(data?.items)) {
        return data.items;
      }
    }
  } catch (err) {
    console.warn('Failed to fetch item catalog:', err);
  }
  return [];
}

export async function fetchClientCatalog(
  clientId?: string,
  zohoOrgId?: string,
  forceRefresh: boolean = false
): Promise<{ items: CatalogItem[]; contacts: any[] }> {
  try {
    const params = new URLSearchParams();
    if (clientId) params.append('client_id', clientId);
    if (zohoOrgId) params.append('zoho_org_id', zohoOrgId);
    if (forceRefresh) params.append('force_refresh', 'true');
    const qStr = params.toString() ? `?${params.toString()}` : '';
    const res = await resilientFetch(`/api/v1/catalog${qStr}`, {
      headers: getAuthHeaders(),
    });
    if (res.ok) {
      const data = await res.json();
      return {
        items: Array.isArray(data?.items) ? data.items : [],
        contacts: Array.isArray(data?.contacts) ? data.contacts : [],
      };
    }
  } catch (err) {
    console.warn('Failed to fetch client catalog:', err);
  }
  return { items: [], contacts: [] };
}

export async function batchApproveTransactions(clientId: string, transactionIds: number[], notes?: string): Promise<any> {
  const res = await resilientFetch(`/api/clients/${clientId}/transactions/batch-approve`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ transaction_ids: transactionIds, notes }),
  });
  return handleResponse<any>(res, `Batch approve transactions for ${clientId}`);
}

export async function deleteStagedTransaction(clientId: string, txId: number): Promise<any> {
  const res = await resilientFetch(`/api/clients/${clientId}/transactions/${txId}`, {
    method: 'DELETE',
    headers: getAuthHeaders(),
  });
  return handleResponse<any>(res, `Delete staged transaction ${txId}`);
}

export async function batchDeleteStagedTransactions(
  clientId: string,
  payload: { transaction_ids?: number[]; file_name?: string }
): Promise<any> {
  const res = await resilientFetch(`/api/clients/${clientId}/transactions/batch-delete`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse<any>(res, `Batch delete transactions for ${clientId}`);
}

export async function batchUpdateTransactionDate(
  clientId: string,
  payload: { transaction_ids: number[]; new_date: string }
): Promise<{ success: boolean; updated_count: number; new_date: string }> {
  const res = await resilientFetch(`/api/clients/${clientId}/transactions/batch-update-date`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse<{ success: boolean; updated_count: number; new_date: string }>(
    res,
    `Batch update date for transactions in ${clientId}`
  );
}

export async function fetchAuditLogs(limit = 50, clientId?: string): Promise<any[]> {
  const params = new URLSearchParams({ limit: String(limit) });
  if (clientId) params.append('client_id', clientId);
  const res = await resilientFetch(`/api/audit?${params.toString()}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse<any[]>(res, 'Fetch audit logs');
}

// -------------------------------------------------------------------------
// Component Aliases & Compatibility Exports
// -------------------------------------------------------------------------

export async function fetchStats(month?: string, year?: number): Promise<DashboardStats> {
  const query = month && year ? `?month=${month}&year=${year}` : '';
  let res = await resilientFetch(`/api/pipeline/stats${query}`, {
    headers: getAuthHeaders(),
  });
  if (res.status === 404) {
    res = await resilientFetch(`/api/stats${query}`, {
      headers: getAuthHeaders(),
    });
  }
  return handleResponse<DashboardStats>(res, 'Fetch stats');
}


export async function fetchConfig(): Promise<{ status: string; config: any }> {
  const res = await resilientFetch('/api/config', {
    headers: getAuthHeaders(),
  });
  return handleResponse<{ status: string; config: any }>(res, 'Fetch config');
}

export async function fetchSheetsData(
  month?: string,
  year?: number,
  pipelineType: 'AR' | 'AP' = 'AR',
  clientId?: string
): Promise<SheetsReviewData> {
  const params = new URLSearchParams();
  if (month) params.append('month', month);
  if (year) params.append('year', year.toString());
  if (pipelineType) params.append('pipeline_type', pipelineType);
  if (clientId) params.append('client_id', clientId);
  const qStr = params.toString() ? `?${params.toString()}` : '';
  const res = await resilientFetch(`/api/sheets/data${qStr}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse<SheetsReviewData>(res, 'Fetch sheets data');
}

export const fetchCatalog = fetchZohoCatalog;
export const fetchPipelineStatus = fetchPipelineProgress;
export const testConnections = runDiagnostics;

export async function triggerPipeline(payload?: any): Promise<{ message: string; event_id: string }> {
  const isDryRun = typeof payload === 'boolean' ? payload : Boolean(payload?.dry_run);
  const body = typeof payload === 'object' ? payload : { dry_run: isDryRun };
  const res = await resilientFetch('/api/pipeline/trigger', {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(body),
  });
  return handleResponse<{ message: string; event_id: string }>(res, 'Trigger pipeline');
}

export async function triggerInvoicing(payload?: any): Promise<{ message: string; event_id: string }> {
  const isDryRun = typeof payload === 'boolean' ? payload : Boolean(payload?.dry_run);
  const body = typeof payload === 'object' ? payload : { dry_run: isDryRun };
  const res = await resilientFetch('/api/invoices/generate', {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(body),
  });
  return handleResponse<{ message: string; event_id: string }>(res, 'Trigger invoicing');
}

export interface ExistingDraftInvoice {
  invoice_id: string;
  invoice_number: string;
  customer_name: string;
  total: number;
  status: string;
  [key: string]: any;
}

export interface ExistingInvoicesResponse {
  has_existing: boolean;
  existing_invoices: ExistingDraftInvoice[];
}

export async function fetchExistingInvoices(
  clientId: string,
  month: string,
  year: number,
  customerName?: string
): Promise<ExistingInvoicesResponse> {
  const params = new URLSearchParams();
  if (clientId) params.append('client_id', clientId);
  if (month) params.append('month', month);
  if (year) params.append('year', year.toString());
  if (customerName) params.append('customer_name', customerName);
  const qStr = params.toString() ? `?${params.toString()}` : '';

  try {
    const res = await resilientFetch(`/api/v1/invoices/existing${qStr}`, {
      headers: getAuthHeaders(),
    });
    if (!res.ok) {
      return { has_existing: false, existing_invoices: [] };
    }
    return await handleResponse<ExistingInvoicesResponse>(res, 'Fetch existing invoices', undefined, { silent: true });
  } catch (err) {
    return { has_existing: false, existing_invoices: [] };
  }
}

export async function toggleApproval(payloadOrId: any, approved?: boolean): Promise<{ success: boolean; message: string }> {
  if (typeof payloadOrId === 'string') {
    return updateTransactionStatus(payloadOrId, approved ? 'APPROVED' : 'PENDING');
  }
  const res = await resilientFetch('/api/sheets/toggle-approval', {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payloadOrId),
  });
  return handleResponse<{ success: boolean; message: string }>(res, 'Toggle approval');
}

export async function updateDailyDetailCell(payload: {
  spreadsheet_id: string;
  row_index: number;
  field: string;
  value: any;
  is_ap?: boolean;
}): Promise<{ success: boolean; message?: string }> {
  const res = await resilientFetch('/api/sheets/daily-detail', {
    method: 'PATCH',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse<{ success: boolean; message?: string }>(res, 'Update daily detail cell');
}

export async function updateConfig(newConfig: Record<string, any>): Promise<{ success: boolean; message: string; config: any }> {
  const res = await resilientFetch('/api/config', {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(newConfig),
  });
  return handleResponse<{ success: boolean; message: string; config: any }>(res, 'Update config');
}

// -------------------------------------------------------------------------
// Accounts Payable (AP) & Bank Statement Upload
// -------------------------------------------------------------------------

export async function mapBankTransaction(txId: number, mappedAccountId: string): Promise<any> {
  const res = await resilientFetch(`/api/v1/bank/transactions/${txId}/categorize`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({
      mapped_account_id: mappedAccountId,
      mapped_account_name: mappedAccountId,
      post_to_accounting: false,
    }),
  });
  return handleResponse<any>(res, 'Map bank transaction');
}

export async function uploadBankStatement(clientId: string, file: File, month?: string, year?: number): Promise<any> {
  const formData = new FormData();
  formData.append('client_id', clientId);
  if (month) formData.append('month', month);
  if (year) formData.append('year', year.toString());
  formData.append('file', file);

  const res = await resilientFetch('/api/v1/bank/upload', {
    method: 'POST',
    headers: getAuthHeaders(),
    body: formData,
  });
  return handleResponse<any>(res, 'Upload bank statement');
}

export async function triggerApPipeline(payload: { month: string; year: number; client_id: string; auto_post_draft?: boolean }): Promise<any> {
  const res = await resilientFetch('/api/pipeline/trigger', {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({
      ...payload,
      event_name: 'app/ap.pipeline.trigger',
    }),
  });
  return handleResponse<any>(res, 'Trigger AP pipeline');
}

export async function simulatePipelineExtraction(formData: FormData): Promise<PipelineSimulationResult> {
  const res = await resilientFetch('/api/v1/pipeline/simulate', {
    method: 'POST',
    headers: getAuthHeaders(),
    body: formData,
  });
  return handleResponse<PipelineSimulationResult>(res, 'Simulate pipeline extraction');
}

export async function deleteClient(clientId: string): Promise<{ success: boolean; message: string }> {
  const res = await resilientFetch(`/api/v1/clients/${clientId}`, {
    method: 'DELETE',
    headers: getAuthHeaders(),
  });
  return handleResponse<{ success: boolean; message: string }>(res, 'Delete organisation');
}

export async function deletePipeline(clientId: string, pipelineId: string): Promise<{ success: boolean; message: string; remaining_pipelines_count: number }> {
  const res = await resilientFetch(`/api/v1/clients/${clientId}/pipelines/${pipelineId}`, {
    method: 'DELETE',
    headers: getAuthHeaders(),
  });
  return handleResponse<{ success: boolean; message: string; remaining_pipelines_count: number }>(res, 'Delete pipeline stream');
}

// ---------------------------------------------------------------------------
// Bank Transactions & Information Requests API
// ---------------------------------------------------------------------------

export async function fetchBankTransactions(
  clientId: string,
  status: string = 'ALL',
  search?: string,
  month?: string,
  year?: number | string,
  bankAccount?: string
): Promise<{
  client_id: string;
  month?: string;
  year?: number | string;
  bank_account?: string;
  available_months?: string[];
  period_counts?: Record<string, number>;
  available_bank_accounts?: string[];
  bank_account_counts?: Record<string, number>;
  metrics: {
    total_count: number;
    filtered_count?: number;
    total_uncategorized: number;
    total_pending_client: number;
    total_client_answered: number;
    total_mapped: number;
  };
  transactions: any[];
}> {
  const params = new URLSearchParams();
  if (status) params.append('status', status);
  if (search) params.append('search', search);
  if (month && month !== 'ALL') params.append('month', month);
  if (year && year !== 'ALL') params.append('year', year.toString());
  if (bankAccount && bankAccount !== 'ALL') params.append('bank_account', bankAccount);

  const res = await resilientFetch(`/api/v1/bank/clients/${clientId}/transactions?${params.toString()}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch bank transactions');
}

export async function fetchClientBankAccounts(clientId: string): Promise<{
  client_id: string;
  accounting_software: string;
  oauth_pending?: boolean;
  watched_bank_accounts: string[];
  bank_accounts: any[];
  bank_accounts_count: number;
}> {
  const res = await resilientFetch(`/api/v1/bank/clients/${clientId}/bank-accounts`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch Client Banking Accounts');
}

export async function fetchChartOfAccounts(clientId: string): Promise<{
  client_id: string;
  accounting_software: string;
  oauth_pending?: boolean;
  message?: string;
  watched_accounts: string[];
  accounts: any[];
  accounts_count: number;
}> {
  const res = await resilientFetch(`/api/v1/bank/clients/${clientId}/accounts`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch Chart of Accounts');
}

export async function updateWatchedAccounts(clientId: string, watchedAccounts: string[]): Promise<{ success: boolean; watched_accounts: string[]; message: string }> {
  const res = await resilientFetch(`/api/v1/bank/clients/${clientId}/watched-accounts`, {
    method: 'PUT',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ watched_accounts: watchedAccounts }),
  });
  return handleResponse(res, 'Update watched accounts');
}

export async function categorizeBankTransaction(
  txId: number,
  payload: {
    mapped_account_id: string;
    mapped_account_name?: string;
    payee_name?: string;
    tax_rate?: string;
    post_to_accounting?: boolean;
  }
): Promise<{ success: boolean; transaction: any; message: string }> {
  const res = await resilientFetch(`/api/v1/bank/transactions/${txId}/categorize`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Categorize bank transaction');
}

export async function queryBankTransaction(
  txId: number,
  payload: {
    query_text: string;
    recipient_email?: string;
    send_immediately?: boolean;
  }
): Promise<{ success: boolean; transaction: any; magic_url: string; recipient_email?: string; message: string }> {
  const res = await resilientFetch(`/api/v1/bank/transactions/${txId}/query`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Query bank transaction');
}

export async function toggleBankTransactionDirection(
  txId: number
): Promise<{ success: boolean; transaction_id: number; transaction_type: string; message: string }> {
  const res = await resilientFetch(`/api/v1/bank/transactions/${txId}/toggle-direction`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
  });
  return handleResponse(res, 'Toggle transaction direction');
}

export async function bulkCategorizeBankTransactions(payload: {
  transaction_ids: number[];
  mapped_account_id: string;
  mapped_account_name?: string;
  payee_name?: string;
  tax_rate?: string;
}): Promise<{ success: boolean; categorized_count: number; message: string }> {
  const res = await resilientFetch('/api/v1/bank/transactions/bulk-categorize', {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Bulk categorize transactions');
}

export async function bulkQueryBankTransactions(payload: {
  transaction_ids: number[];
  query_text: string;
  recipient_email?: string;
}): Promise<{ success: boolean; queried_count: number; magic_url: string; message: string }> {
  const res = await resilientFetch('/api/v1/bank/transactions/bulk-query', {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Bulk query transactions');
}

export async function syncBankFeedsFromAccounting(
  clientId: string,
  month?: string,
  year?: number | string
): Promise<{ success: boolean; synced_new_count: number; message: string }> {
  const params = new URLSearchParams();
  if (month && month !== 'ALL') params.append('month', month);
  if (year && year !== 'ALL') params.append('year', year.toString());
  const queryStr = params.toString() ? `?${params.toString()}` : '';

  const res = await resilientFetch(`/api/v1/bank/clients/${clientId}/sync-accounting${queryStr}`, {
    method: 'POST',
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Sync transactions in watched accounts');
}

export async function fetchBankTransactionMatches(txId: number): Promise<{
  success: boolean;
  transaction_id: number;
  external_transaction_id?: string;
  matches: any[];
}> {
  const res = await resilientFetch(`/api/v1/bank/transactions/${txId}/matches`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch transaction matches');
}

// Aliases explicitly denoting Watched Accounts
export const syncWatchedAccountsFromAccounting = syncBankFeedsFromAccounting;
export const fetchWatchedAccountTransactions = fetchBankTransactions;
export const categorizeWatchedTransaction = categorizeBankTransaction;
export const queryWatchedTransaction = queryBankTransaction;
export const bulkCategorizeWatchedTransactions = bulkCategorizeBankTransactions;
export const bulkQueryWatchedTransactions = bulkQueryBankTransactions;
export type WatchedAccountTransactionRecord = BankTransactionRecord;

export async function verifyPortalMagicToken(token: string): Promise<{
  success: boolean;
  token: string;
  client: { id: string; name: string };
  target_tx_id?: number;
}> {
  const res = await resilientFetch(`/api/v1/portal/magic-access?token=${encodeURIComponent(token)}`);
  return handleResponse(res, 'Verify portal magic token');
}

export async function submitPortalExplanation(
  txId: number | string,
  sessionToken: string,
  payload: {
    client_explanation: string;
    client_attachments?: any[];
  }
): Promise<{ success: boolean; item_key?: string; updated_count?: number; transaction?: any }> {
  const isItemKey = typeof txId === 'string' && (txId.startsWith('BANK:') || txId.startsWith('STAGED:'));
  const endpoint = isItemKey
    ? `/api/v1/portal/items/${encodeURIComponent(txId)}/explain`
    : `/api/v1/portal/transactions/${txId}/explain`;
  const res = await resilientFetch(endpoint, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${sessionToken}`,
    },
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Submit portal explanation');
}

export async function fetchInformationRequests(params?: {
  client_id?: string;
  pipeline_type?: string;
  status?: string;
  search?: string;
}): Promise<any> {
  const q = new URLSearchParams();
  if (params?.client_id && params.client_id !== 'ALL') q.append('client_id', params.client_id);
  if (params?.pipeline_type && params.pipeline_type !== 'ALL') q.append('pipeline_type', params.pipeline_type);
  if (params?.status && params.status !== 'ALL') q.append('status', params.status);
  if (params?.search) q.append('search', params.search);
  const queryStr = q.toString() ? `?${q.toString()}` : '';
  const res = await resilientFetch(`/api/v1/bank/requests${queryStr}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch information requests');
}

export async function createInformationRequest(payload: {
  client_id: string;
  pipeline_type: 'BANK' | 'AR' | 'AP' | 'GENERAL';
  query_text: string;
  recipient_email?: string;
  send_immediately?: boolean;
  bank_transaction_ids?: number[];
  staged_transaction_ids?: number[];
  general_title?: string;
  general_amount?: number;
  general_date?: string;
  party_name?: string;
}): Promise<{
  success: boolean;
  client_id: string;
  pipeline_type: string;
  updated_count: number;
  magic_url: string;
  recipient_email?: string;
  email_sent?: boolean;
  message: string;
}> {
  const res = await resilientFetch('/api/v1/bank/requests/create', {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Create information request');
}

export async function remindInformationRequests(payload: {
  item_keys: string[];
  recipient_email?: string;
  custom_note?: string;
}): Promise<{
  success: boolean;
  reminded_count: number;
  emails_sent: number;
  magic_urls: Record<string, string>;
  message: string;
}> {
  const res = await resilientFetch('/api/v1/bank/requests/remind', {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Send information request reminder');
}

export async function resolveInformationRequests(payload: {
  item_keys: string[];
  approve_in_ledger?: boolean;
  resolution_note?: string;
}): Promise<{
  success: boolean;
  resolved_count: number;
  message: string;
}> {
  const res = await resilientFetch('/api/v1/bank/requests/resolve', {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Resolve information requests');
}

export async function followupInformationRequest(payload: {
  item_key: string;
  query_text: string;
  recipient_email?: string;
  send_immediately?: boolean;
}): Promise<{
  success: boolean;
  item_key: string;
  magic_url: string;
  email_sent?: boolean;
  message: string;
}> {
  const res = await resilientFetch('/api/v1/bank/requests/followup', {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Send follow-up question');
}


// ---------------------------------------------------------------------------
// 1-Click Multi-Tenant OAuth2 Connection Engine (Zoho, QuickBooks, Xero)
// ---------------------------------------------------------------------------

export type SupportedAccountingPlatform =
  | 'zoho_books'
  | 'quickbooks_online'
  | 'xero'
  | 'wave'
  | 'sage_business_cloud';

export interface AccountingOAuthAuthorizeUrlResponse {
  platform: string;
  authorize_url: string;
  client_id: string;
  redirect_uri: string;
  app_client_id?: string;
  accounts_url?: string;
  recommended_redirect_uris?: string[];
  supports_direct_token?: boolean;
}

export interface ZohoOrganizationOption {
  org_id: string;
  name: string;
  currency?: string;
  is_default?: boolean;
}

export interface AccountingOAuthStatusResponse {
  platform: string;
  is_connected: boolean;
  org_id?: string;
  org_name?: string;
  connected_at?: string;
  auth_type?: string;
  available_orgs?: ZohoOrganizationOption[];
  details?: Record<string, any>;
}

export type ZohoOAuthAuthorizeUrlResponse = AccountingOAuthAuthorizeUrlResponse;
export type ZohoOAuthStatusResponse = AccountingOAuthStatusResponse;

function normalizePlatformPrefix(platform: string): string {
  if (platform.includes('quickbooks')) return 'quickbooks';
  if (platform.includes('xero')) return 'xero';
  if (platform.includes('wave')) return 'wave';
  if (platform.includes('sage')) return 'sage';
  return 'zoho';
}

export async function fetchOrganizationAccountingConnections(
  orgId: string
): Promise<import('../types/client').OrganizationAccountingConnectionsResponse> {
  const res = await resilientFetch(`/api/v1/oauth/organization/${encodeURIComponent(orgId)}/connections`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, `Fetch accounting connections for ${orgId}`);
}

export async function connectOrganizationAccountingPlatform(
  orgId: string,
  platform: string,
  payload: {
    business_id?: string;
    business_name?: string;
    access_token?: string;
    refresh_token?: string;
    api_region?: string;
    client_id?: string;
  }
): Promise<{ success: boolean; message: string; connection: import('../types/client').AccountingConnectionEntry }> {
  const res = await resilientFetch(
    `/api/v1/oauth/organization/${encodeURIComponent(orgId)}/connections/${encodeURIComponent(platform)}`,
    {
      method: 'POST',
      headers: {
        ...getAuthHeaders(),
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(payload),
    }
  );
  return handleResponse(res, `Connect ${platform} for ${orgId}`);
}

export async function disconnectOrganizationAccountingPlatform(
  orgId: string,
  platform: string
): Promise<{ success: boolean; message: string }> {
  const res = await resilientFetch(
    `/api/v1/oauth/organization/${encodeURIComponent(orgId)}/connections/${encodeURIComponent(platform)}`,
    {
      method: 'DELETE',
      headers: getAuthHeaders(),
    }
  );
  return handleResponse(res, `Disconnect ${platform} from ${orgId}`);
}

export async function getAccountingOAuthAuthorizeUrl(
  platform: string,
  clientId: string,
  redirectUri?: string
): Promise<AccountingOAuthAuthorizeUrlResponse> {
  const prefix = normalizePlatformPrefix(platform);
  const query = new URLSearchParams({ client_id: clientId });
  if (redirectUri && redirectUri.trim()) {
    query.append('redirect_uri', redirectUri.trim());
  }
  const res = await resilientFetch(`/api/v1/oauth/${prefix}/authorize-url?${query.toString()}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse<AccountingOAuthAuthorizeUrlResponse>(res, `Get ${platform} OAuth Authorize URL`);
}

export async function getAccountingOAuthStatus(
  platform: string,
  clientId: string
): Promise<AccountingOAuthStatusResponse> {
  const prefix = normalizePlatformPrefix(platform);
  const res = await resilientFetch(`/api/v1/oauth/${prefix}/status?client_id=${encodeURIComponent(clientId)}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse<AccountingOAuthStatusResponse>(res, `Get ${platform} OAuth Status`);
}

export async function disconnectAccountingOAuth(
  platform: string,
  clientId: string
): Promise<{ success: boolean; message: string }> {
  const prefix = normalizePlatformPrefix(platform);
  const res = await resilientFetch(`/api/v1/oauth/${prefix}/disconnect?client_id=${encodeURIComponent(clientId)}`, {
    method: 'POST',
    headers: getAuthHeaders(),
  });
  return handleResponse<{ success: boolean; message: string }>(res, `Disconnect ${platform} OAuth`);
}

export async function confirmZohoOrganization(payload: {
  client_id: string;
  org_id: string;
  org_name?: string;
  refresh_token?: string;
  available_orgs?: ZohoOrganizationOption[];
}): Promise<{ success: boolean; client_id: string; org_id: string; org_name?: string; available_orgs: ZohoOrganizationOption[] }> {
  const res = await resilientFetch('/api/v1/oauth/zoho/confirm-org', {
    method: 'POST',
    headers: {
      ...getAuthHeaders(),
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Confirm Zoho Organization');
}

export async function fetchZohoOrganizations(
  clientId: string
): Promise<{ client_id: string; active_org_id?: string; organizations: ZohoOrganizationOption[] }> {
  const res = await resilientFetch(`/api/v1/oauth/zoho/organizations?client_id=${encodeURIComponent(clientId)}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch Zoho Organizations');
}

export async function confirmXeroTenant(payload: {
  client_id: string;
  tenant_id: string;
  tenant_name?: string;
  refresh_token?: string;
  available_tenants?: any[];
}): Promise<{ success: boolean; client_id: string; tenant_id: string; tenant_name?: string }> {
  const res = await resilientFetch('/api/v1/oauth/xero/confirm-tenant', {
    method: 'POST',
    headers: {
      ...getAuthHeaders(),
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Confirm Xero Organisation');
}

export async function fetchXeroTenants(
  clientId: string
): Promise<{ client_id: string; active_org_id?: string; organizations: ZohoOrganizationOption[] }> {
  const res = await resilientFetch(`/api/v1/oauth/xero/tenants?client_id=${encodeURIComponent(clientId)}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch Xero Organisations');
}

// Backwards-compatible aliases
export const getZohoAuthorizeUrl = (clientId: string) => getAccountingOAuthAuthorizeUrl('zoho_books', clientId);
export const getZohoOAuthStatus = (clientId: string) => getAccountingOAuthStatus('zoho_books', clientId);
export const disconnectZohoOAuth = (clientId: string) => disconnectAccountingOAuth('zoho_books', clientId);

// -------------------------------------------------------------------------
// System Diagnostics & Server Log Streaming API
// -------------------------------------------------------------------------

export async function fetchServerLogsApi(
  level?: string,
  limit = 100,
  search?: string
): Promise<{ status: string; total_returned: number; capacity: number; logs: any[] }> {
  const params = new URLSearchParams();
  if (level && level !== 'ALL') params.append('level', level);
  if (limit) params.append('limit', String(limit));
  if (search) params.append('search', search);

  const queryStr = params.toString() ? `?${params.toString()}` : '';
  const res = await resilientFetch(`/api/v1/system/logs${queryStr}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch Server Logs');
}

export async function fetchServerErrorsApi(
  limit = 50,
  sinceSeq = 0,
  includeWarnings = true
): Promise<{ status: string; total_returned: number; errors: any[]; latest_seq?: number }> {
  const params = new URLSearchParams({
    limit: String(limit),
    since_seq: String(sinceSeq),
    include_warnings: String(includeWarnings),
  });
  const res = await resilientFetch(`/api/v1/system/errors?${params.toString()}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch Server Errors', undefined, { silent: true });
}

export async function clearServerLogsApi(): Promise<{ status: string; message: string }> {
  const res = await resilientFetch('/api/v1/system/logs', {
    method: 'DELETE',
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Clear Server Logs');
}

export async function fetchSystemDebugDumpApi(): Promise<any> {
  const res = await resilientFetch('/api/v1/system/debug-dump', {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch System Debug Dump');
}

// -------------------------------------------------------------------------
// Multi-Channel Social & Release Broadcaster API
// -------------------------------------------------------------------------

export interface GitCommitItem {
  hash: string;
  full_hash: string;
  author: string;
  date: string;
  message: string;
}

export interface GeneratedReleaseContent {
  linkedin: {
    hooks: string[];
    body: string;
    hashtags: string[];
  };
  twitter: {
    tweet: string;
    thread: string[];
  };
  client_email: {
    subject: string;
    preheader: string;
    html: string;
  };
  changelog: {
    version: string;
    category: string;
    markdown: string;
  };
}

export interface BroadcastReleasePayload {
  version: string;
  title: string;
  category: string;
  summary: string;
  commit_hash?: string;
  linkedin_post?: string;
  twitter_post?: string;
  client_email_subject?: string;
  client_email_html?: string;
  changelog_entry?: string;
  channels: ('linkedin' | 'twitter' | 'email' | 'changelog')[];
  email_recipients?: string[];
}

export interface ReleaseHistoryItem {
  id: number;
  version: string;
  title: string;
  category: string;
  summary: string;
  commit_hash?: string;
  channels_broadcasted: string[];
  broadcast_status: Record<string, any>;
  created_at?: string;
  published_at?: string;
}

export interface ChangelogEntryItem {
  id: number;
  version: string;
  title: string;
  category: string;
  summary: string;
  changelog_entry: string;
  published_at?: string;
}

export async function fetchRecentGitCommits(limit = 100): Promise<GitCommitItem[]> {
  const res = await resilientFetch(`/api/v1/social/commits?limit=${limit}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse<GitCommitItem[]>(res, 'Fetch Recent Git Commits');
}

export async function generateReleaseContent(payload: {
  title: string;
  summary: string;
  category?: string;
  target_audience?: string;
  commit_hash?: string;
}): Promise<GeneratedReleaseContent> {
  const res = await resilientFetch('/api/v1/social/generate', {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse<GeneratedReleaseContent>(res, 'Generate Multi-Channel Release Content');
}

export async function broadcastRelease(payload: BroadcastReleasePayload): Promise<{
  success: boolean;
  release_id?: number;
  version: string;
  title: string;
  channels: string[];
  delivery_status: Record<string, any>;
}> {
  const res = await resilientFetch('/api/v1/social/broadcast', {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Broadcast Release to Channels');
}

export async function fetchReleaseHistory(limit = 20): Promise<ReleaseHistoryItem[]> {
  const res = await resilientFetch(`/api/v1/social/history?limit=${limit}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse<ReleaseHistoryItem[]>(res, 'Fetch Release History');
}

export async function fetchPublicChangelog(limit = 30): Promise<ChangelogEntryItem[]> {
  const res = await resilientFetch(`/api/v1/social/changelog?limit=${limit}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse<ChangelogEntryItem[]>(res, 'Fetch Public Changelog');
}

export interface LinkedInConfig {
  status: string;
  posting_mode: 'organization' | 'person';
  organization_id: string;
  organization_name: string;
  author_urn: string;
  company_admin_url?: string;
  has_access_token: boolean;
  masked_token: string;
  client_id: string;
  has_client_secret: boolean;
  is_connected: boolean;
}

export async function fetchLinkedInConfig(): Promise<LinkedInConfig> {
  const res = await resilientFetch('/api/v1/social/linkedin/config', {
    headers: getAuthHeaders(),
  });
  return handleResponse<LinkedInConfig>(res, 'Fetch LinkedIn Configuration');
}

export async function updateLinkedInConfig(payload: {
  posting_mode?: 'organization' | 'person';
  organization_id?: string;
  organization_name?: string;
  author_urn?: string;
  access_token?: string;
  client_id?: string;
  client_secret?: string;
  redirect_uri?: string;
}): Promise<LinkedInConfig> {
  const res = await resilientFetch('/api/v1/social/linkedin/config', {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse<LinkedInConfig>(res, 'Update LinkedIn Configuration');
}

export interface LinkedInTestResult {
  success: boolean;
  mode?: string;
  message: string;
  organization_name?: string;
  authenticated_user?: string;
  company_admin_url?: string;
}

export async function testLinkedInConnection(payload?: {
  access_token?: string;
  author_urn?: string;
  organization_id?: string;
}): Promise<LinkedInTestResult> {
  const res = await resilientFetch('/api/v1/social/linkedin/test', {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload || {}),
  });
  return handleResponse<LinkedInTestResult>(res, 'Test LinkedIn Connection');
}

// -------------------------------------------------------------------------
// Marketing & Audience CRM (Email Subscriber List CRUD & Leads)
// -------------------------------------------------------------------------

export interface EmailSubscriber {
  id: number;
  email: string;
  name?: string;
  company?: string;
  role_or_title?: string;
  tier: 'lead' | 'client' | 'firm_partner' | 'subscriber' | string;
  tags: string[];
  is_active: boolean;
  source: string;
  notes?: string;
  last_emailed_at?: string;
  created_at: string;
  updated_at: string;
}

export interface AudienceResponse {
  subscribers: EmailSubscriber[];
  total_count: number;
  active_count: number;
  tier_counts: Record<string, number>;
  available_tags: string[];
}

export interface MarketingLead {
  id: number;
  full_name: string;
  email: string;
  phone_or_whatsapp?: string;
  company_name: string;
  accounting_firm: boolean;
  client_count_estimate?: string;
  primary_accounting_software?: string;
  biggest_headache?: string;
  status: string;
  source: string;
  created_at: string;
}

export async function fetchAudienceSubscribers(params?: {
  search?: string;
  tag?: string;
  tier?: string;
  active_only?: boolean;
  limit?: number;
  offset?: number;
}): Promise<AudienceResponse> {
  const query = new URLSearchParams();
  if (params?.search) query.append('search', params.search);
  if (params?.tag) query.append('tag', params.tag);
  if (params?.tier) query.append('tier', params.tier);
  if (params?.active_only) query.append('active_only', 'true');
  if (params?.limit) query.append('limit', params.limit.toString());
  if (params?.offset) query.append('offset', params.offset.toString());

  const res = await resilientFetch(`/api/v1/marketing/audience?${query.toString()}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse<AudienceResponse>(res, 'Fetch Audience Subscribers');
}

export async function createOrBulkImportSubscribers(payload: {
  email?: string;
  name?: string;
  company?: string;
  role_or_title?: string;
  tier?: string;
  tags?: string[];
  notes?: string;
  bulk_emails?: string;
}): Promise<{ success: boolean; created_count: number; skipped_count: number; message: string }> {
  const res = await resilientFetch('/api/v1/marketing/audience', {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Add or Bulk Import Subscribers');
}

export async function updateAudienceSubscriber(
  id: number,
  payload: Partial<EmailSubscriber>
): Promise<{ success: boolean; subscriber: EmailSubscriber }> {
  const res = await resilientFetch(`/api/v1/marketing/audience/${id}`, {
    method: 'PUT',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Update Subscriber');
}

export async function deleteAudienceSubscriber(id: number): Promise<{ success: boolean; message: string }> {
  const res = await resilientFetch(`/api/v1/marketing/audience/${id}`, {
    method: 'DELETE',
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Delete Subscriber');
}

export async function syncClientContactsToAudience(): Promise<{
  success: boolean;
  synced_count: number;
  new_count: number;
  total_processed: number;
  message: string;
}> {
  const res = await resilientFetch('/api/v1/marketing/audience/sync-clients', {
    method: 'POST',
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Sync Client Contacts');
}

export async function capturePublicLead(payload: {
  full_name: string;
  email: string;
  phone_or_whatsapp?: string;
  interested_agent?: string;
  company_name?: string;
  accounting_firm?: boolean;
  client_count_estimate?: string;
  primary_accounting_software?: string;
  biggest_headache?: string;
}): Promise<{ success: boolean; lead_id: number; message: string }> {
  const res = await resilientFetch('/api/v1/marketing/lead-capture', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Capture Lead Inquiry');
}

export async function fetchMarketingLeads(statusFilter?: string): Promise<{
  leads: MarketingLead[];
  total_count: number;
}> {
  const query = statusFilter ? `?status_filter=${encodeURIComponent(statusFilter)}` : '';
  const res = await resilientFetch(`/api/v1/marketing/leads${query}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch Marketing Leads');
}

export interface SandboxOcrResult {
  success: boolean;
  vendor_name: string;
  vendor_tin: string;
  bill_number: string;
  bill_date: string;
  currency: string;
  subtotal_ghs: number;
  tax_breakdown: Record<string, number>;
  total_tax_ghs: number;
  total_amount_ghs: number;
  wht_applicable: boolean;
  wht_amount_ghs: number;
  net_payable_ghs: number;
  line_items: Array<{
    item_description: string;
    quantity: number;
    unit_rate: number;
    line_total: number;
    tax_rate?: number;
    audit_status: string;
  }>;
  confidence_score: number;
  processing_seconds: number;
  audit_notes: string[];
  conversion_callout: string;
}

export async function runPublicSandboxOcrApi(
  fileOrSample: File | string,
  sampleType?: string
): Promise<SandboxOcrResult> {
  if (typeof fileOrSample === 'string') {
    const res = await resilientFetch('/api/marketing/sandbox-ocr', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ sample_type: fileOrSample }),
    });
    return handleResponse<SandboxOcrResult>(res, 'Sandbox OCR');
  }

  const formData = new FormData();
  formData.append('file', fileOrSample);
  if (sampleType) {
    formData.append('sample_type', sampleType);
  }

  const res = await resilientFetch('/api/marketing/sandbox-ocr', {
    method: 'POST',
    body: formData,
  });
  return handleResponse<SandboxOcrResult>(res, 'Sandbox OCR (Upload)');
}

export interface InstantPilotPayload {
  full_name: string;
  email: string;
  company_name?: string;
  phone_or_whatsapp?: string;
  accounting_firm?: boolean;
  primary_accounting_software?: string;
  industry?: string;
  client_count_estimate?: string;
  interested_agent?: string;
}

export interface InstantPilotResponse {
  success: boolean;
  access_token: string;
  token_type: string;
  user: AuthUser;
  organization: {
    id: string;
    name: string;
    plan_tier: string;
    subscription_status: string;
    inbound_email: string;
    trial_days_remaining: number;
    free_slips_remaining: number;
  };
  inbound_email: string;
  message: string;
}

export async function instantPilotSignupApi(payload: InstantPilotPayload): Promise<InstantPilotResponse> {
  const res = await resilientFetch('/api/marketing/instant-pilot-signup', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return handleResponse<InstantPilotResponse>(res, 'Instant Pilot Provisioning');
}


// ---------------------------------------------------------------------------
// Comprehensive Contact & Team Management
// ---------------------------------------------------------------------------

export async function fetchContactStats(organizationId: string = 's4_advisory'): Promise<ContactStats> {
  const res = await resilientFetch(`/api/v1/contacts/stats?organization_id=${encodeURIComponent(organizationId)}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch Contact Stats');
}

export async function fetchClientContacts(
  clientId?: string,
  status?: string,
  search?: string,
  organizationId: string = 's4_advisory'
): Promise<{ success: boolean; count: number; contacts: ClientContact[] }> {
  const params = new URLSearchParams({ organization_id: organizationId });
  if (clientId && clientId !== 'ALL') params.append('client_id', clientId);
  if (status && status !== 'ALL') params.append('status', status);
  if (search) params.append('search', search);

  const res = await resilientFetch(`/api/v1/contacts/client-contacts?${params.toString()}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch Client Contacts');
}

export async function inviteClientContact(
  payload: InviteClientContactPayload,
  organizationId: string = 's4_advisory'
): Promise<{ success: boolean; contact: ClientContact; client_name: string; magic_url: string; email_sent: boolean; message: string }> {
  const res = await resilientFetch(`/api/v1/contacts/client-contacts?organization_id=${encodeURIComponent(organizationId)}`, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Invite Client Contact');
}

export async function resendClientContactInvite(
  contactId: number
): Promise<{ success: boolean; contact: ClientContact; magic_url: string; email_sent: boolean; message: string }> {
  const res = await resilientFetch(`/api/v1/contacts/client-contacts/${contactId}/resend-invite`, {
    method: 'POST',
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Resend Client Contact Invite');
}

export async function updateClientContact(
  contactId: number,
  payload: Partial<InviteClientContactPayload> & { portal_status?: string }
): Promise<{ success: boolean; contact: ClientContact; message: string }> {
  const res = await resilientFetch(`/api/v1/contacts/client-contacts/${contactId}`, {
    method: 'PUT',
    headers: getAuthHeaders(),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Update Client Contact');
}

export async function deleteClientContact(
  contactId: number
): Promise<{ success: boolean; message: string }> {
  const res = await resilientFetch(`/api/v1/contacts/client-contacts/${contactId}`, {
    method: 'DELETE',
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Delete Client Contact');
}

export async function fetchFirmTeamMembers(
  search?: string,
  organizationId: string = 's4_advisory'
): Promise<{ success: boolean; count: number; team_members: FirmTeamMember[] }> {
  const params = new URLSearchParams({ organization_id: organizationId });
  if (search) params.append('search', search);

  const res = await resilientFetch(`/api/v1/contacts/team-members?${params.toString()}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch Firm Team Members');
}

export async function inviteFirmTeamMember(
  payload: InviteTeamMemberPayload,
  organizationId: string = 's4_advisory'
): Promise<{ success: boolean; team_member: FirmTeamMember; email_sent: boolean; message: string }> {
  const res = await resilientFetch(`/api/v1/contacts/team-members?organization_id=${encodeURIComponent(organizationId)}`, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Invite Firm Team Member');
}

export async function resendFirmTeamMemberInvite(
  memberId: number
): Promise<{ success: boolean; team_member: FirmTeamMember; email_sent: boolean; message: string }> {
  const res = await resilientFetch(`/api/v1/contacts/team-members/${memberId}/resend-invite`, {
    method: 'POST',
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Resend Firm Team Member Invite');
}

export async function updateFirmTeamMember(
  memberId: number,
  payload: Partial<InviteTeamMemberPayload> & { status?: string }
): Promise<{ success: boolean; team_member: FirmTeamMember; message: string }> {
  const res = await resilientFetch(`/api/v1/contacts/team-members/${memberId}`, {
    method: 'PUT',
    headers: getAuthHeaders(),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Update Firm Team Member');
}

export async function deleteFirmTeamMember(
  memberId: number
): Promise<{ success: boolean; message: string }> {
  const res = await resilientFetch(`/api/v1/contacts/team-members/${memberId}`, {
    method: 'DELETE',
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Delete Firm Team Member');
}

// -------------------------------------------------------------------------
// Landing Page & Visitor Visibility Management Types & API Client
// -------------------------------------------------------------------------

export type LandingPageMode = 'public' | 'login_only' | 'maintenance';

export interface PricingTier {
  id: string;
  title: string;
  subtitle: string;
  price_display: string;
  period: string;
  badge?: string;
  is_popular?: boolean;
  features: string[];
  cta_text: string;
  cta_action: 'lead_modal' | 'whatsapp' | 'url';
}

export interface FaqItem {
  question: string;
  answer: string;
  category?: string;
}

export interface LandingPageConfig {
  id: number;
  mode: LandingPageMode;
  is_published: boolean;

  // Announcement
  announcement_enabled: boolean;
  announcement_badge: string;
  announcement_text: string;
  announcement_link?: string;

  // Hero Section
  hero_badge: string;
  hero_headline: string;
  hero_subheadline: string;
  hero_primary_cta_text: string;
  hero_primary_cta_action: string;
  hero_secondary_cta_text: string;
  hero_secondary_cta_action: string;
  hero_highlights: string[];

  // Section Visibility Toggles (Visitor Controls)
  show_announcement: boolean;
  show_hero: boolean;
  show_how_it_works: boolean;
  show_ocr_sandbox: boolean;
  show_roi_calculator: boolean;
  show_integrations: boolean;
  show_social_proof: boolean;
  show_pricing: boolean;
  show_faq: boolean;
  show_cta_banner: boolean;
  show_demo_modal: boolean;
  show_client_portal_link: boolean;

  // Contact / WhatsApp
  whatsapp_number: string;
  whatsapp_message: string;

  // ROI Parameters
  roi_hourly_rate_ghs: number;
  roi_default_clients: number;
  roi_default_slips: number;

  // Structured Content
  faq_items: FaqItem[];
  pricing_tiers: PricingTier[];

  // Maintenance Screen
  maintenance_headline: string;
  maintenance_message: string;
  maintenance_estimated_time?: string;
  maintenance_support_email?: string;

  // Governance & History
  version: number;
  version_history?: any[];
  last_updated_by?: string;
  created_at?: string;
  updated_at?: string;
}

export const DEFAULT_LANDING_CONFIG: LandingPageConfig = {
  id: 1,
  mode: 'public',
  is_published: true,

  announcement_enabled: true,
  announcement_badge: "What's New",
  announcement_text: '🚀 Live: Multi-Pipeline Ingestion with Automatic Zoho & QuickBooks Reconciliation.',
  announcement_link: '#how-it-works',

  hero_badge: 'Autonomous AI Accounting Agents Fleet for Modern Finance Teams',
  hero_headline: 'Autonomous Anti-Fraud AP & Accounting Agents for Modern Enterprises.',
  hero_subheadline:
    'S4 Automations deploys dedicated autonomous accounting agents into your finance workflow. The Forwarding Accounts Payable (F-AP) Agent intercepts supplier bills via email and Telegram, verifies bank accounts against your approved master, applies configurable tax and withholding rules, and posts verified draft bills into Zoho Books, QuickBooks, Xero, Wave, and Sage.',
  hero_primary_cta_text: 'Start 14-Day Free F-AP Pilot',
  hero_primary_cta_action: 'lead_modal',
  hero_secondary_cta_text: 'Explore the Agents Fleet',
  hero_secondary_cta_action: '#how-it-works',
  hero_highlights: [
    'Bank Fraud & Compromise Interception',
    'Configurable Tax & Withholding Engine',
    '1-Tap Mobile Controller Approvals',
  ],

  show_announcement: true,
  show_hero: true,
  show_how_it_works: true,
  show_ocr_sandbox: true,
  show_roi_calculator: true,
  show_integrations: true,
  show_social_proof: true,
  show_pricing: true,
  show_faq: true,
  show_cta_banner: true,
  show_demo_modal: true,
  show_client_portal_link: true,

  whatsapp_number: '233200000000',
  whatsapp_message: "Hi S4 Team, I'd like to test the Forwarding Accounts Payable (F-AP) Agent for my business.",

  roi_hourly_rate_ghs: 75.0,
  roi_default_clients: 12,
  roi_default_slips: 180,

  faq_items: [
    {
      question: 'How does the F-AP Agent prevent bank account fraud and Business Email Compromise?',
      answer:
        "Every vendor bill received via email or Telegram is checked against your organization's Approved Vendor Master. If an invoice contains bank or remittance details differing from your approved records, the agent immediately holds the bill and alerts your controller via Telegram and email before anything reaches your accounting ledger.",
    },
    {
      question: 'How does the agent handle Withholding Tax (WHT), VAT/GST, and multi-jurisdiction tax rules?',
      answer:
        'The F-AP Agent automatically extracts indirect taxes (VAT, GST, Sales Tax) and applies your client-configured withholding tax rules for goods, services, or exempt supplies, posting accurate tax lines directly into Zoho Books, QuickBooks, Xero, Wave, or Sage and exporting audit-ready tax schedules.',
    },
    {
      question: 'Do our suppliers need to install an app or log into a portal?',
      answer:
        'No. Suppliers simply email invoices to your dedicated agent mailbox (e.g. company.f-ap@agents.service4gh.com) or send bill photos to our verified Telegram bot. The agent autonomously extracts and processes the bills.',
    },
    {
      question: 'Can we sync our existing vendors directly from Zoho Books, QuickBooks, or Xero?',
      answer:
        'Yes. With 1 click, S4 pulls your active vendor directory from your connected cloud accounting platform into your master table, highlighting any suppliers that need remittance bank accounts configured.',
    },
    {
      question: 'How much does the F-AP Agent cost after the 14-day free pilot?',
      answer:
        'Pricing is flat and transparent at GHS 500 / month per entity, which includes 500 processed bills, full bank fraud verification, automated tax calculations, email and Telegram bot ingestion, and mobile approvals.',
    },
  ],

  pricing_tiers: [
    {
      id: 'f-ap',
      title: 'Forwarding Accounts Payable (F-AP) Agent',
      subtitle: 'Autonomous anti-fraud AP agent: vendor bill OCR, bank fraud verification, automated tax rules & 1-tap mobile sign-off.',
      price_display: 'GHS 500',
      period: '/ month per entity',
      badge: 'Flagship Anti-Fraud Agent',
      is_popular: true,
      features: [
        'Up to 500 vendor bills / month',
        'Approved Vendor Master Anti-Fraud Bank Check',
        'Business Email Compromise (BEC) Interception',
        'Configurable Tax & Withholding Deduction',
        '1-Click Monthly Tax Schedule CSV Export',
        'Dedicated Virtual Mailbox & Telegram Bot',
        '1-Tap Mobile Controller Approvals',
      ],
      cta_text: 'Start 14-Day Free Pilot',
      cta_action: 'lead_modal',
    },
    {
      id: 'ar',
      title: 'Daily Accounts Receivable (AR) Agent',
      subtitle: 'Daily customer waybills & sales slips ingestion with customer rate-card reconciliation & batch customer invoicing.',
      price_display: 'GHS 500',
      period: '/ month per entity',
      badge: 'Revenue Billing Agent',
      is_popular: false,
      features: [
        'Up to 500 sales waybills & slips / month',
        'Customer Rate Card & SKU Price Reconciliation',
        'Automated Batch Customer Invoicing in Zoho Books',
        'Cross-Agent Ingestion Handover from F-AP',
        'Discrepancy Exception Management',
        'Direct Sync to Zoho Books & QuickBooks',
      ],
      cta_text: 'Start Free AR Pilot',
      cta_action: 'lead_modal',
    },
    {
      id: 'fleet',
      title: 'Complete Autonomous Accounting Fleet',
      subtitle: 'Full 4-agent autonomous accounting office: AP, AR, General Ledger Reconciler, and Financial Reporter.',
      price_display: 'GHS 1,500',
      period: '/ month per entity',
      badge: 'All 4 AI Agents',
      is_popular: false,
      features: [
        'All 4 Agents (F-AP, AR, GL, FR) Included',
        '2,000 pooled documents / month',
        'Real-time Multi-Way Bank & MoMo Reconciliation',
        'Automated Monthly IFRS Reporting Drafts',
        'Dedicated Telegram VIP Controller Desk',
        'Priority SLA & Custom Blueprint Mapping',
      ],
      cta_text: 'Start Full Fleet Pilot',
      cta_action: 'lead_modal',
    },
  ],

  maintenance_headline: 'S4 Automations is Upgrading',
  maintenance_message:
    'We are currently deploying high-throughput ingestion engine updates. Existing scheduled automated pipelines continue running in the background. Public registrations will re-open shortly.',
  maintenance_estimated_time: 'Resuming at 08:00 UTC',
  maintenance_support_email: 'support@service4gh.com',

  version: 1,
};

export async function fetchLandingPageConfig(): Promise<LandingPageConfig> {
  try {
    const res = await resilientFetch('/api/v1/marketing/landing-config');
    if (!res.ok) {
      return DEFAULT_LANDING_CONFIG;
    }
    const data = await res.json();
    // If backend returns stale/legacy config, ensure modern F-AP defaults take precedence
    const hasLegacyTiers =
      Array.isArray(data.pricing_tiers) &&
      (data.pricing_tiers.some((t: any) => t.id === 'business' || t.id === 'growth') ||
        !data.pricing_tiers.some((t: any) => t.id === 'f-ap'));
    const isLegacyHeadline =
      !data.hero_headline || data.hero_headline.includes('Stop Manually Keying');

    if (hasLegacyTiers || isLegacyHeadline) {
      return {
        ...DEFAULT_LANDING_CONFIG,
        ...data,
        hero_badge: DEFAULT_LANDING_CONFIG.hero_badge,
        hero_headline: DEFAULT_LANDING_CONFIG.hero_headline,
        hero_subheadline: DEFAULT_LANDING_CONFIG.hero_subheadline,
        hero_highlights: DEFAULT_LANDING_CONFIG.hero_highlights,
        hero_primary_cta_text: DEFAULT_LANDING_CONFIG.hero_primary_cta_text,
        hero_secondary_cta_text: DEFAULT_LANDING_CONFIG.hero_secondary_cta_text,
        pricing_tiers: DEFAULT_LANDING_CONFIG.pricing_tiers,
        faq_items: DEFAULT_LANDING_CONFIG.faq_items,
      };
    }
    return { ...DEFAULT_LANDING_CONFIG, ...data };
  } catch (err) {
    console.warn('Falling back to static default landing page configuration:', err);
    return DEFAULT_LANDING_CONFIG;
  }
}

export async function saveLandingPageConfig(
  payload: Partial<LandingPageConfig>
): Promise<{ success: boolean; message: string; config: LandingPageConfig }> {
  const res = await resilientFetch('/api/v1/marketing/landing-config', {
    method: 'PUT',
    headers: getAuthHeaders(),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Save Landing Page Configuration');
}

export async function rollbackLandingPageConfig(
  versionId: number
): Promise<{ success: boolean; message: string; config: LandingPageConfig }> {
  const res = await resilientFetch(`/api/v1/marketing/landing-config/rollback/${versionId}`, {
    method: 'POST',
    headers: getAuthHeaders(),
  });
  return handleResponse(res, `Rollback to Version ${versionId}`);
}

export async function fetchMarketingLeadsList(
  statusFilter?: string,
  search?: string
): Promise<{ leads: any[]; total_count: number }> {
  const params = new URLSearchParams();
  if (statusFilter && statusFilter !== 'ALL') params.append('status_filter', statusFilter);
  if (search) params.append('search', search);

  const res = await resilientFetch(`/api/v1/marketing/leads?${params.toString()}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch Inbound Leads');
}

export async function updateMarketingLeadStatus(
  leadId: number,
  newStatus: string,
  notes?: string
): Promise<{ success: boolean; lead: any }> {
  const res = await resilientFetch(`/api/v1/marketing/leads/${leadId}/status`, {
    method: 'PATCH',
    headers: getAuthHeaders(),
    body: JSON.stringify({ status: newStatus, notes }),
  });
  return handleResponse(res, 'Update Lead Status');
}

// -------------------------------------------------------------------------
// Billing, Customer Subscriptions & Cost Monitor API
// -------------------------------------------------------------------------

export interface BoosterPackOption {
  id?: string;
  slips: number;
  price_ghs: number;
  unit_rate: number;
  badge: string;
  is_popular?: boolean;
}

export interface SubscriptionTierConfig {
  tier_id: string;
  name: string;
  description: string;
  price_ghs: number;
  price_annual_ghs: number;
  document_allowance: number;
  max_clients: number;
  extra_client_price_ghs: number;
  overage_rate_ghs: number;
  badge: string;
  is_popular?: boolean;
}

export interface PlatformPricingConfig {
  id?: number;
  currency: string;
  usd_to_ghs_rate: number;
  trial_days: number;
  trial_document_quota: number;
  grace_period_days: number;
  tiers: SubscriptionTierConfig[];
  booster_packs: BoosterPackOption[];
  sync_landing_page: boolean;
  updated_at?: string;
}

export interface BillingOverview {
  mrr_ghs: number;
  arr_ghs: number;
  mrr_usd: number;
  infra_cost_30d_ghs: number;
  infra_cost_30d_usd: number;
  gross_profit_margin_percent: number;
  active_subscriptions_count: number;
  trialing_accounts_count: number;
  expiring_trials_count: number;
  past_due_count: number;
  overdue_payments_count: number;
  booster_packs: BoosterPackOption[];
}

export interface CustomerSubscription {
  id: string;
  name: string;
  org_type: string;
  plan_tier: string;
  subscription_status: string;
  billing_cycle: string;
  currency: string;
  base_price: number;
  current_period_start?: string;
  current_period_end?: string;
  trial_start_at?: string;
  trial_ends_at?: string;
  trial_days_remaining?: number;
  trial_document_quota: number;
  monthly_document_allowance: number;
  monthly_documents_processed: number;
  topup_document_balance: number;
  total_available_capacity: number;
  quota_utilization_percent: number;
  overage_rate_per_doc: number;
  billing_contact_name?: string;
  billing_contact_email?: string;
  billing_contact_phone?: string;
  billing_notes?: string;
  max_clients: number;
  is_active: boolean;
}

export interface CustomerPayment {
  id: number;
  organization_id: string;
  invoice_number: string;
  amount: number;
  currency: string;
  period_covered: string;
  payment_status: string;
  payment_channel: string;
  payment_type: string;
  transaction_reference?: string;
  due_date?: string;
  paid_at?: string;
  admin_notes?: string;
  created_at: string;
}

export interface CostMonitorData {
  summary: {
    period_days: number;
    total_cost_usd: number;
    total_cost_ghs: number;
    total_api_calls: number;
    failed_calls: number;
    overall_success_rate: number;
    services: Record<
      string,
      {
        name: string;
        calls: number;
        tokens: number;
        cost_usd: number;
        cost_ghs: number;
        errors: number;
        avg_latency_ms: number;
        unit_label: string;
      }
    >;
    client_attribution: Array<{
      client_id: string;
      total_calls: number;
      gemini_tokens: number;
      cost_usd: number;
      cost_ghs: number;
    }>;
  };
  recent_api_calls: any[];
}

export async function fetchBillingOverview(): Promise<BillingOverview> {
  const res = await resilientFetch('/api/v1/billing/overview', {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch Billing Overview');
}

export async function fetchCustomerSubscriptions(
  statusFilter?: string,
  search?: string
): Promise<{ organizations: CustomerSubscription[]; total_count: number }> {
  const params = new URLSearchParams();
  if (statusFilter && statusFilter !== 'ALL') params.append('status_filter', statusFilter);
  if (search) params.append('search', search);

  const res = await resilientFetch(`/api/v1/billing/organizations?${params.toString()}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch Customer Subscriptions');
}

export async function updateCustomerSubscription(
  orgId: string,
  payload: Partial<CustomerSubscription>
): Promise<{ success: boolean; message: string; organization: CustomerSubscription }> {
  const res = await resilientFetch(`/api/v1/billing/organizations/${orgId}/subscription`, {
    method: 'PATCH',
    headers: getAuthHeaders(),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Update Customer Subscription');
}

export async function applyBoosterPack(
  orgId: string,
  payload: {
    slips_count: number;
    amount_ghs: number;
    payment_channel: string;
    transaction_reference?: string;
    mark_as_paid?: boolean;
    notes?: string;
  }
): Promise<{ success: boolean; message: string; new_balance: number; payment: CustomerPayment }> {
  const res = await resilientFetch(`/api/v1/billing/organizations/${orgId}/booster-pack`, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Apply Booster Pack');
}

export async function extendCustomerTrial(
  orgId: string,
  payload: { additional_days: number; additional_slips: number; notes?: string }
): Promise<{ success: boolean; message: string; trial_ends_at: string; new_quota: number }> {
  const res = await resilientFetch(`/api/v1/billing/organizations/${orgId}/extend-trial`, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Extend Customer Trial');
}

export async function convertTrialToPaid(
  orgId: string,
  payload: {
    plan_tier: string;
    base_price: number;
    billing_cycle: string;
    currency: string;
    payment_channel: string;
    transaction_reference?: string;
    notes?: string;
  }
): Promise<{ success: boolean; message: string; organization: CustomerSubscription; payment: CustomerPayment }> {
  const res = await resilientFetch(`/api/v1/billing/organizations/${orgId}/convert-to-paid`, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Convert Trial to Paid');
}

export async function fetchCustomerPayments(
  orgId?: string,
  statusFilter?: string,
  paymentType?: string
): Promise<{ payments: CustomerPayment[]; total_count: number }> {
  const params = new URLSearchParams();
  if (orgId) params.append('organization_id', orgId);
  if (statusFilter && statusFilter !== 'ALL') params.append('status_filter', statusFilter);
  if (paymentType) params.append('payment_type', paymentType);

  const res = await resilientFetch(`/api/v1/billing/payments?${params.toString()}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch Customer Payments');
}

export async function recordCustomerPayment(payload: {
  organization_id: string;
  amount: number;
  currency?: string;
  period_covered?: string;
  payment_channel?: string;
  payment_type?: string;
  transaction_reference?: string;
  payment_status?: string;
  admin_notes?: string;
}): Promise<{ success: boolean; message: string; payment: CustomerPayment }> {
  const res = await resilientFetch('/api/v1/billing/payments/record', {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Record Customer Payment');
}

export async function updatePaymentStatus(
  paymentId: number,
  newStatus: string,
  notes?: string
): Promise<{ success: boolean; message: string; payment: CustomerPayment }> {
  const res = await resilientFetch(`/api/v1/billing/payments/${paymentId}/status`, {
    method: 'PATCH',
    headers: getAuthHeaders(),
    body: JSON.stringify({ payment_status: newStatus, admin_notes: notes }),
  });
  return handleResponse(res, 'Update Payment Status');
}

export async function fetchPaidServicesCostMonitor(days: number = 30): Promise<CostMonitorData> {
  const res = await resilientFetch(`/api/v1/billing/cost-monitor?days=${days}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch 3rd-Party Cost Monitor');
}

export async function fetchPlatformPricingConfig(): Promise<PlatformPricingConfig> {
  const res = await resilientFetch('/api/v1/billing/pricing-config', {
    headers: getAuthHeaders(),
  });
  const data = await handleResponse<{ config: PlatformPricingConfig }>(
    res,
    'Fetch Platform Pricing Config'
  );
  return data.config;
}

export async function updatePlatformPricingConfig(
  payload: Partial<PlatformPricingConfig>
): Promise<{ success: boolean; message: string; config: PlatformPricingConfig }> {
  const res = await resilientFetch('/api/v1/billing/pricing-config', {
    method: 'PUT',
    headers: getAuthHeaders(),
    body: JSON.stringify(payload),
  });
  return handleResponse<{ success: boolean; message: string; config: PlatformPricingConfig }>(
    res,
    'Update Platform Pricing Config'
  );
}

export interface ClientBillingQuota {
  organization_id: string;
  organization_name?: string;
  plan_tier: string;
  subscription_status: string;
  monthly_allowance: number;
  monthly_processed: number;
  topup_balance: number;
  standard_remaining: number;
  total_remaining: number;
  usage_percentage: number;
  is_over_quota: boolean;
  warning_needed: boolean;
  renewal_date: string | null;
  overage_rate_per_doc: number;
}

export interface BoosterOption {
  id: string;
  title: string;
  slips: number;
  price_ghs: number;
  rate_display: string;
  badge: string;
}

export interface ClientBillingStatusResponse {
  status: string;
  quota: ClientBillingQuota;
  booster_options: BoosterOption[];
  available_plans: Array<{
    id: string;
    name: string;
    allowance: number;
    price_ghs: number;
    description: string;
  }>;
}

export async function fetchClientBillingStatus(clientOrOrgId: string): Promise<ClientBillingStatusResponse> {
  const res = await resilientFetch(`/api/v1/billing/client-status/${clientOrOrgId}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse<ClientBillingStatusResponse>(res, 'Fetch Client Billing Status');
}

export async function createCheckoutSession(payload: {
  organization_id?: string;
  email?: string;
  payment_type: 'AGENT_SUBSCRIPTION' | 'SUBSCRIPTION' | 'BOOSTER_PACK' | string;
  plan_tier?: string;
  agent_template_id?: string;
  client_id?: string;
  booster_pack_id?: string;
  slips_count?: number;
  amount_ghs: number;
  callback_url?: string;
}): Promise<{
  status: string;
  authorization_url?: string;
  access_code?: string;
  reference: string;
  is_mock?: boolean;
  message?: string;
}> {
  const res = await resilientFetch('/api/v1/billing/checkout-session', {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Create Checkout Session');
}

export async function verifyCheckoutReference(reference: string): Promise<{
  status: string;
  verified?: boolean;
  result?: any;
}> {
  const res = await resilientFetch(`/api/v1/billing/verify-checkout/${reference}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Verify Checkout Reference');
}

export async function fetchClientVendors(clientId: string): Promise<{
  client_id: string;
  total: number;
  pending_bank_count: number;
  vendors: any[];
}> {
  const res = await resilientFetch(`/api/v1/clients/${clientId}/vendors`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch Client Vendors');
}

export async function syncClientVendorsFromErp(clientId: string): Promise<{
  success: boolean;
  message: string;
  synced_count: number;
  new_count: number;
  pending_bank_count: number;
  total_vendors: number;
  vendors: any[];
}> {
  const res = await resilientFetch(`/api/v1/clients/${clientId}/vendors/sync-from-erp`, {
    method: 'POST',
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Sync Vendors from ERP');
}

export async function upsertClientVendor(clientId: string, payload: any): Promise<{
  success: boolean;
  vendor: any;
}> {
  const res = await resilientFetch(`/api/v1/clients/${clientId}/vendors`, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Update Client Vendor');
}

export async function importClientVendorsCsv(clientId: string, csvContent: string): Promise<{
  success: boolean;
  imported_count: number;
  errors: string[];
  message: string;
}> {
  const res = await resilientFetch(`/api/v1/clients/${clientId}/vendors/import-csv`, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify({ csv_content: csvContent }),
  });
  return handleResponse(res, 'Import Vendors CSV');
}

export async function downloadClientWhtSchedule(clientId: string, month: string): Promise<Blob> {
  const res = await resilientFetch(`/api/v1/clients/${encodeURIComponent(clientId)}/reports/wht-schedule?month=${encodeURIComponent(month)}`, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Failed to download WHT Schedule');
  }
  return res.blob();
}

export interface CustomerMappingEntry {
  zoho_contact_id: string;
  name: string;
  currency_code?: string;
  updated_at?: string;
}

export interface CustomerMappingsResponse {
  client_id: string;
  client_name: string;
  mappings: Record<string, CustomerMappingEntry>;
  active_contacts: Array<{
    contact_id: string;
    contact_name: string;
    company_name?: string;
    currency_code?: string;
  }>;
  auto_create_missing_contacts: boolean;
  zoho_connected?: boolean;
  zoho_org_id?: string;
  zoho_org_name?: string;
  error_hint?: string;
}

export async function fetchCustomerMappings(clientId: string): Promise<CustomerMappingsResponse> {
  const res = await resilientFetch(`/api/v1/clients/${clientId}/customer-mappings`, {
    headers: getAuthHeaders(),
  });
  return handleResponse<CustomerMappingsResponse>(res, 'Fetch Customer Mappings');
}

export async function saveCustomerMapping(
  clientId: string,
  payload: {
    alias: string;
    zoho_contact_id: string;
    name?: string;
    currency_code?: string;
  }
): Promise<{
  success: boolean;
  alias: string;
  mapping: CustomerMappingEntry;
  retroactive_staged_updated: number;
  message: string;
}> {
  const res = await resilientFetch(`/api/v1/clients/${clientId}/customer-mappings`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Save Customer Mapping');
}

export async function deleteCustomerMapping(
  clientId: string,
  alias: string
): Promise<{ success: boolean; alias: string; message: string }> {
  const res = await resilientFetch(`/api/v1/clients/${clientId}/customer-mappings/${encodeURIComponent(alias)}`, {
    method: 'DELETE',
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Delete Customer Mapping');
}

export interface DiscoveredAliasSuggestion {
  alias: string;
  zoho_contact_id: string;
  official_name: string;
  source_rationale: string;
}

export interface AutoDiscoverAliasesResponse {
  total_discovered: number;
  suggestions: DiscoveredAliasSuggestion[];
}

export async function autoDiscoverCustomerAliases(
  clientId: string
): Promise<AutoDiscoverAliasesResponse> {
  const res = await resilientFetch(`/api/v1/clients/${clientId}/customer-mappings/auto-discover`, {
    method: 'POST',
    headers: getAuthHeaders(),
  });
  return handleResponse<AutoDiscoverAliasesResponse>(res, 'Auto-Discover Customer Aliases');
}

export async function bulkSaveCustomerMappings(
  clientId: string,
  mappings: Array<{ alias: string; zoho_contact_id: string; name?: string; currency_code?: string }>
): Promise<{ success: boolean; saved_count: number; retroactive_staged_updated: number; message: string }> {
  const res = await resilientFetch(`/api/v1/clients/${clientId}/customer-mappings/bulk`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ mappings }),
  });
  return handleResponse(res, 'Bulk Save Customer Mappings');
}

// -------------------------------------------------------------------------
// Client Knowledge Base & Multi-Channel Agent Communications Endpoints
// -------------------------------------------------------------------------

export async function fetchClientKnowledge(
  clientId: string,
  params?: { category?: string; agentId?: string; activeOnly?: boolean; search?: string }
): Promise<import('../types/client').ClientKnowledgeResponse> {
  const query = new URLSearchParams();
  if (params?.category) query.set('category', params.category);
  if (params?.agentId) query.set('agent_id', params.agentId);
  if (params?.activeOnly !== undefined) query.set('active_only', String(params.activeOnly));
  if (params?.search) query.set('search', params.search);
  const qs = query.toString() ? `?${query.toString()}` : '';
  const res = await resilientFetch(`/api/v1/clients/${clientId}/knowledge${qs}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse<import('../types/client').ClientKnowledgeResponse>(res, `Fetch knowledge base for ${clientId}`);
}

export async function saveClientKnowledgeEntry(
  clientId: string,
  payload: {
    category: string;
    rule_key: string;
    rule_value: string;
    natural_language_rule?: string;
    agent_id?: string | null;
    structured_data?: Record<string, any>;
    source?: string;
    confidence?: number;
  }
): Promise<{
  success: boolean;
  action: string;
  entry: import('../types/client').ClientKnowledgeEntry;
  summary: import('../types/client').ClientKnowledgeSummary;
}> {
  const res = await resilientFetch(`/api/v1/clients/${clientId}/knowledge`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Save Client Knowledge Entry');
}

export async function teachClientKnowledge(
  clientId: string,
  payload: {
    instruction_text: string;
    agent_id?: string | null;
    source?: string;
  }
): Promise<{
  success: boolean;
  learned_count: number;
  learned_rules: Array<any>;
  summary: import('../types/client').ClientKnowledgeSummary;
}> {
  const res = await resilientFetch(`/api/v1/clients/${clientId}/knowledge/teach`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Teach Client Knowledge');
}

export async function toggleClientKnowledgeEntry(
  clientId: string,
  entryId: number,
  isActive: boolean
): Promise<{
  success: boolean;
  entry: import('../types/client').ClientKnowledgeEntry;
  summary: import('../types/client').ClientKnowledgeSummary;
}> {
  const res = await resilientFetch(`/api/v1/clients/${clientId}/knowledge/${entryId}/toggle`, {
    method: 'PATCH',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ is_active: isActive }),
  });
  return handleResponse(res, 'Toggle Knowledge Entry');
}

export async function deleteClientKnowledgeEntry(
  clientId: string,
  entryId: number
): Promise<{
  success: boolean;
  deleted_id: number;
  summary: import('../types/client').ClientKnowledgeSummary;
}> {
  const res = await resilientFetch(`/api/v1/clients/${clientId}/knowledge/${entryId}`, {
    method: 'DELETE',
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Delete Knowledge Entry');
}

export async function fetchAgentMessages(
  clientId: string,
  agentId: string,
  channel?: string
): Promise<{
  client_id: string;
  agent_id: string;
  count: number;
  messages: import('../types/client').AgentMessageItem[];
}> {
  const qs = channel && channel !== 'ALL' ? `?channel=${encodeURIComponent(channel)}` : '';
  const res = await resilientFetch(`/api/v1/agents/${clientId}/${agentId}/messages${qs}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, `Fetch messages for agent ${agentId}`);
}

export async function sendAgentMessage(
  clientId: string,
  agentId: string,
  payload: {
    message: string;
    channel?: 'IN_APP' | 'EMAIL' | 'TELEGRAM';
    sender_address?: string;
    subject?: string;
    dispatch_external?: boolean;
  }
): Promise<{
  success: boolean;
  client_id: string;
  client_name: string;
  agent_id: string;
  agent_name: string;
  agent_email: string;
  channel: string;
  inbound_message: import('../types/client').AgentMessageItem;
  outbound_message: import('../types/client').AgentMessageItem;
  reply_text: string;
  learned_rules: Array<any>;
  clarifications_updated: number;
}> {
  const res = await resilientFetch(`/api/v1/agents/${clientId}/${agentId}/message`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, `Send message to agent ${agentId}`);
}

export async function executeAgentGoal(
  clientId: string,
  agentId: string,
  payload: {
    goal?: string;
    month?: string;
    year?: number;
    autonomy_override?: import('../types/client').AgentAutonomyLevel;
    explicit_human_command?: boolean;
  }
): Promise<{
  success: boolean;
  run: import('../types/client').AgentExecutionRun;
}> {
  const res = await resilientFetch(`/api/v1/agents/${clientId}/${agentId}/execute-goal`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, `Execute goal for agent ${agentId}`);
}

export async function fetchAgentRuns(
  clientId: string,
  agentId: string,
  limit = 25
): Promise<{
  client_id: string;
  agent_id: string;
  count: number;
  runs: import('../types/client').AgentExecutionRun[];
}> {
  const res = await resilientFetch(`/api/v1/agents/${clientId}/${agentId}/runs?limit=${limit}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, `Fetch reasoning runs for agent ${agentId}`);
}

export async function updateAgentAutonomyPolicy(
  clientId: string,
  agentId: string,
  payload: {
    autonomy_level?: import('../types/client').AgentAutonomyLevel;
    schedule_frequency?: string;
    auto_approve_threshold?: number;
    auto_apply_knowledge?: boolean;
    auto_query_anomalies?: boolean;
    proactive_SLA_reminders?: boolean;
  }
): Promise<{
  success: boolean;
  agent: import('../types/client').IngestionPipeline;
}> {
  const res = await resilientFetch(`/api/v1/agents/${clientId}/${agentId}/autonomy`, {
    method: 'PATCH',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, `Update autonomy policy for agent ${agentId}`);
}

export async function triggerAgentHeartbeat(payload?: {
  client_id?: string;
  force?: boolean;
  month?: string;
  year?: number;
}): Promise<{
  status: string;
  clients_checked: number;
  agents_evaluated: number;
  runs_executed: number;
  runs_skipped: number;
  executed_runs: import('../types/client').AgentExecutionRun[];
}> {
  const res = await resilientFetch(`/api/v1/agents/heartbeat`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload || {}),
  });
  return handleResponse(res, 'Trigger multi-agent heartbeat sweep');
}

export async function uploadVendorInvoiceToFApAgent(
  clientId: string,
  formData: FormData
): Promise<any> {
  const headers = getAuthHeaders();
  delete (headers as Record<string, string>)['Content-Type'];
  const res = await resilientFetch(`/api/v1/agents/${clientId}/f-ap/process-invoice`, {
    method: 'POST',
    headers,
    body: formData,
  });
  return handleResponse<any>(res, 'Upload vendor invoice to F-AP agent');
}

// =========================================================================
// Platform Admin Console (/api/v1/admin/*)
// =========================================================================

export async function fetchAdminOverview(): Promise<AdminOverviewData> {
  const res = await resilientFetch(`/api/v1/admin/overview`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch platform admin overview');
}

export async function createAdminOrganization(payload: {
  name: string;
  org_type?: string;
  plan_tier?: string;
  max_clients?: number;
  billing_email?: string;
  trial_days?: number;
  owner_email?: string;
  owner_name?: string;
  white_label_logo_url?: string;
  custom_portal_subdomain?: string;
  storage_strategy?: string;
  custom_gdrive_folder_id?: string;
}): Promise<{ success: boolean; message: string; organization: any }> {
  const res = await resilientFetch(`/api/v1/admin/organizations`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Create organization tenant');
}

export async function fetchAdminOrganizationDetail(orgId: string): Promise<AdminTenantDetail> {
  const res = await resilientFetch(`/api/v1/admin/organizations/${orgId}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, `Fetch organization detail ${orgId}`);
}

export async function updateAdminOrganizationSettings(
  orgId: string,
  payload: {
    name?: string;
    org_type?: string;
    billing_email?: string;
    white_label_logo_url?: string;
    custom_portal_subdomain?: string;
    storage_strategy?: string;
    custom_gdrive_folder_id?: string;
  }
): Promise<{ success: boolean; message: string; organization: any }> {
  const res = await resilientFetch(`/api/v1/admin/organizations/${orgId}/settings`, {
    method: 'PATCH',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, `Update organization settings ${orgId}`);
}

export async function updateAdminOrganizationStatus(
  orgId: string,
  payload: {
    is_active: boolean;
    subscription_status?: string;
    reason?: string;
  }
): Promise<{ success: boolean; message: string; organization: any }> {
  const res = await resilientFetch(`/api/v1/admin/organizations/${orgId}/status`, {
    method: 'PATCH',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, `Update organization status ${orgId}`);
}

export async function startAdminImpersonation(
  organizationId: string,
  reason?: string
): Promise<{
  success: boolean;
  impersonating_org: {
    id: string;
    name: string;
    org_type: string;
    plan_tier: string;
    subscription_status: string;
    is_active: boolean;
  };
  message: string;
}> {
  const res = await resilientFetch(`/api/v1/admin/impersonate`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ organization_id: organizationId, reason: reason || 'Platform operator inspection' }),
  });
  return handleResponse(res, 'Start tenant impersonation');
}

export async function exitAdminImpersonation(organizationId?: string): Promise<{
  success: boolean;
  message: string;
}> {
  const res = await resilientFetch(`/api/v1/admin/impersonate/exit`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ organization_id: organizationId || null }),
  });
  return handleResponse(res, 'Exit tenant impersonation');
}

export async function fetchPlatformSuperAdmins(): Promise<{
  super_admins: PlatformSuperAdmin[];
  total_count: number;
}> {
  const res = await resilientFetch(`/api/v1/admin/super-admins`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch platform super-admins');
}

export async function addPlatformSuperAdmin(payload: {
  email: string;
  name?: string;
  notes?: string;
}): Promise<{ success: boolean; super_admin: PlatformSuperAdmin }> {
  const res = await resilientFetch(`/api/v1/admin/super-admins`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Add platform super-admin');
}

export async function revokePlatformSuperAdmin(adminId: string): Promise<{
  success: boolean;
  message: string;
}> {
  const res = await resilientFetch(`/api/v1/admin/super-admins/${adminId}`, {
    method: 'DELETE',
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Revoke platform super-admin');
}

export async function fetchAdminUsers(params?: {
  organization_id?: string;
  role?: string;
  search?: string;
}): Promise<{ users: CrossTenantUser[]; total_count: number }> {
  const qs = new URLSearchParams();
  if (params?.organization_id) qs.set('organization_id', params.organization_id);
  if (params?.role) qs.set('role', params.role);
  if (params?.search) qs.set('search', params.search);
  const query = qs.toString() ? `?${qs.toString()}` : '';
  const res = await resilientFetch(`/api/v1/admin/users${query}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch platform users');
}

export async function updateAdminMembership(
  membershipId: string,
  payload: { role?: string; title?: string; is_primary?: boolean }
): Promise<{ success: boolean; membership: any }> {
  const res = await resilientFetch(`/api/v1/admin/memberships/${membershipId}`, {
    method: 'PATCH',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Update user membership');
}

export async function fetchAdminAgentFleet(params?: {
  client_id?: string;
  organization_id?: string;
}): Promise<{ total_agents: number; agents: AdminAgentFleetEntry[] }> {
  const qs = new URLSearchParams();
  if (params?.client_id) qs.set('client_id', params.client_id);
  if (params?.organization_id) qs.set('organization_id', params.organization_id);
  const query = qs.toString() ? `?${qs.toString()}` : '';
  const res = await resilientFetch(`/api/v1/admin/agent-fleet${query}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch global agent fleet');
}

export async function fetchAdminAgentRuns(params?: {
  client_id?: string;
  status_filter?: string;
  trigger_type?: string;
  limit?: number;
  offset?: number;
}): Promise<{ runs: AdminAgentRunEntry[]; total_count: number }> {
  const qs = new URLSearchParams();
  if (params?.client_id) qs.set('client_id', params.client_id);
  if (params?.status_filter) qs.set('status_filter', params.status_filter);
  if (params?.trigger_type) qs.set('trigger_type', params.trigger_type);
  if (params?.limit) qs.set('limit', String(params.limit));
  if (params?.offset) qs.set('offset', String(params.offset));
  const query = qs.toString() ? `?${qs.toString()}` : '';
  const res = await resilientFetch(`/api/v1/admin/agent-runs${query}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch global agent runs');
}

export async function fetchAdminAgentMessages(params?: {
  channel?: string;
  direction?: string;
  client_id?: string;
  limit?: number;
}): Promise<{ messages: AdminAgentMessageEntry[]; total_count: number }> {
  const qs = new URLSearchParams();
  if (params?.channel) qs.set('channel', params.channel);
  if (params?.direction) qs.set('direction', params.direction);
  if (params?.client_id) qs.set('client_id', params.client_id);
  if (params?.limit) qs.set('limit', String(params.limit));
  const query = qs.toString() ? `?${qs.toString()}` : '';
  const res = await resilientFetch(`/api/v1/admin/agent-messages${query}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch global agent messages');
}

export async function fetchAdminGatewayHealth(): Promise<GatewayHealthData> {
  const res = await resilientFetch(`/api/v1/admin/gateway-health`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch gateway health');
}

export async function provisionAdminEmailParseRoute(): Promise<{
  success: boolean;
  status: string;
  mx_configured: boolean;
  mx_records: string[];
  expected_mx: string;
  parse_route_configured: boolean;
  parse_route_url?: string | null;
}> {
  const res = await resilientFetch(`/api/v1/admin/email-gateway/provision-parse-route`, {
    method: 'POST',
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Provision Mailjet Parse Route');
}

export async function testAdminEmailRoute(recipientEmail: string): Promise<{
  resolved: boolean;
  recipient_email: string;
  client_id?: string;
  client_name?: string;
  agent_id?: string;
  agent_name?: string;
  agent_section?: string;
  agent_email?: string;
  is_active?: boolean;
  error?: string;
}> {
  const res = await resilientFetch(`/api/v1/admin/email-gateway/test-route`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...getAuthHeaders() },
    body: JSON.stringify({ recipient_email: recipientEmail }),
  });
  return handleResponse(res, 'Test agent email route');
}

export async function sendAdminTestEmail(toEmail: string): Promise<{
  success: boolean;
  status_code?: number | null;
  to_email: string;
  from_email: string;
  response_text: string;
}> {
  const res = await resilientFetch(`/api/v1/admin/email-gateway/send-test-reply`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...getAuthHeaders() },
    body: JSON.stringify({ to_email: toEmail }),
  });
  return handleResponse(res, 'Send diagnostic test email');
}

export async function fetchStockAgentCatalog(params?: {
  scope?: string;
  section?: string;
  client_id?: string;
}): Promise<{
  total_count: number;
  total_templates: number;
  stock_count: number;
  deployed_count: number;
  templates: StockAgentTemplate[];
  agents: StockAgentTemplate[];
  virtual_email_domain: string;
}> {
  const qs = new URLSearchParams();
  if (params?.scope) qs.set('scope', params.scope);
  if (params?.section) qs.set('section', params.section);
  if (params?.client_id) qs.set('client_id', params.client_id);
  const query = qs.toString() ? `?${qs.toString()}` : '';
  const res = await resilientFetch(`/api/v1/admin/agent-catalog${query}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch stock agent catalog');
}

export async function promoteAgentToStockTemplate(agentId: string): Promise<{
  success: boolean;
  message?: string;
  stock_template: StockAgentTemplate;
}> {
  const res = await resilientFetch(`/api/v1/admin/agent-catalog/promote-to-stock/${agentId}`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
  });
  return handleResponse(res, 'Promote agent to stock template');
}

export async function downloadVendorMasterTemplate(clientId: string): Promise<string> {
  const res = await resilientFetch(`/api/v1/admin/clients/${clientId}/vendors/template`, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) {
    throw new Error(`Failed to download vendor template: ${res.statusText}`);
  }
  return res.text();
}

export async function fetchAdminClientVendors(clientId: string): Promise<{
  client_id: string;
  total: number;
  vendors: ClientVendorRecord[];
}> {
  const res = await resilientFetch(`/api/v1/admin/clients/${clientId}/vendors`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch client vendors');
}

export async function createClientVendor(clientId: string, payload: Partial<ClientVendorRecord>): Promise<{
  success: boolean;
  vendor: ClientVendorRecord;
}> {
  const res = await resilientFetch(`/api/v1/admin/clients/${clientId}/vendors`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Create vendor record');
}

export async function importVendorsCsv(clientId: string, csvContent: string): Promise<{
  success: boolean;
  client_id: string;
  imported_count: number;
  errors: string[];
}> {
  const res = await resilientFetch(`/api/v1/admin/clients/${clientId}/vendors/import-csv`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ csv_content: csvContent }),
  });
  return handleResponse(res, 'Import vendors CSV');
}

export async function deployStockAgent(payload: DeployStockAgentPayload): Promise<{
  success: boolean;
  message: string;
  client_id: string;
  agent: any;
  virtual_email: string;
  vendors_seeded: number;
  telegram_spaces_bound: number;
}> {
  const res = await resilientFetch(`/api/v1/admin/agent-fleet/deploy`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Deploy stock agent');
}

export async function fetchAdminAuditLogs(params?: {
  client_id?: string;
  action?: string;
  actor_email?: string;
  source_type?: string;
  search?: string;
  limit?: number;
  offset?: number;
}): Promise<{
  logs: AdminAuditLogEntry[];
  total_count: number;
  available_actions: string[];
}> {
  const qs = new URLSearchParams();
  if (params?.client_id) qs.set('client_id', params.client_id);
  if (params?.action) qs.set('action', params.action);
  if (params?.actor_email) qs.set('actor_email', params.actor_email);
  if (params?.source_type) qs.set('source_type', params.source_type);
  if (params?.search) qs.set('search', params.search);
  if (params?.limit) qs.set('limit', String(params.limit));
  if (params?.offset) qs.set('offset', String(params.offset));
  const query = qs.toString() ? `?${qs.toString()}` : '';
  const res = await resilientFetch(`/api/v1/admin/audit-logs${query}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch audit logs');
}

export async function downloadAdminAuditLogsCsv(params?: {
  client_id?: string;
  action?: string;
  actor_email?: string;
  source_type?: string;
  search?: string;
}): Promise<void> {
  const qs = new URLSearchParams();
  qs.set('format', 'csv');
  if (params?.client_id) qs.set('client_id', params.client_id);
  if (params?.action) qs.set('action', params.action);
  if (params?.actor_email) qs.set('actor_email', params.actor_email);
  if (params?.source_type) qs.set('source_type', params.source_type);
  if (params?.search) qs.set('search', params.search);
  const res = await resilientFetch(`/api/v1/admin/audit-logs?${qs.toString()}`, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) {
    throw new Error(`CSV export failed (${res.status})`);
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = `s4_audit_logs_${new Date().toISOString().slice(0, 10)}.csv`;
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  URL.revokeObjectURL(url);
}

export async function fetchAdminTenantTelemetry(days: number = 30): Promise<TenantTelemetryBreakdown> {
  const res = await resilientFetch(`/api/v1/admin/telemetry/tenants?days=${days}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch per-tenant AI telemetry');
}

// ============================================================================
// General Ledger (GL) Closing & Working Papers Interfaces & API Functions
// ============================================================================

export interface TrialBalanceAccount {
  account_id: string;
  account_code: string;
  account_name: string;
  account_type: string;
  debit: number;
  credit: number;
  balance: number;
}

export interface TrialBalanceResponse {
  client_id: string;
  client_name: string;
  period_month: string;
  period_year: number;
  currency: string;
  accounts: TrialBalanceAccount[];
  total_debits: number;
  total_credits: number;
  is_balanced: boolean;
  source: string;
}

export interface ManualJournalWorkingPaperItem {
  id?: number;
  paper_id: string;
  client_id: string;
  journal_id?: string;
  journal_reference?: string;
  title: string;
  adjustment_type: string;
  standard_reference?: string;
  entity_policy_applied?: string;
  period_month: string;
  period_year: number;
  currency: string;
  total_debit: number;
  total_credit: number;
  is_balanced: boolean;
  status: 'DRAFT' | 'SUGGESTED' | 'APPROVED' | 'POSTED_TO_ERP' | 'REJECTED';
  entries_count?: number;
  journal_payload?: {
    journal_entries: Array<{
      account_id: string;
      account_name?: string;
      debit_or_credit: 'debit' | 'credit';
      amount: number;
      description?: string;
    }>;
    notes?: string;
  };
  math_schedules?: Record<string, any>;
  memo_markdown?: string;
  attachment_urls?: string[];
  prepared_by: string;
  approved_by?: string;
  posted_at?: string;
  created_at: string;
  updated_at?: string;
}

export interface AuditClosingResponse {
  status: string;
  client_id: string;
  period: string;
  adjustments_detected: number;
  suggested_adjustments: any[];
  created_working_papers: any[];
}

export async function fetchTrialBalance(
  clientId: string,
  month?: string,
  year?: number
): Promise<TrialBalanceResponse> {
  const qs = new URLSearchParams();
  if (month) qs.set('month', month);
  if (year) qs.set('year', String(year));
  const query = qs.toString() ? `?${qs.toString()}` : '';
  const res = await resilientFetch(`/api/v1/gl/${clientId}/trial-balance${query}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse<TrialBalanceResponse>(res, 'Fetch trial balance');
}

export async function fetchWorkingPapers(
  clientId: string,
  params?: { year?: number; month?: string; status?: string }
): Promise<ManualJournalWorkingPaperItem[]> {
  const qs = new URLSearchParams();
  if (params?.year) qs.set('year', String(params.year));
  if (params?.month) qs.set('month', params.month);
  if (params?.status) qs.set('status', params.status);
  const query = qs.toString() ? `?${qs.toString()}` : '';
  const res = await resilientFetch(`/api/v1/gl/${clientId}/working-papers${query}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse<ManualJournalWorkingPaperItem[]>(res, 'Fetch working papers');
}

export async function fetchWorkingPaperDetail(
  clientId: string,
  paperId: string
): Promise<ManualJournalWorkingPaperItem> {
  const res = await resilientFetch(`/api/v1/gl/${clientId}/working-papers/${paperId}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse<ManualJournalWorkingPaperItem>(res, 'Fetch working paper detail');
}

export async function auditAndSuggestWorkingPapers(
  clientId: string,
  payload: { month: string; year: number; auto_create_working_papers?: boolean; auto_approve?: boolean }
): Promise<AuditClosingResponse> {
  const res = await resilientFetch(`/api/v1/gl/${clientId}/working-papers/audit-and-suggest`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse<AuditClosingResponse>(res, 'Audit GL and suggest journals');
}

export async function createWorkingPaper(
  clientId: string,
  payload: any
): Promise<any> {
  const res = await resilientFetch(`/api/v1/gl/${clientId}/working-papers`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Create manual journal working paper');
}

export async function approveAndPostJournal(
  clientId: string,
  paperId: string
): Promise<{ status: string; message: string; journal: any }> {
  const res = await resilientFetch(`/api/v1/gl/${clientId}/working-papers/${paperId}/approve-and-post`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
  });
  return handleResponse(res, 'Approve and post journal to ERP');
}

// ============================================================================
// Autonomous GL Month-End Close Checklist & Runbook API Functions
// ============================================================================

export async function fetchPeriodCloseChecklist(
  clientId: string,
  month?: string,
  year?: number
): Promise<MonthEndCloseChecklist> {
  const qs = new URLSearchParams();
  if (month) qs.set('month', month);
  if (year) qs.set('year', String(year));
  const query = qs.toString() ? `?${qs.toString()}` : '';
  const res = await resilientFetch(`/api/v1/gl/${clientId}/checklist${query}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse<MonthEndCloseChecklist>(res, 'Fetch month-end close checklist');
}

export async function synthesizeBaselineChecklist(
  clientId: string,
  month?: string,
  year?: number
): Promise<{ status: string; checklist_id: string; total_steps: number; steps: CloseChecklistItem[] }> {
  const qs = new URLSearchParams();
  if (month) qs.set('month', month);
  if (year) qs.set('year', String(year));
  const query = qs.toString() ? `?${qs.toString()}` : '';
  const res = await resilientFetch(`/api/v1/gl/${clientId}/checklist/synthesize-baseline${query}`, {
    method: 'POST',
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Study GL/TB and synthesize checklist');
}

export async function runInterAgentSubledgerTieOut(
  clientId: string,
  month?: string,
  year?: number
): Promise<SubledgerTieOutSummary> {
  const qs = new URLSearchParams();
  if (month) qs.set('month', month);
  if (year) qs.set('year', String(year));
  const query = qs.toString() ? `?${qs.toString()}` : '';
  const res = await resilientFetch(`/api/v1/gl/${clientId}/checklist/subledger-tie-out${query}`, {
    method: 'POST',
    headers: getAuthHeaders(),
  });
  return handleResponse<SubledgerTieOutSummary>(res, 'Run inter-agent subledger tie-outs');
}

export async function runPreFlightScan(
  clientId: string,
  month?: string,
  year?: number
): Promise<PreFlightDiscoverySummary> {
  const qs = new URLSearchParams();
  if (month) qs.set('month', month);
  if (year) qs.set('year', String(year));
  const query = qs.toString() ? `?${qs.toString()}` : '';
  const res = await resilientFetch(`/api/v1/gl/${clientId}/checklist/pre-flight-scan${query}`, {
    method: 'POST',
    headers: getAuthHeaders(),
  });
  return handleResponse<PreFlightDiscoverySummary>(res, 'Run pre-flight coverage and anomaly scan');
}

export async function executeChecklistStep(
  clientId: string,
  stepId: string,
  payload: { checklist_id: string; auto_post?: boolean }
): Promise<{ step: CloseChecklistItem; checklist_status: string; completed_steps: number; total_steps: number; working_paper_id?: string }> {
  const res = await resilientFetch(`/api/v1/gl/${clientId}/checklist/steps/${stepId}/execute`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, `Execute close step ${stepId}`);
}

export async function executeCloseRunbook(
  clientId: string,
  payload: { checklist_id: string; auto_post?: boolean }
): Promise<{
  checklist_id: string;
  period: string;
  status: string;
  completed_steps: number;
  total_steps: number;
  exceptions_count: number;
  post_close_verification?: PostCloseVerificationSummary;
}> {
  const res = await resilientFetch(`/api/v1/gl/${clientId}/checklist/execute-runbook`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Execute full month-end close runbook');
}

export async function verifyPostCloseEquilibrium(
  clientId: string,
  checklistId: string
): Promise<PostCloseVerificationSummary> {
  const qs = new URLSearchParams({ checklist_id: checklistId });
  const res = await resilientFetch(`/api/v1/gl/${clientId}/checklist/post-close-verify?${qs.toString()}`, {
    method: 'POST',
    headers: getAuthHeaders(),
  });
  return handleResponse<PostCloseVerificationSummary>(res, 'Verify post-close equilibrium');
}

export async function dispatchStepInquiry(
  clientId: string,
  stepId: string,
  payload: { checklist_id: string; question_text: string; target_channel?: string }
): Promise<{ inquiry_id: string; step_id: string; channel: string; status: string; message: string }> {
  const res = await resilientFetch(`/api/v1/gl/${clientId}/checklist/steps/${stepId}/inquire`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, `Dispatch inquiry for step ${stepId}`);
}

// ============================================================================
// Financial Reporting (FR) Statement Packs Interfaces & API Functions
// ============================================================================

export interface FinancialStatementReportItem {
  id?: number;
  report_id: string;
  client_id: string;
  report_title: string;
  reporting_framework: string;
  period_type: string;
  period_month?: string;
  period_quarter?: string;
  period_year: number;
  currency: string;
  is_audited: boolean;
  status: 'DRAFT' | 'CONTROLLER_REVIEWED' | 'BOARD_READY' | 'PUBLISHED';
  revenue?: number;
  net_profit?: number;
  total_assets?: number;
  is_balanced?: boolean;
  notes_count?: number;
  income_statement?: Record<string, any>;
  balance_sheet?: Record<string, any>;
  cash_flow_statement?: Record<string, any>;
  equity_statement?: Record<string, any>;
  notes_to_accounts?: Array<{
    note_number: number;
    title: string;
    content: string;
  }>;
  financial_ratios?: Record<string, any>;
  executive_commentary?: string;
  prepared_by: string;
  published_at?: string;
  created_at: string;
}

export async function fetchFinancialReports(
  clientId: string,
  params?: { year?: number; period_type?: string }
): Promise<FinancialStatementReportItem[]> {
  const qs = new URLSearchParams();
  if (params?.year) qs.set('year', String(params.year));
  if (params?.period_type) qs.set('period_type', params.period_type);
  const query = qs.toString() ? `?${qs.toString()}` : '';
  const res = await resilientFetch(`/api/v1/fr/${clientId}/reports${query}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse<FinancialStatementReportItem[]>(res, 'Fetch financial reports');
}

export async function generateFinancialReport(
  clientId: string,
  payload: {
    period_type?: string;
    period_month?: string;
    period_quarter?: string;
    period_year: number;
    reporting_framework?: string;
  }
): Promise<any> {
  const res = await resilientFetch(`/api/v1/fr/${clientId}/reports/generate`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return handleResponse(res, 'Generate financial statement report');
}

export async function fetchFinancialReportDetail(
  clientId: string,
  reportId: string
): Promise<FinancialStatementReportItem> {
  const res = await resilientFetch(`/api/v1/fr/${clientId}/reports/${reportId}`, {
    headers: getAuthHeaders(),
  });
  return handleResponse<FinancialStatementReportItem>(res, 'Fetch financial report detail');
}

export async function fetchAvailableClientAgents(clientId: string): Promise<{
  client_id: string;
  total_available: number;
  available_agents: AvailableStockAgentItem[];
  top_recommended_unsubscribed?: AvailableStockAgentItem[];
}> {
  const res = await resilientFetch(`/api/v1/clients/${clientId}/available-agents`, {
    headers: getAuthHeaders(),
  });
  return handleResponse(res, 'Fetch available client agents');
}

export async function activateStockAgentForClient(
  clientId: string,
  templateId: string,
  payload?: { custom_name?: string; autonomy_level?: string }
): Promise<{
  success: boolean;
  message: string;
  agent: IngestionPipeline;
  agents: IngestionPipeline[];
}> {
  const res = await resilientFetch(`/api/v1/clients/${clientId}/agents/activate-stock/${templateId}`, {
    method: 'POST',
    headers: getAuthHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload || {}),
  });
  return handleResponse(res, 'Activate stock agent for client');
}

export async function deactivateClientAgent(
  clientId: string,
  agentId: string
): Promise<{
  success: boolean;
  message: string;
  agent_id: string;
  is_active: boolean;
  deactivated_at: string;
  billing: {
    billing_cycle: string;
    period_start: string;
    period_end: string;
    total_cycle_days: number;
    remaining_days: number;
    prorated_credit_ghs: number;
  };
  agents: IngestionPipeline[];
}> {
  const res = await resilientFetch(`/api/v1/clients/${encodeURIComponent(clientId)}/agents/${encodeURIComponent(agentId)}/deactivate`, {
    method: 'POST',
    headers: getAuthHeaders(),
  });
  return handleResponse(res, `Deactivate agent ${agentId}`);
}

export async function reactivateClientAgent(
  clientId: string,
  agentId: string
): Promise<{
  success: boolean;
  message: string;
  agent_id: string;
  is_active: boolean;
  agents: IngestionPipeline[];
}> {
  const res = await resilientFetch(`/api/v1/clients/${encodeURIComponent(clientId)}/agents/${encodeURIComponent(agentId)}/reactivate`, {
    method: 'POST',
    headers: getAuthHeaders(),
  });
  return handleResponse(res, `Reactivate agent ${agentId}`);
}













