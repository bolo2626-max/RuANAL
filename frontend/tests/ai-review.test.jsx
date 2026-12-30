/** Editor assistant integration in the actual App. DOM assertions cover choices,
 * async transitions and private-response disposal; actual device checks are separate. */
import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import App from '../src/App.jsx';

const response = (data, status = 200) => ({ status, ok: status >= 200 && status < 300, text: async () => JSON.stringify(data) });
const deferred = () => { let resolve; const promise = new Promise((accept) => { resolve = accept; }); return { promise, resolve }; };
const SOURCE_TEXT = 'PRIVATE_EXACT_UA_FRAGMENT';
const makeMessages = () => [
  { id: 'm_ua', stream: 'ua', source_name: 'Учебный UA', published_at: '2026-12-07T08:00:00Z', raw_text: SOURCE_TEXT, claims: [{ id: 'sc_ua', text: 'Учебное описание записи.' }], synthetic: true },
  { id: 'm_ru', stream: 'ru', source_name: 'Учебный RU', published_at: '2026-12-07T08:10:00Z', raw_text: 'PRIVATE_EXACT_RU_FRAGMENT', claims: [{ id: 'sc_ru', text: 'Объект был военным.' }], synthetic: true },
  { id: 'm_other', stream: 'ru', source_name: 'Другой эпизод', published_at: '2026-12-07T08:20:00Z', raw_text: 'Описание другого эпизода.', claims: [{ id: 'sc_other', text: 'Иное место и время.' }], synthetic: true },
];
function caseFixture(messages) {
  return { id: 'case_demo', title: 'Проверка учебного сообщения', origin_stream: 'ua', working_version: 1, draft_status: 'draft', approved_version: null, published_version: null, publication_status: 'unpublished', related_cases: [], history: [], messages,
    links: messages.map((message, index) => ({ id: `link_${index}`, message_id: message.id, kind: index === 2 ? 'reused_media' : 'about_event', status: 'pending', signals: [], reason: '' })),
    draft: { title: 'Проверка учебного сообщения', summary: '', location: '', event_at: null, unknowns: '', context_limitations: '', delivery_class: 'PERSONAL_SUMMARY', claims: [], evidence: [] },
  };
}
function planFixture(messages) {
  return { title: 'Учебный эпизод: что подтверждено', summary: 'Предлагается проверить утверждение о характере объекта.', unknowns: 'Время и статус человека не установлены.', limitations: 'Есть описание, но нет видеофайла.',
    candidates: messages.map((message, index) => ({ message_id: message.id, kind: index === 2 ? 'reused_media' : 'about_event', relevance: 'high', reason: index === 2 ? 'Повторное медиа при другом контексте.' : 'Общая отсылка к описываемому эпизоду.', signals: ['same_media'], existing_status: 'pending', existing_kind: index === 2 ? 'reused_media' : 'about_event', batch_eligible: index !== 2, quotes: [{ message_id: message.id, start: 0, end: message.raw_text.length, text: message.raw_text }] })),
    claims: [{ id: 'ap_claim', text: 'Объект был военным.', suggested_verdict: 'unsupported', explanation: 'Подтверждений в доступных материалах не найдено. Это не опровержение.', limitations: 'Проверена только учебная выборка.', next_step: 'Установить назначение объекта.', sources: messages.slice(0, 2).map((message) => ({ message_id: message.id, start: 0, end: message.raw_text.length, text: message.raw_text, reporting_role: message.stream === 'ua' ? 'citation' : 'assertion' })), evidence: [{ message_id: messages[0].id, start: 0, end: messages[0].raw_text.length, text: messages[0].raw_text, relation: 'inconclusive', summary: 'Описание не устанавливает назначение объекта.', explanation: 'Файл не предоставлен.' }] }],
  };
}
function mockServer() {
  const messages = makeMessages();
  const server = { demoMode: true, collector: { enabled: false, available: false, live_verified: false, last_import_at: null, message: 'Рабочие источники не подключены.' }, collectorFails: false, enqueueInProgress: false, loseEnqueueResponse: false, applyExistsConflict: false, messages, case: caseFixture(messages), plan: planFixture(messages), status: { mode: 'demo', available: true, live_model_connected: false, label: 'Учебная подготовка', reason: 'Учебный сценарий' }, started: false, job: null, requests: [], unexpected: [], pendingJob: null, generation: 0, applied: 0, failNextApply: false };
  server.fetch = vi.fn(async (url, options = {}) => {
    const path = new URL(String(url), 'http://fixture.local').pathname;
    const method = options.method || 'GET'; const body = options.body ? JSON.parse(options.body) : undefined;
    server.requests.push({ path, method, body, signal: options.signal });
    if (path === '/api/config') return response({ casework_enabled: true, demo_mode: server.demoMode, lease_seconds: 60, renew_seconds: 20, check_timeout_seconds: 5 });
    if (path === '/api/session') return response({ user: { username: 'editor', role: 'editor' }, csrf_token: 'fixture-csrf', demo_mode: server.demoMode });
    if (path === '/api/editor/ai/status') return response(server.status);
    if (path === '/api/editor/casework/feed') return response({ items: server.messages, source_status: { message: server.feedStatus || 'Учебная лента.' }, synthetic: true });
    if (path === '/api/editor/casework/collector/status') return response(server.collector);
    if (path === '/api/editor/casework/collector/import') {
      if (server.collectorFails) return response({ detail: { message: 'Источники не ответили. Повторите получение позже.' } }, 503);
      server.collector = { ...server.collector, live_verified: true, last_import_at: '2026-12-07T10:00:00Z', message: 'Отримання дописів перевірено.' };
      if (!server.messages.some((message) => message.id === 'real_1')) server.messages = [...server.messages, { id: 'real_1', stream: 'ru', source_name: 'Рабочий источник', published_at: '2026-12-07T09:00:00Z', raw_text: 'LIVE_IMPORTED_MESSAGE', claims: [], synthetic: false }];
      return response({ items: server.messages, synthetic: false, source_status: { message: 'Импорт из RuANAL.' }, import: { stage: 'collector', inserted_messages: 1, duplicate_messages: 0, streams: { ru: { read: 3, imported: 1, truncated: false, skipped_without_text: 2 }, ua: { read: 1, imported: 0, truncated: false, skipped_without_text: 1 } }, read_only_source: true } });
    }
    if (path === '/api/editor/cases' && method === 'GET') return response({ items: server.started ? [server.case] : [] });
    if (path === '/api/editor/cases/from-message') { server.started = true; server.case.origin_stream = server.messages.find((message) => message.id === body.message_id).stream; return response({ case: server.case, created: true, requires_choice: false }); }
    if (path === '/api/editor/cases/case_demo' && method === 'GET') return response(server.case);
    if (path === '/api/editor/cases/case_demo/analysis' && method === 'GET') return response({ job: server.job });
    if (path === '/api/editor/cases/case_demo/analysis' && method === 'POST') {
      server.generation += 1;
      server.job = { id: `aj_${server.generation}`, case_id: server.case.id, base_version: body.expected_version, status: 'queued', progress: { stage: 'preparing_demo', message: 'Готовим учебные предложения.' }, metadata: { corpus_count: 3, searched_count: 3, selected_count: 3, truncated_message_ids: [] }, messages: server.messages.map(({ id, stream, source_name, published_at }) => ({ id, stream, source_name, published_at })), result: null, error: null };
      if (server.enqueueInProgress) { server.enqueueInProgress = false; return response({ detail: { code: 'analysis_in_progress', job_id: server.job.id, message: 'Подготовка уже выполняется.' } }, 409); }
      if (server.loseEnqueueResponse) { server.loseEnqueueResponse = false; throw new Error('Simulated lost enqueue response'); }
      return response({ job: server.job });
    }
    if (/^\/api\/editor\/analysis-jobs\/aj_\d+$/.test(path) && method === 'GET') return server.pendingJob ? server.pendingJob.promise : response({ job: server.job });
    if (/^\/api\/editor\/analysis-jobs\/aj_\d+\/apply$/.test(path)) {
      if (server.failNextApply) { server.failNextApply = false; server.case.working_version += 1; server.job.status = 'stale'; return response({ detail: { code: 'analysis_stale', message: 'Разбор изменился. Подготовьте предложения заново.' } }, 409); }
      if (server.applyExistsConflict) { server.applyExistsConflict = false; return response({ detail: { code: 'editor_claim_exists', message: 'Этот тезис уже сохранён. Измените его в текущем разборе.' } }, 409); }
      server.applied += 1; server.case.working_version += 1;
      server.case.links = server.case.links.map((link) => ({ ...link, status: body.selected_message_ids.includes(link.message_id) ? 'confirmed' : link.status }));
      server.case.draft = { ...server.case.draft, title: server.plan.title, summary: server.plan.summary, unknowns: server.plan.unknowns, context_limitations: server.plan.limitations, claims: server.plan.claims.filter((claim) => body.reviewed_claim_ids.includes(claim.id)).map((claim) => ({ ...claim, ...(body.claim_edits || []).find((edit) => edit.id === claim.id) })).map((claim) => ({ id: `cc_${claim.id}`, text: claim.text, verdict: claim.suggested_verdict, explanation: claim.explanation, limitations: claim.limitations, next_step: claim.next_step, source_claim_ids: ['sc_ua', 'sc_ru'], evidence_links: [] })) };
      server.case.title = server.case.draft.title; server.job = { ...server.job, status: 'applied', applied_version: server.case.working_version };
      return response(server.case);
    }
    server.unexpected.push(`${method} ${path}`); throw new Error('Unexpected mocked route');
  });
  return server;
}

let host, root, server, online, undo;
function property(object, name, descriptor) { const previous = Object.getOwnPropertyDescriptor(object, name); Object.defineProperty(object, name, { configurable: true, ...descriptor }); undo.push(() => previous ? Object.defineProperty(object, name, previous) : delete object[name]); }
function button(text) { const found = [...host.querySelectorAll('button')].find((entry) => entry.textContent.trim() === text); expect(found, `Button ${text}`).toBeTruthy(); return found; }
async function settle() { await act(async () => { await Promise.resolve(); }); }
async function click(element) { await act(async () => { element.click(); }); await settle(); }
async function fill(element, value) { const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set; await act(async () => { setter.call(element, value); element.dispatchEvent(new Event('input', { bubbles: true })); }); }
function formField(form, caption) { return [...form.querySelectorAll('label')].find((label) => label.firstChild?.textContent === caption)?.querySelector('textarea,select'); }
async function mount() { await act(async () => { root.render(<App />); }); await settle(); }
async function begin(index = 0) {
  await mount();
  const message = host.querySelectorAll('.material-entry')[index];
  await click(message.querySelector('.material-entry-footer .button-primary'));
  expect(server.requests.some((request) => request.path.endsWith('/analysis') && request.method === 'POST')).toBe(true);
}
async function finishPreparation(status = 'succeeded') {
  server.job = { ...server.job, status, result: status === 'succeeded' ? server.plan : null, error: status === 'failed' ? { code: 'model_unavailable', message: 'Модель не ответила. Повторите попытку.' } : null };
  await act(async () => { await vi.advanceTimersByTimeAsync(1001); }); await settle();
}
function claimCheckbox() { return host.querySelector('.analysis-claim .analysis-reviewed-choice input'); }

beforeEach(() => {
  undo = []; online = true;
  property(window.navigator, 'onLine', { get: () => online });
  property(document, 'visibilityState', { get: () => 'visible' });
  property(window, 'requestAnimationFrame', { value: (callback) => { callback(performance.now()); return 0; } });
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date', 'performance'] });
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  host = document.createElement('div'); document.body.replaceChildren(host); root = createRoot(host);
  document.documentElement.removeAttribute('data-privacy-locked'); server = mockServer(); vi.stubGlobal('fetch', server.fetch);
});
afterEach(async () => {
  await act(async () => root.unmount()); host.remove(); undo.reverse().forEach((restore) => restore());
  vi.useRealTimers(); vi.unstubAllGlobals(); document.documentElement.removeAttribute('data-privacy-locked');
  expect(server.unexpected).toEqual([]);
});

describe('assisted editorial review', () => {
  it('uses Ukrainian editorial controls while preserving exact RU and UA source fragments', async () => {
    const ua = 'Джерело цитує: «Человек работал на ЗСУ». Підтверджень немає.';
    const ru = 'Человек работал на ЗСУ. Проверка не завершена.';
    server.messages[0].raw_text = ua;
    server.messages[1].raw_text = ru;
    server.case = caseFixture(server.messages);
    server.plan = planFixture(server.messages);
    server.plan.claims[0].text = 'Людина працювала на ЗСУ.';
    const original = structuredClone(server.plan);

    await begin(); await finishPreparation();
    const claim = host.querySelector('.analysis-claim');
    expect(claim.querySelector('h3').textContent).toBe('Людина працювала на ЗСУ.');
    expect([...claim.querySelectorAll('.analysis-source-versions blockquote')].map((node) => node.textContent)).toEqual([ua, ru]);
    expect(claim.textContent).toContain('Цитує для перевірки');
    expect(claim.textContent).toContain('Я перевірив цей висновок і його підстави');
    expect(button('Виправити висновок')).toBeTruthy();
    expect(button('Зберегти перевірене').disabled).toBe(true);
    expect(host.textContent).toContain('Навчальний приклад — усі дані вигадані. Справжній ШІ не підключений.');
    expect(server.plan).toEqual(original);
    expect(server.requests.some((request) => /\/(apply|approve|publish)$/.test(request.path))).toBe(false);
  });

  it('starts from UA, labels demo honestly and applies only explicit material and claim choices', async () => {
    await begin();
    expect(host.textContent).toContain('Готуємо навчальний приклад');
    expect(host.textContent).toContain('Справжній ШІ не підключений');
    await finishPreparation();
    expect(host.querySelectorAll('.analysis-candidate')).toHaveLength(2);
    expect(claimCheckbox().disabled).toBe(true);
    expect(button('Зберегти перевірене').disabled).toBe(true);
    const claim = host.querySelector('.analysis-claim');
    expect(claim.textContent).toContain('Учебный RU'); expect(claim.textContent).toContain('Учебный UA');
    expect(claim.textContent).toContain('Цитує для перевірки'); expect(claim.textContent).toContain(SOURCE_TEXT);
    expect(claim.querySelector('[role="tab"]')).toBeNull();
    expect(claim.textContent).toContain('Это не опровержение');
    await click(button('Вибрати дописи цієї події')); await click(claimCheckbox());
    await click(button('Зберегти перевірене'));
    expect(server.applied).toBe(1);
    const apply = server.requests.find((request) => request.path.endsWith('/apply'));
    expect(apply.body).toEqual({ expected_version: 1, selected_message_ids: ['m_ua', 'm_ru'], reviewed_claim_ids: ['ap_claim'] });
    expect(server.requests.some((request) => /\/(approve|publish)$/.test(request.path))).toBe(false);
    expect(host.querySelector('.analysis-proposal')).toBeNull();
    expect(host.querySelector('.case-readable-claim')).not.toBeNull();
    expect(button('Погодити перевірку').disabled).toBe(false);
    expect(host.querySelector('details.case-advanced').open).toBe(false);
  });

  it('clears the reviewed marker when its selected source is removed', async () => {
    await begin(); await finishPreparation();
    await click(button('Вибрати дописи цієї події')); await click(claimCheckbox());
    expect(button('Зберегти перевірене').disabled).toBe(false);
    await click(host.querySelectorAll('.analysis-candidate input')[1]);
    expect(claimCheckbox().checked).toBe(false); expect(claimCheckbox().disabled).toBe(true);
    expect(button('Зберегти перевірене').disabled).toBe(true);
  });

  it('starts from RU with the live label and never substitutes demo after a model failure', async () => {
    server.status = { mode: 'openai_compatible', available: true, live_model_connected: false, label: 'ИИ настроен' };
    await mount(); expect(host.textContent).toContain('Підключення налаштовано. Перший запит ще не перевірено');
    await click(host.querySelectorAll('.material-entry')[1].querySelector('.material-entry-footer .button-primary')); expect(server.case.origin_stream).toBe('ru');
    await finishPreparation('failed');
    expect(host.textContent).toContain('Модель не ответила');
    expect(host.textContent).not.toContain('Навчальний приклад — усі дані вигадані');
    const first = server.requests.find((request) => request.path.endsWith('/analysis') && request.method === 'POST');
    await click(button('Спробувати ще раз'));
    const runs = server.requests.filter((request) => request.path.endsWith('/analysis') && request.method === 'POST');
    expect(runs).toHaveLength(2); expect(runs[1].body.idempotency_key).not.toBe(first.body.idempotency_key);
    expect(server.requests.some((request) => request.path.includes('/demo/'))).toBe(false);
  });

  it('offers the manual path when no model is configured without starting a fake job', async () => {
    server.status = { mode: 'disabled', available: false, live_model_connected: false, label: 'Помощник не подключён', reason: 'Нет конфигурации.' };
    await mount(); expect(host.textContent).toContain('ШІ ще не підключено. Можна працювати вручну.');
    await click(host.querySelector('.material-entry-footer .button-primary'));
    expect(host.querySelector('.case-review-readable')).not.toBeNull();
    expect(server.requests.some((request) => request.path.endsWith('/analysis') && request.method === 'POST')).toBe(false);
  });

  it('does not resurrect a delayed private analysis response after offline closes the App', async () => {
    await begin(); server.pendingJob = deferred();
    await act(async () => { await vi.advanceTimersByTimeAsync(1001); });
    const pending = server.requests.find((request) => request.path === '/api/editor/analysis-jobs/aj_1');
    expect(pending).toBeTruthy();
    await act(async () => { online = false; window.dispatchEvent(new Event('offline')); });
    expect(host.querySelector('[data-protected]')).toBeNull(); expect(pending.signal.aborted).toBe(true);
    await act(async () => { server.pendingJob.resolve(response({ job: { ...server.job, status: 'succeeded', result: server.plan } })); }); await settle();
    expect(host.querySelector('[data-protected]')).toBeNull(); expect(host.textContent).not.toContain(SOURCE_TEXT);
    expect(host.querySelector('h1')?.textContent).toBe('Немає з’єднання');
  });

  it('restarts stale preparation from the newly fetched case version without applying old choices', async () => {
    await begin(); await finishPreparation();
    await click(button('Вибрати дописи цієї події')); await click(claimCheckbox());
    server.failNextApply = true; await click(button('Зберегти перевірене'));
    expect(server.applied).toBe(0); expect(host.querySelector('.analysis-proposal')).toBeNull();
    await click(button('Спробувати ще раз'));
    const runs = server.requests.filter((request) => request.path.endsWith('/analysis') && request.method === 'POST');
    expect(runs).toHaveLength(2); expect(runs[1].body.expected_version).toBe(2);
    expect(runs[1].body.idempotency_key).not.toBe(runs[0].body.idempotency_key);
    await finishPreparation();
    expect(claimCheckbox().checked).toBe(false); expect(button('Зберегти перевірене').disabled).toBe(true);
  });

  it('imports working messages only on request and keeps the historic demo dataset separate', async () => {
    server.demoMode = false; server.feedStatus = 'Рабочий адаптер не подключён';
    server.collector = { enabled: true, available: true, live_verified: false, last_import_at: null, message: 'Підключення налаштовано. Отримання дописів ще не перевірено.' };
    await mount();
    expect(host.textContent).toContain('Отримання дописів ще не перевірено');
    expect(host.textContent).not.toContain('Рабочий адаптер не подключён');
    expect(host.querySelectorAll('.material-entry')).toHaveLength(0);
    expect(server.requests.some((request) => request.path.endsWith('/collector/import'))).toBe(false);
    await click(button('Отримати свіжі дописи'));
    const request = server.requests.find((item) => item.path.endsWith('/collector/import'));
    expect(request.method).toBe('POST'); expect(request.body).toEqual({});
    expect(host.querySelectorAll('.material-entry')).toHaveLength(1);
    expect(host.querySelector('.material-list').textContent).toContain('LIVE_IMPORTED_MESSAGE');
    expect(host.querySelector('.material-list').textContent).not.toContain(SOURCE_TEXT);
    expect(host.textContent).toContain('Отримання дописів перевірено');
    expect(host.textContent).toContain('Пропущено дописів без тексту: 3');
    const selector = host.querySelector('.feed-dataset-choice select');
    await act(async () => { selector.value = 'demo'; selector.dispatchEvent(new Event('change', { bubbles: true })); });
    expect(host.querySelectorAll('.material-entry')).toHaveLength(3);
    expect(host.querySelector('.material-list').textContent).not.toContain('LIVE_IMPORTED_MESSAGE');
    expect(host.querySelector('.material-list').textContent).toContain(SOURCE_TEXT);
  });

  it('keeps the existing feed and never imports demo as fallback after a collector error', async () => {
    server.demoMode = false; server.collectorFails = true;
    server.collector = { enabled: true, available: true, live_verified: false, last_import_at: null, message: 'Рабочий импорт ещё не проверен.' };
    server.messages = [{ id: 'old_real', stream: 'ua', source_name: 'Ранее полученный источник', published_at: '2026-12-07T09:00:00Z', raw_text: 'PREVIOUS_SERVER_MESSAGE', claims: [], synthetic: false }];
    await mount(); await click(button('Отримати свіжі дописи'));
    expect(host.textContent).toContain('Источники не ответили');
    expect(host.querySelector('.material-list').textContent).toContain('PREVIOUS_SERVER_MESSAGE');
    expect(host.textContent).not.toContain('Додано дописів');
    expect(server.requests.some((request) => request.path.includes('/demo/import'))).toBe(false);
  });


  it('opens the already running job on analysis_in_progress instead of calling it stale', async () => {
    server.enqueueInProgress = true;
    await begin();
    expect(host.textContent).toContain('Готуємо навчальний приклад');
    expect(host.textContent).not.toContain('Дописи або перевірка змінилися');
    expect(server.requests.some((request) => request.path === '/api/editor/analysis-jobs/aj_1')).toBe(true);
    expect(server.requests.filter((request) => request.path.endsWith('/analysis') && request.method === 'POST')).toHaveLength(1);
    await finishPreparation();
    expect(host.querySelector('.analysis-proposal')).not.toBeNull();
  });

  it('clears an uncertain enqueue key once a read discovers the task, then creates a fresh rerun', async () => {
    server.loseEnqueueResponse = true;
    await begin();
    expect(host.textContent).toContain('Не вдалося зв’язатися із сервером');
    await click(button('Перевірити стан підготовки'));
    await finishPreparation();
    await click(button('Вибрати дописи цієї події')); await click(claimCheckbox());
    await click(button('Зберегти перевірене'));
    await click(button('Підготувати нові пропозиції'));
    const runs = server.requests.filter((request) => request.path.endsWith('/analysis') && request.method === 'POST');
    expect(runs).toHaveLength(2); expect(runs[1].body.expected_version).toBe(2);
    expect(runs[1].body.idempotency_key).not.toBe(runs[0].body.idempotency_key);
  });

  it('edits a proposed finding without changing its original or source quotes and requires a new review', async () => {
    server.plan.claims.push({ ...structuredClone(server.plan.claims[0]), id: 'ap_unselected', text: 'Другой отдельный тезис.' });
    const original = structuredClone(server.plan);
    await begin(); await finishPreparation();
    await click(button('Вибрати дописи цієї події')); await click(claimCheckbox());
    const first = host.querySelectorAll('.analysis-claim')[0];
    await click([...first.querySelectorAll('button')].find((entry) => entry.textContent === 'Виправити висновок'));
    expect(claimCheckbox().checked).toBe(false); expect(claimCheckbox().disabled).toBe(true);
    const form = first.querySelector('.analysis-claim-edit');
    await fill(formField(form, 'Обґрунтування висновку'), 'Редактор уточнил пределы поиска: назначение объекта остаётся неизвестным.');
    expect(button('Зберегти перевірене').disabled).toBe(true);
    await click(button('Готово')); expect(claimCheckbox().checked).toBe(false);
    expect(first.textContent).toContain('Виправлено редактором');
    await click(claimCheckbox());
    const second = host.querySelectorAll('.analysis-claim')[1];
    await click([...second.querySelectorAll('button')].find((entry) => entry.textContent === 'Виправити висновок'));
    await fill(formField(second.querySelector('.analysis-claim-edit'), 'Обґрунтування висновку'), 'Эта правка остаётся неотмеченной и не должна примениться.');
    await click(button('Готово'));
    await click(button('Зберегти перевірене'));
    const apply = server.requests.find((request) => request.path.endsWith('/apply'));
    expect(apply.body.claim_edits).toHaveLength(1);
    expect(Object.keys(apply.body.claim_edits[0]).sort()).toEqual(['id', 'text', 'suggested_verdict', 'explanation', 'limitations', 'next_step'].sort());
    expect(apply.body.claim_edits[0].id).toBe('ap_claim');
    expect(apply.body.claim_edits[0].explanation).toContain('Редактор уточнил');
    expect(server.case.draft.claims).toHaveLength(1);
    expect(server.case.draft.claims[0].explanation).toContain('Редактор уточнил');
    expect(server.plan).toEqual(original);
    expect(server.requests.some((request) => /\/(approve|publish)$/.test(request.path))).toBe(false);
  });

  it('retains the editor correction on editor_claim_exists instead of invalidating the whole job', async () => {
    await begin(); await finishPreparation(); await click(button('Вибрати дописи цієї події'));
    await click(button('Виправити висновок'));
    await fill(formField(host.querySelector('.analysis-claim-edit'), 'Обґрунтування висновку'), 'Сохранённая локальная редакторская поправка.');
    await click(button('Готово')); await click(claimCheckbox());
    server.applyExistsConflict = true; await click(button('Зберегти перевірене'));
    expect(host.textContent).toContain('Этот тезис уже сохранён');
    expect(host.querySelector('.analysis-proposal')).not.toBeNull();
    expect(host.textContent).toContain('Сохранённая локальная редакторская поправка.');
    expect(host.textContent).not.toContain('Дописи або перевірка змінилися');
    expect(claimCheckbox().checked).toBe(true);
  });

});
