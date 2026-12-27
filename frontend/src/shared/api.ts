export type ApiResponse<T> = {
  ok: boolean;
  data: T | null;
  error: string | null;
};

export class ApiError extends Error {
  readonly status: number;
  readonly payload: unknown;

  constructor(message: string, status: number, payload: unknown = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.payload = payload;
  }
}

async function readPayload(response: Response): Promise<unknown> {
  try {
    return await response.json();
  } catch {
    return null;
  }
}

/** Normalize caller paths to the single public API prefix. */
function normalizeApiPath(path: string): string {
  const raw = path.trim().replace(/^\/+/, '');
  const resource = raw.startsWith('api/v1/') ? raw.slice('api/v1/'.length) : raw;
  return `/api/v1/${resource}`;
}

function assertApi<T>(response: Response, payload: unknown): ApiResponse<T> {
  const envelope = payload as Partial<ApiResponse<T>> | null;
  if (!response.ok || envelope?.ok !== true) {
    const message = typeof envelope?.error === 'string'
      ? envelope.error
      : `请求失败（${response.status}）`;
    throw new ApiError(message, response.status, payload);
  }
  return envelope as ApiResponse<T>;
}

const REQUEST_TIMEOUT_MS = 30_000;

async function requestApi<T>(path: string, options: RequestInit, signal?: AbortSignal): Promise<ApiResponse<T>> {
  const controller = new AbortController();
  const cancel = () => controller.abort(signal?.reason);
  if (signal?.aborted) cancel();
  else signal?.addEventListener('abort', cancel, { once: true });
  let timedOut = false;
  const timer = window.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, REQUEST_TIMEOUT_MS);
  try {
    const response = await fetch(normalizeApiPath(path), { ...options, signal: controller.signal });
    const payload = await readPayload(response);
    if (controller.signal.aborted) throw controller.signal.reason;
    return assertApi<T>(response, payload);
  } catch (reason) {
    if (timedOut) throw new ApiError(options.method ? '请求超时，请先刷新确认操作结果。' : '请求超时，请检查网络后重试。', 0);
    if (reason instanceof TypeError && !signal?.aborted) {
      throw new ApiError('无法连接服务，请检查网络后重试。', 0);
    }
    throw reason;
  } finally {
    window.clearTimeout(timer);
    signal?.removeEventListener('abort', cancel);
  }
}

export function getApi<T>(path: string, signal?: AbortSignal): Promise<ApiResponse<T>> {
  return requestApi<T>(path, {
    headers: { Accept: 'application/json' },
    credentials: 'same-origin',
  }, signal);
}

function mutate<T>(method: 'POST' | 'PATCH' | 'DELETE', path: string, payload: Record<string, unknown>, csrfToken: string): Promise<ApiResponse<T>> {
  return requestApi<T>(path, {
    method,
    headers: {
      Accept: 'application/json',
      'Content-Type': 'application/json',
      'X-CSRF-Token': csrfToken,
    },
    credentials: 'same-origin',
    body: JSON.stringify({ ...payload, csrf_token: csrfToken }),
  });
}

export function postApi<T>(path: string, payload: Record<string, unknown>, csrfToken: string): Promise<ApiResponse<T>> {
  return mutate<T>('POST', path, payload, csrfToken);
}

export function patchApi<T>(path: string, payload: Record<string, unknown>, csrfToken: string): Promise<ApiResponse<T>> {
  return mutate<T>('PATCH', path, payload, csrfToken);
}

export function deleteApi<T>(path: string, csrfToken: string): Promise<ApiResponse<T>> {
  return mutate<T>('DELETE', path, {}, csrfToken);
}
