import { clearSession, getAccessToken, saveSession } from './auth';
import type {
  AuthSession,
  ChatHistory,
  ChatThread,
  ClaimGuideResponse,
  ClaimListResponse,
  ClaimRecord,
  InsuranceCategory,
  PlanInterrupt,
  PolicyListResponse,
  PolicyRecord,
  Product,
} from './types';

export const API_BASE = '/api/v1';

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

interface BackendAuthResponse {
  access_token: string;
  token_type: string;
  user: {
    id: number;
    username: string;
    email: string;
    display_name?: string | null;
    displayName?: string | null;
  };
}

function toAuthSession(data: BackendAuthResponse): AuthSession {
  return {
    accessToken: data.access_token,
    user: {
      id: data.user.id,
      username: data.user.username,
      email: data.user.email,
      displayName: data.user.display_name ?? data.user.displayName ?? data.user.username,
    },
  };
}

function extractErrorMessage(error: unknown, fallback: string): string {
  if (!error || typeof error !== 'object') return fallback;
  const record = error as { message?: unknown; detail?: unknown };
  if (typeof record.message === 'string' && record.message.trim()) {
    return record.message;
  }
  if (typeof record.detail === 'string' && record.detail.trim()) {
    return record.detail;
  }
  if (Array.isArray(record.detail) && record.detail.length > 0) {
    const first = record.detail[0] as { msg?: unknown } | undefined;
    if (typeof first?.msg === 'string' && first.msg.trim()) {
      return first.msg;
    }
  }
  return fallback;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
      ...init?.headers,
    },
  });
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new ApiError(extractErrorMessage(error, '请求失败，请稍后重试'), response.status);
  }
  return response.json() as Promise<T>;
}

let refreshInFlight: Promise<AuthSession | null> | null = null;

export async function refreshSession(): Promise<AuthSession | null> {
  if (!refreshInFlight) {
    refreshInFlight = (async () => {
      try {
        const response = await fetch(`${API_BASE}/auth/refresh`, {
          method: 'POST',
          credentials: 'include',
        });
        if (!response.ok) {
          clearSession();
          return null;
        }
        const data = (await response.json()) as BackendAuthResponse;
        const nextSession = toAuthSession(data);
        saveSession(nextSession);
        return nextSession;
      } catch {
        return null;
      } finally {
        refreshInFlight = null;
      }
    })();
  }
  return refreshInFlight;
}

export async function login(payload: {
  username: string;
  password: string;
}): Promise<AuthSession> {
  const data = await request<BackendAuthResponse>('/auth/login', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  return toAuthSession(data);
}

export async function register(payload: {
  username: string;
  email: string;
  password: string;
}): Promise<AuthSession> {
  const data = await request<BackendAuthResponse>('/auth/register', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  return toAuthSession(data);
}

export async function logoutRequest(): Promise<void> {
  const token = getAccessToken();
  await fetch(`${API_BASE}/auth/logout`, {
    method: 'POST',
    credentials: 'include',
    headers: token ? { Authorization: `Bearer ${token}` } : undefined,
  });
}

async function fetchWithAuth(path: string, init?: RequestInit): Promise<Response> {
  const buildHeaders = (token: string | null): HeadersInit => ({
    'Content-Type': 'application/json',
    ...init?.headers,
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
  });

  const firstResponse = await fetch(`${API_BASE}${path}`, {
    ...init,
    credentials: 'include',
    headers: buildHeaders(getAccessToken()),
  });

  if (firstResponse.status !== 401) {
    return firstResponse;
  }

  const refreshed = await refreshSession();
  if (!refreshed) {
    return firstResponse;
  }

  return fetch(`${API_BASE}${path}`, {
    ...init,
    credentials: 'include',
    headers: buildHeaders(refreshed.accessToken),
  });
}

async function authorizedBusinessRequest<T>(
  path: string,
  _userId: number,
  init?: RequestInit,
): Promise<T> {
  const response = await fetchWithAuth(path, init);
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new ApiError(extractErrorMessage(error, '请求失败，请稍后重试'), response.status);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return response.json() as Promise<T>;
}

async function agentRequest<T>(
  path: string,
  _userId: number,
  init?: RequestInit,
): Promise<T> {
  const response = await fetchWithAuth(path, init);
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new ApiError(extractErrorMessage(error, '请求失败，请稍后重试'), response.status);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return response.json() as Promise<T>;
}

export function listProducts(
  category: InsuranceCategory | 'all',
  signal?: AbortSignal,
): Promise<Product[]> {
  const params = new URLSearchParams();
  if (category !== 'all') {
    params.set('category', category);
  }
  const query = params.toString();
  return request<Product[]>(`/products${query ? `?${query}` : ''}`, { signal });
}

export function markPlanItemInsured(
  userId: number,
  planId: string,
  itemId: string,
): Promise<unknown> {
  return authorizedBusinessRequest<unknown>(
    `/insurance-plans/${encodeURIComponent(planId)}/items/${encodeURIComponent(itemId)}/insured`,
    userId,
    { method: 'PATCH' },
  );
}

export function getInsurancePlan(userId: number, planId: string): Promise<unknown> {
  return authorizedBusinessRequest<unknown>(
    `/insurance-plans/${encodeURIComponent(planId)}`,
    userId,
  );
}

export function listPolicies(status = 'active'): Promise<PolicyListResponse> {
  const params = new URLSearchParams({ status });
  return authorizedBusinessRequest<PolicyListResponse>(`/policies?${params.toString()}`, 0);
}

export function getPolicy(policyId: string): Promise<PolicyRecord> {
  return authorizedBusinessRequest<PolicyRecord>(
    `/policies/${encodeURIComponent(policyId)}`,
    0,
  );
}

export function listClaims(options?: {
  policyId?: string;
  status?: string;
}): Promise<ClaimListResponse> {
  const params = new URLSearchParams();
  if (options?.policyId) params.set('policy_id', options.policyId);
  if (options?.status && options.status !== 'all') params.set('status', options.status);
  const query = params.toString();
  return authorizedBusinessRequest<ClaimListResponse>(
    `/claims${query ? `?${query}` : ''}`,
    0,
  );
}

export function getClaim(claimId: string): Promise<ClaimRecord> {
  return authorizedBusinessRequest<ClaimRecord>(
    `/claims/${encodeURIComponent(claimId)}`,
    0,
  );
}

export function getClaimGuide(policyId: string): Promise<ClaimGuideResponse> {
  return authorizedBusinessRequest<ClaimGuideResponse>(
    `/claim-guides/${encodeURIComponent(policyId)}`,
    0,
  );
}

export function listChatThreads(userId: number): Promise<ChatThread[]> {
  return agentRequest<ChatThread[]>('/chat-threads', userId);
}

export function createChatThread(userId: number, title = '保险咨询'): Promise<ChatThread> {
  return agentRequest<ChatThread>('/chat-threads', userId, {
    method: 'POST',
    body: JSON.stringify({ title }),
  });
}

export function getChatHistory(userId: number, threadId: string): Promise<ChatHistory> {
  return agentRequest<ChatHistory>(`/chat-threads/${threadId}/messages`, userId);
}

export function renameChatThread(
  userId: number,
  threadId: string,
  title: string,
): Promise<ChatThread> {
  return agentRequest<ChatThread>(`/chat-threads/${threadId}`, userId, {
    method: 'PATCH',
    body: JSON.stringify({ title }),
  });
}

export async function deleteChatThread(userId: number, threadId: string): Promise<void> {
  await agentRequest<void>(`/chat-threads/${threadId}`, userId, {
    method: 'DELETE',
  });
}

export async function streamChat(
  _userId: number,
  threadId: string,
  input: { message?: string; decision?: Record<string, unknown> },
  handlers: {
    onMessage: (chunk: string) => void;
    onAdditionalInfo?: (info: unknown) => void;
    onInterrupt?: (interrupt: PlanInterrupt) => void;
  },
): Promise<void> {
  const response = await fetchWithAuth('/chat', {
    method: 'POST',
    body: JSON.stringify({ thread_id: threadId, ...input }),
  });
  if (!response.ok || !response.body) {
    const error = await response.json().catch(() => null);
    throw new ApiError(extractErrorMessage(error, '消息发送失败，请稍后重试'), response.status);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split(/\r?\n\r?\n/);
    buffer = parts.pop() ?? '';
    parts.forEach((eventText) => handleSseEvent(eventText, handlers));
  }
  if (buffer.trim()) {
    handleSseEvent(buffer, handlers);
  }
}

function handleSseEvent(
  eventText: string,
  handlers: {
    onMessage: (chunk: string) => void;
    onAdditionalInfo?: (info: unknown) => void;
    onInterrupt?: (interrupt: PlanInterrupt) => void;
  },
) {
  const lines = eventText.split(/\r?\n/);
  const event = lines.find((line) => line.startsWith('event:'))?.slice(6).trim();
  const data = lines
    .filter((line) => line.startsWith('data:'))
    .map((line) => line.slice(5).trimStart())
    .join('\n');
  if (!data) return;
  if (event === 'message') {
    handlers.onMessage(parseSseMessage(data));
    return;
  }
  if (event === 'interrupt') {
    const interrupt = parseInterrupt(data);
    if (interrupt) handlers.onInterrupt?.(interrupt);
    return;
  }
  if (event === 'additional_info') {
    handlers.onAdditionalInfo?.(parseJsonLike(data) ?? data);
  }
}

function parseSseMessage(data: string): string {
  try {
    const value = JSON.parse(data) as unknown;
    return typeof value === 'string' ? value : JSON.stringify(value);
  } catch {
    return data;
  }
}

function parseInterrupt(data: string): PlanInterrupt | null {
  const parsed = parseJsonLike(data);
  const value = Array.isArray(parsed) ? parsed[0] : parsed;
  if (!value || typeof value !== 'object') return null;
  const candidate = value as Partial<PlanInterrupt>;
  if (!('plan' in candidate) || typeof candidate.confirm_info !== 'string') return null;
  return {
    plan: candidate.plan,
    confirm_info: candidate.confirm_info,
    action: Array.isArray(candidate.action)
      ? candidate.action.filter((item): item is 'approve' | 'reject' =>
          item === 'approve' || item === 'reject',
        )
      : ['approve', 'reject'],
  };
}

function parseJsonLike(data: string): unknown {
  try {
    return JSON.parse(data);
  } catch {
    return null;
  }
}
