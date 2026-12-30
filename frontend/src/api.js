export const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/+$/, '');

export class ApiError extends Error {
  constructor(message, status = 0, detail = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

export class StaleResponseError extends Error {
  constructor() {
    super('Відповідь належить до вже закритого перегляду.');
    this.name = 'StaleResponseError';
  }
}

export const isDiscarded = (error) => error?.name === 'StaleResponseError' || error?.name === 'AbortError';

function errorMessage(payload, status) {
  const detail = payload?.detail;
  if (typeof detail === 'string') return detail;
  if (typeof detail?.message === 'string') return detail.message;
  if (Array.isArray(detail)) return 'Перевірте заповнені поля.';
  return ({
    401: 'Сесію завершено. Увійдіть знову.',
    403: 'Немає доступу до цієї дії.',
    404: 'Матеріал не знайдено або він недоступний.',
    409: 'Версія змінилася. Оновіть дані, щоб продовжити.',
    410: 'Редакція відкликала картку.',
    422: 'Перевірте заповнені поля.',
  })[status] || `Сервер не виконав запит (${status}).`;
}

/** One transport for public and authenticated requests. No response persistence. */
export async function requestJson(path, { method = 'GET', body, csrf, signal, timeoutMs = 5000 } = {}) {
  const controller = new AbortController();
  let timedOut = false;
  const forwardAbort = () => controller.abort();
  if (signal?.aborted) controller.abort();
  signal?.addEventListener('abort', forwardAbort, { once: true });
  const timeout = window.setTimeout(() => { timedOut = true; controller.abort(); }, timeoutMs);
  try {
    const headers = { Accept: 'application/json' };
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    if (csrf && !['GET', 'HEAD'].includes(method)) headers['X-CSRF-Token'] = csrf;
    const response = await fetch(`${API_BASE_URL}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: 'include',
      cache: 'no-store',
      redirect: 'error',
      signal: controller.signal,
    });
    let payload = null;
    const text = await response.text();
    if (text) {
      try { payload = JSON.parse(text); }
      catch { throw new ApiError('Сервер повернув неочікувану відповідь.', response.status); }
    }
    if (!response.ok) throw new ApiError(errorMessage(payload, response.status), response.status, payload?.detail);
    return payload;
  } catch (error) {
    if (timedOut) throw new ApiError('Сервер не відповів вчасно. Перевірте доступ знову.', 0, { code: 'timeout' });
    if (error?.name === 'AbortError' || error instanceof ApiError) throw error;
    throw new ApiError('Не вдалося зв’язатися із сервером. Перевірте з’єднання.', 0, { code: 'network' });
  } finally {
    window.clearTimeout(timeout);
    signal?.removeEventListener('abort', forwardAbort);
  }
}
