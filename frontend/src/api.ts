import type {
  AuthResponse,
  AuthSession,
  ChatHistory,
  ChatThread,
  InsuranceCategory,
  PlanInterrupt,
  PremiumCalculateRequest,
  PremiumCalculateResponse,
  PricingSchemaResponse,
  Product,
} from './types';

export const API_BASE = '/api/v1';

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code?: string,
  ) {
    super(message);
    this.name = 'ApiError';
  }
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
    const detail = typeof error?.detail === 'string' ? error.detail : undefined;
    throw new ApiError(error?.message ?? detail ?? '请求失败，请稍后重试', response.status, error?.code);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return response.json() as Promise<T>;
}

function authorizedRequest<T>(
  path: string,
  accessToken: string,
  init?: RequestInit,
): Promise<T> {
  return request<T>(path, {
    ...init,
    headers: {
      ...init?.headers,
      Authorization: `Bearer ${accessToken}`,
    },
  });
}

function toAuthSession({ access_token, user: { display_name, ...user } }: AuthResponse): AuthSession {
  return { accessToken: access_token, user: { ...user, displayName: display_name } };
}

export async function login(account: string, password: string): Promise<AuthSession> {
  const response = await request<AuthResponse>('/auth/login', {
    method: 'POST',
    body: JSON.stringify({ account, password }),
  });
  return toAuthSession(response);
}

export async function register(username: string, email: string, password: string): Promise<AuthSession> {
  const response = await request<AuthResponse>('/auth/register', {
    method: 'POST',
    body: JSON.stringify({ username, email, password }),
  });
  return toAuthSession(response);
}

export async function logout(): Promise<void> {
  await request<{ ok: boolean }>('/auth/logout', { method: 'POST' });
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

export function getProduct(productId: number | string, signal?: AbortSignal): Promise<Product> {
  return request<Product>(`/products/${encodeURIComponent(String(productId))}`, { signal });
}

export function getProductPricingSchema(
  productId: number | string,
  scenario = 'premium_by_coverage',
  signal?: AbortSignal,
): Promise<PricingSchemaResponse> {
  const query = new URLSearchParams({ scenario });
  return request<PricingSchemaResponse>(
    `/products/${encodeURIComponent(String(productId))}/pricing-schema?${query}`,
    { signal },
  );
}

export function calculatePremium(
  payload: PremiumCalculateRequest,
  accessToken?: string | null,
  signal?: AbortSignal,
): Promise<PremiumCalculateResponse> {
  const init = { method: 'POST', body: JSON.stringify(payload), signal };
  const token = accessToken?.trim();
  return token
    ? authorizedRequest<PremiumCalculateResponse>('/premium/calculate', token, init)
    : request<PremiumCalculateResponse>('/premium/calculate', init);
}

export function markPlanItemInsured(
  accessToken: string,
  planId: string,
  itemId: string,
): Promise<unknown> {
  return authorizedRequest<unknown>(
    `/insurance-plans/${encodeURIComponent(planId)}/items/${encodeURIComponent(itemId)}/insured`,
    accessToken,
    { method: 'PATCH' },
  );
}

export function getInsurancePlan(accessToken: string, planId: string): Promise<unknown> {
  return authorizedRequest<unknown>(
    `/insurance-plans/${encodeURIComponent(planId)}`,
    accessToken,
  );
}

export function listChatThreads(accessToken: string): Promise<ChatThread[]> {
  return authorizedRequest<ChatThread[]>('/chat-threads', accessToken);
}

export function createChatThread(accessToken: string, title = '保险咨询'): Promise<ChatThread> {
  return authorizedRequest<ChatThread>('/chat-threads', accessToken, {
    method: 'POST',
    body: JSON.stringify({ title }),
  });
}

export function getChatHistory(accessToken: string, threadId: string): Promise<ChatHistory> {
  return authorizedRequest<ChatHistory>(`/chat-threads/${threadId}/messages`, accessToken);
}

export function renameChatThread(
  accessToken: string,
  threadId: string,
  title: string,
): Promise<ChatThread> {
  return authorizedRequest<ChatThread>(`/chat-threads/${threadId}`, accessToken, {
    method: 'PATCH',
    body: JSON.stringify({ title }),
  });
}

export async function deleteChatThread(accessToken: string, threadId: string): Promise<void> {
  await authorizedRequest<void>(`/chat-threads/${threadId}`, accessToken, {
    method: 'DELETE',
  });
}

export async function streamChat(
  accessToken: string,
  threadId: string,
  input: { message?: string; decision?: Record<string, unknown> },
  handlers: {
    onMessage: (chunk: string) => void;
    onAdditionalInfo?: (info: unknown) => void;
    onInterrupt?: (interrupt: PlanInterrupt) => void;
  },
): Promise<void> {
  const response = await fetch(`${API_BASE}/chat`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${accessToken}`,
    },
    body: JSON.stringify({ thread_id: threadId, ...input }),
  });
  if (!response.ok || !response.body) {
    const error = await response.json().catch(() => null);
    throw new ApiError(error?.detail ?? error?.message ?? '消息发送失败，请稍后重试', response.status);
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
  if (event === 'error') {
    const parsed = parseJsonLike(data) as { message?: string } | null;
    throw new ApiError(parsed?.message ?? (data || '对话生成失败，请稍后重试'), 500);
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
