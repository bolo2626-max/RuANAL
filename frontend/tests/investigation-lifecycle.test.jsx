/** New case/article routes in the actual App. These are DOM/privacy tests,
 * not claims about physical devices, browser caches, bfcache or OS traces. */
import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import App from '../src/App.jsx';

const CASE_TITLE = 'Учебный эпизод у остановки';
const ARTICLE_TITLE = 'Учебный разбор утверждения о цели';
const BODY = 'ARTICLE_PRIVATE_BODY_FROM_APPROVED_SNAPSHOT';
const response = (data, status = 200) => { const body = JSON.stringify(data); return { status, ok: status >= 200 && status < 300, text: async () => body }; };
const deferred = () => { let resolve; const promise = new Promise((accept) => { resolve = accept; }); return { promise, resolve }; };

function caseFixture() {
  return {
    id: 'case_demo', revision: 3, title: CASE_TITLE, summary: 'Это вымышленный эпизод для проверки интерфейса.',
    origin_stream: 'ua', location: 'Вымышленная остановка', event_at: null,
    context_limitations: 'Настоящий видеоролик не предоставлен.', unknowns: 'Личность и сторона атаки не установлены.',
    delivery_class: 'PERSONAL_SUMMARY', synthetic: true, approved_at: '2026-12-07T10:00:00Z', published_at: '2026-12-07T10:01:00Z',
    publication_count: 2, chain_count: 1,
    claims: [{
      id: 'cc_demo', text: 'Объект был военным.', verdict: 'unsupported',
      explanation: 'В учебной выборке оснований этого утверждения не найдено.',
      limitations: 'Проверены только включённые сообщения.', next_step: 'Проверить назначение объекта.',
      attributions: [{ source_name: 'Учебный RU', stream: 'ru', published_at: '2026-12-07T09:00:00Z', chain_id: 'chain_demo', reporting_role: 'assertion', material_relation: 'about_event' }, { source_name: 'Учебный UA', stream: 'ua', published_at: '2026-12-07T09:10:00Z', chain_id: 'chain_demo', reporting_role: 'citation', material_relation: 'about_event' }],
      evidence_summaries: [{ id: 'ev_demo', summary: 'Доступно только описание учебного видео.', limitations: 'Описание не подтверждает назначение объекта.', relation: 'inconclusive', material_relation: 'about_event', source_name: 'Учебный UA', stream: 'ua', published_at: '2026-12-07T09:10:00Z', locator: 'Учебное описание', checks: {} }],
    }], timeline: [],
  };
}

function articleFixture() {
  return {
    id: 'article_demo', title: ARTICLE_TITLE, case_id: 'case_demo', source_revision: 3, current_case_revision: 3,
    working_version: 1, revision: 1, review_status: 'draft', basis_status: 'current', owner: 'journalist',
    updated_at: '2026-12-07T11:00:00Z', synthetic: true, variant_of: null, approved_version: null, effective_approved: false,
    document: { title: ARTICLE_TITLE, title_basis: ['cc_demo'], lead: 'Учебный лид с ограниченным выводом.', lead_basis: ['cc_demo'], blocks: [{ id: 'block_demo', heading: 'Что проверено', text: BODY, basis_claim_ids: ['cc_demo'] }] },
    reviews: { title: { status: 'needs_review', note: '' }, lead: { status: 'needs_review', note: '' }, block_demo: { status: 'needs_review', note: '' } },
    source_snapshot: caseFixture(), history: [], generator_status: { mode: 'test_template', live_model_connected: false, message: 'Учебный составитель. Языковая модель не подключена.' },
  };
}

function lease(revision, caseRevision) {
  return { revision, ...(caseRevision != null ? { case_revision: caseRevision } : {}), server_time: new Date().toISOString(), expires_at: new Date(Date.now() + 60_000).toISOString(), expires_in: 60, renew_after: 20 };
}

function mockServer() {
  const server = { role: 'journalist', case: caseFixture(), article: articleFixture(), articles: [articleFixture()], requests: [], unexpected: [], pendingArticle: null, pendingArticleList: null, pendingSave: null, pendingLease: null, failLease: false, rejectSave: false };
  server.fetch = vi.fn(async (url, options = {}) => {
    let path = new URL(String(url), 'http://fixture.local').pathname;
    const method = options.method || 'GET';
    const body = options.body ? JSON.parse(options.body) : undefined;
    server.requests.push({ path, method, body, signal: options.signal });
    if (path === '/api/config') return response({ casework_enabled: true, demo_mode: true, lease_seconds: 60, renew_seconds: 20, check_timeout_seconds: 5 });
    if (path === '/api/session') return response({ user: { username: server.role, role: server.role }, csrf_token: 'fixture-csrf', demo_mode: true });
    if (path === '/api/editor/ai/status') return response({ mode: 'disabled', available: false, live_model_connected: false });
    if (path === '/api/editor/casework/collector/status') return response({ enabled: false, available: false, live_verified: false });
    if (path === '/api/editor/casework/feed') return response({ items: [], synthetic: true });
    if (path.startsWith('/api/editor/articles')) path = path.replace('/api/editor/articles', '/api/journalist/articles');
    if (path === '/api/journalist/articles/article_demo/review' && method === 'POST') {
      server.article = { ...server.article, working_version: server.article.working_version + 1, revision: server.article.revision + 1, review_note: body.note, reviews: Object.fromEntries(body.reviews.map((review) => [review.section_id, { status: review.status, note: review.note }])) };
      server.articles = [server.article];
      return response({ article: server.article, lease: lease(server.article.working_version, server.article.current_case_revision) });
    }
    if (path === '/api/journalist/cases' && method === 'GET') return response({ items: [server.case], synthetic: true });
    if (path === '/api/journalist/cases/case_demo' && method === 'GET') return response({ case: server.case, lease: lease(server.case.revision) });
    if (path === '/api/journalist/cases/case_demo/lease') return response({ lease: lease(server.case.revision) });
    if (path === '/api/journalist/articles' && method === 'GET') return server.pendingArticleList ? server.pendingArticleList.promise : response({ items: server.articles, generator_status: server.article.generator_status });
    if (path === '/api/journalist/articles' && method === 'POST') return response({ article: server.article, lease: lease(server.article.working_version, server.article.current_case_revision) });
    if (path === '/api/journalist/articles/article_demo' && method === 'GET') {
      if (server.pendingArticle) return server.pendingArticle.promise;
      return response({ article: server.article, lease: lease(server.article.working_version, server.article.current_case_revision) });
    }
    if (path === '/api/journalist/articles/article_demo' && method === 'PUT') {
      if (server.rejectSave) return response({ detail: { message: 'Учебная ошибка сохранения.' } }, 422);
      server.article = { ...server.article, working_version: server.article.working_version + 1, revision: server.article.revision + 1, title: body.title, document: { title: body.title, title_basis: body.title_basis, lead: body.lead, lead_basis: body.lead_basis, blocks: body.blocks } };
      server.articles = [server.article];
      if (server.pendingSave) return server.pendingSave.promise;
      return response({ article: server.article, lease: lease(server.article.working_version, server.article.current_case_revision) });
    }
    if (path === '/api/journalist/articles/article_demo/lease') return server.pendingLease ? server.pendingLease.promise : server.failLease ? response({ detail: { message: 'Основание обновлено.' } }, 409) : response({ lease: lease(server.article.working_version, server.article.current_case_revision) });
    server.unexpected.push(`${method} ${path}`); throw new Error('Unexpected mocked route');
  });
  return server;
}

let host, root, server, online, visibility, undo;
function property(object, name, descriptor) { const previous = Object.getOwnPropertyDescriptor(object, name); Object.defineProperty(object, name, { configurable: true, ...descriptor }); undo.push(() => previous ? Object.defineProperty(object, name, previous) : delete object[name]); }
function button(text) { const result = [...host.querySelectorAll('button')].find((entry) => entry.textContent.trim() === text); expect(result, `Button ${text}`).toBeTruthy(); return result; }
async function settle() { await act(async () => { await Promise.resolve(); }); }
async function click(element) { await act(async () => { element.click(); }); await settle(); }
async function mount() { await act(async () => { root.render(<App />); }); await settle(); }
async function openArticle() { await mount(); await click(button('Мои материалы')); await click(button('Открыть материал')); expect(host.querySelector('.article-editor')).not.toBeNull(); expect(host.textContent).toContain(BODY); }
async function editTitle(text = 'Ручная правка заголовка') {
  const input = [...host.querySelectorAll('input')].find((entry) => entry.value === ARTICLE_TITLE);
  const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
  await act(async () => { setter.call(input, text); input.dispatchEvent(new Event('input', { bubbles: true })); });
  return input;
}
function closed() { expect(host.querySelector('[data-protected]')).toBeNull(); expect(host.textContent).not.toContain(BODY); expect(document.documentElement.dataset.privacyLocked).toBe('true'); }

beforeEach(() => {
  online = true; visibility = 'visible'; undo = [];
  property(window.navigator, 'onLine', { get: () => online });
  property(document, 'visibilityState', { get: () => visibility });
  property(window, 'requestAnimationFrame', { value: (callback) => { callback(performance.now()); return 0; } });
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  host = document.createElement('div'); document.body.replaceChildren(host); root = createRoot(host);
  document.documentElement.removeAttribute('data-privacy-locked'); server = mockServer(); vi.stubGlobal('fetch', server.fetch);
});

afterEach(async () => {
  await act(async () => root.unmount()); host.remove(); undo.reverse().forEach((restore) => restore());
  vi.useRealTimers(); vi.unstubAllGlobals(); document.documentElement.removeAttribute('data-privacy-locked');
  expect(server.unexpected).toEqual([]);
});

describe('casework and article privacy lifecycle', () => {
  it('creates a separate editable article from the selected published case and preserves attribution roles', async () => {
    await mount();
    await click([...host.querySelectorAll('button')].find((entry) => entry.textContent.includes(CASE_TITLE)));
    const claim = host.querySelector('.case-claim');
    expect(claim.textContent).toContain('Учебный RU'); expect(claim.textContent).toContain('Учебный UA');
    expect(claim.textContent).toContain('Цитирует для проверки');
    expect(claim.querySelector('[role="tab"]')).toBeNull();
    await click(button('Подготовить черновик материала'));
    expect(host.querySelector('.article-editor')).not.toBeNull();
    expect(host.textContent).toContain('Языковая модель не подключена');
    const create = server.requests.find((entry) => entry.path === '/api/journalist/articles' && entry.method === 'POST');
    expect(Object.keys(create.body).sort()).toEqual(['case_id', 'case_revision', 'idempotency_key']);
    expect(create.body.case_revision).toBe(3);
    expect(server.requests.some((entry) => entry.path.includes('/editor/'))).toBe(false);
  });

  it('removes article text and its source snapshot immediately on offline', async () => {
    await openArticle();
    await act(async () => { online = false; window.dispatchEvent(new Event('offline')); });
    closed(); expect(host.querySelector('h1')?.textContent).toBe('Нет соединения');
    expect(host.textContent).not.toContain('В учебной выборке оснований');
  });

  it('does not resurrect a pending article after a refreshed list removes it', async () => {
    server.pendingArticle = deferred(); await mount(); await click(button('Мои материалы')); await click(button('Открыть материал'));
    const request = server.requests.find((entry) => entry.path === '/api/journalist/articles/article_demo');
    server.articles = []; await click(button('Обновить список')); closed(); expect(request.signal.aborted).toBe(true);
    await act(async () => { server.pendingArticle.resolve(response({ article: server.article, lease: lease(1, 3) })); });
    await settle(); closed();
  });

  it('closes the old text when its case revision changes even if the article revision is unchanged', async () => {
    await openArticle();
    server.articles = [{ ...server.article, current_case_revision: 5, basis_status: 'recheck_required' }];
    await click(button('Обновить список')); closed();
    expect(host.querySelector('h1')?.textContent).toBe('Опубликована новая версия');
  });

  it('renews the article with both revisions and closes it on an explicit dependency denial', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date', 'performance'] }); await openArticle(); server.failLease = true;
    await act(async () => { await vi.advanceTimersByTimeAsync(20_010); });
    const request = server.requests.find((entry) => entry.path === '/api/journalist/articles/article_demo/lease');
    expect(request.body).toEqual({ revision: 1, case_revision: 3 }); closed();
  });

  it('keeps unsaved author text on a rejected save and requires an explicit discard before navigation', async () => {
    await openArticle();
    const input = await editTitle();
    expect(button('Утверждённые разборы').disabled).toBe(true);
    server.rejectSave = true; await click(button('Сохранить текст'));
    expect(host.textContent).toContain('Учебная ошибка сохранения'); expect(input.value).toBe('Ручная правка заголовка');
    await click(button('Отменить несохранённые правки'));
    expect(input.value).toBe(ARTICLE_TITLE); expect(button('Утверждённые разборы').disabled).toBe(false);
  });

  it('settles an own save before adopting an in-flight list observing its new revision', async () => {
    await openArticle();
    server.pendingArticleList = deferred(); await click(button('Обновить список'));
    server.pendingSave = deferred(); const input = await editTitle(); await click(button('Сохранить текст'));
    expect(server.article.working_version).toBe(2);
    const list = server.pendingArticleList; server.pendingArticleList = null;
    await act(async () => { list.resolve(response({ items: server.articles })); }); await settle();
    expect(host.querySelector('.article-editor')).not.toBeNull(); expect(input.value).toBe('Ручная правка заголовка');
    await act(async () => { server.pendingSave.resolve(response({ article: server.article, lease: lease(2, 3) })); }); await settle();
    expect(host.querySelector('.article-editor')).not.toBeNull(); expect(host.textContent).toContain('Версия текста 2');
    expect([...host.querySelectorAll('input')].some((entry) => entry.value === 'Ручная правка заголовка')).toBe(true);
  });

  it('defers an in-flight old lease 409 during an own save, then obtains the saved version', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date', 'performance'] }); await openArticle();
    server.pendingLease = deferred(); await act(async () => { await vi.advanceTimersByTimeAsync(20_001); });
    server.pendingSave = deferred(); await editTitle(); await click(button('Сохранить текст'));
    const oldLease = server.pendingLease; server.pendingLease = null;
    await act(async () => { oldLease.resolve(response({ detail: { code: 'article_view_changed', message: 'Версия изменилась.' } }, 409)); }); await settle();
    expect(host.querySelector('.article-editor')).not.toBeNull();
    await act(async () => { server.pendingSave.resolve(response({ article: server.article, lease: lease(2, 3) })); }); await settle();
    expect(host.querySelector('.article-editor')).not.toBeNull(); expect(host.textContent).toContain('Версия текста 2');
  });

  it('still closes on withdrawal while an own-save response is pending', async () => {
    await openArticle(); server.pendingArticleList = deferred(); await click(button('Обновить список'));
    server.pendingSave = deferred(); await editTitle(); await click(button('Сохранить текст'));
    await act(async () => { server.pendingArticleList.resolve(response({ items: [] })); }); await settle(); closed();
    await act(async () => { server.pendingSave.resolve(response({ article: server.article, lease: lease(2, 3) })); }); await settle(); closed();
  });

  it('retains the original absolute content expiry while an own save is unresolved', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date', 'performance'] }); await openArticle();
    server.pendingSave = deferred(); await editTitle(); await click(button('Сохранить текст'));
    await act(async () => { await vi.advanceTimersByTimeAsync(60_001); }); closed();
    await act(async () => { server.pendingSave.resolve(response({ article: server.article, lease: lease(2, 3) })); }); await settle(); closed();
  });

  it('saves an editor comment on its own and preserves or clears its explicit baseline safely', async () => {
    server.role = 'editor';
    server.article.review_status = 'in_review';
    server.article.review_note = 'Ранее сохранённый общий комментарий.';
    server.article.reviews = Object.fromEntries(Object.keys(server.article.reviews).map((id) => [id, { status: 'reviewed', note: 'Формулировка сверена.' }]));
    server.articles = [server.article];
    await mount(); await click(button('3Материал')); await click(button('Открыть материал'));
    const textarea = (caption) => [...host.querySelectorAll('label')].find((label) => label.firstChild?.textContent === caption)?.querySelector('textarea');
    async function fillNote(element, value) { const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set; await act(async () => { setter.call(element, value); element.dispatchEvent(new Event('input', { bubbles: true })); }); }
    expect(textarea('Комментарий к материалу').value).toBe('Ранее сохранённый общий комментарий.');
    await fillNote(textarea('Обоснование редакционной проверки'), 'Уточнена проверка заголовка.');
    await click(button('Сохранить проверку разделов'));
    expect(server.article.review_note).toBe('Ранее сохранённый общий комментарий.');
    await fillNote(textarea('Комментарий к материалу'), 'Только новый общий комментарий.');
    expect(button('Сохранить проверку разделов').disabled).toBe(false);
    expect(button('Утвердить версию материала').disabled).toBe(true);
    expect(button('3Материал').disabled).toBe(true);
    expect(button('Подготовить отдельный вариант').disabled).toBe(true);
    expect([...host.querySelectorAll('input')].find((input) => input.value === ARTICLE_TITLE).disabled).toBe(true);
    await click(button('Отменить несохранённые правки'));
    expect(textarea('Комментарий к материалу').value).toBe('Ранее сохранённый общий комментарий.');
    expect(button('Утвердить версию материала').disabled).toBe(false);
    await fillNote(textarea('Комментарий к материалу'), 'Только новый общий комментарий.');
    await click(button('Сохранить проверку разделов'));
    expect(server.article.review_note).toBe('Только новый общий комментарий.');
    expect(button('3Материал').disabled).toBe(false);
    expect(button('Утвердить версию материала').disabled).toBe(false);
    await fillNote(textarea('Комментарий к материалу'), '');
    expect(button('Сохранить проверку разделов').disabled).toBe(false);
    await click(button('Сохранить проверку разделов'));
    expect(server.article.review_note).toBe('');
    const saves = server.requests.filter((request) => request.path === '/api/editor/articles/article_demo/review');
    expect(saves.map((request) => request.body.note)).toEqual(['Ранее сохранённый общий комментарий.', 'Только новый общий комментарий.', '']);
  });

});
