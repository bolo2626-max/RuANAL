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
    super('Ответ относится к уже закрытому просмотру.');
    this.name = 'StaleResponseError';
  }
}

export const isDiscarded = (error) => error?.name === 'StaleResponseError' || error?.name === 'AbortError';

function errorMessage(payload, status) {
  const detail = payload?.detail;
  if (typeof detail === 'string') return detail;
  if (typeof detail?.message === 'string') return detail.message;
  if (Array.isArray(detail)) return detail.map((entry) => entry.msg).filter(Boolean).join('. ');
  return ({
    401: 'Сессия завершилась. Войдите снова.',
    403: 'Для этого действия нет доступа.',
    404: 'Материал не найден или недоступен.',
    409: 'Версия изменилась. Обновите данные перед продолжением.',
    410: 'Карточка отозвана редакцией.',
    422: 'Проверьте заполнение полей.',
  })[status] || `Сервер не выполнил запрос (${status}).`;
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
      catch { throw new ApiError('Сервер вернул неожиданный ответ.', response.status); }
    }
    if (!response.ok) throw new ApiError(errorMessage(payload, response.status), response.status, payload?.detail);
    return payload;
  } catch (error) {
    if (timedOut) throw new ApiError('Сервер не ответил вовремя. Просмотр нужно проверить заново.', 0, { code: 'timeout' });
    if (error?.name === 'AbortError' || error instanceof ApiError) throw error;
    throw new ApiError('Не удалось связаться с сервером. Проверьте подключение.', 0, { code: 'network' });
  } finally {
    window.clearTimeout(timeout);
    signal?.removeEventListener('abort', forwardAbort);
  }
}
