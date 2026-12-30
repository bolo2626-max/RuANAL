/** Optional real-browser acceptance check against a FRESH synthetic instance.
 * No real account, existing material, remote source or external model is used.
 * Install playwright-core and a local Chromium separately; see implementation report.
 */
import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const base = process.env.RUANAL_BROWSER_BASE_URL || 'http://127.0.0.1:18081';
const output = resolve(process.env.RUANAL_BROWSER_OUTPUT || 'artifacts/browser-check');
const modulePath = resolve(process.env.RUANAL_PLAYWRIGHT_MODULE || 'artifacts/browser/node_modules/playwright-core/index.mjs');
const { chromium } = await import(pathToFileURL(modulePath));
let executablePath = process.env.RUANAL_BROWSER_PATH;
if (!executablePath) {
  const { default: binary } = await import(pathToFileURL(resolve('artifacts/browser/node_modules/@sparticuz/chromium/build/index.js')));
  binary.setGraphicsMode = false;
  executablePath = await binary.executablePath();
}
const configResponse = await fetch(`${base}/api/config`);
const config = await configResponse.json();
assert.equal(config.demo_mode, true, 'This check requires an explicitly synthetic demo instance.');
assert.equal(config.casework_enabled, true);
await mkdir(output, { recursive: true });
const browser = await chromium.launch({ executablePath, headless: true,
  args: ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu'] });
const results = { browser: browser.version(), synthetic_only: true, setup: 'Case decisions through HTTP; navigation, article authoring and approval through the actual UI.', checks: [], screenshots: [] };
const errors = [];
let editor, writer;

function checked(name, extra = {}) { results.checks.push({ name, passed: true, ...extra }); console.log(`PASS ${name}`); }
async function login(page, role) {
  await page.goto(base);
  await page.getByRole('button', { name: role === 'editor' ? 'Войти редактором' : 'Войти журналистом', exact: true }).click();
  await page.getByRole('navigation', { name: 'Этапы работы RuANAL' }).waitFor();
}
async function api(context, method, path, body) {
  const session = await (await context.request.get(`${base}/api/session`)).json();
  const response = await context.request.fetch(`${base}${path}`, { method,
    ...(body ? { data: body } : {}), headers: { 'X-CSRF-Token': session.csrf_token } });
  assert.equal(response.status(), 200, `${method} ${path}: ${response.status()} ${await response.text()}`);
  return response.json();
}
async function screenshot(page, name, fullPage = false) {
  await page.screenshot({ path: `${output}/${name}.png`, fullPage }); results.screenshots.push(`${name}.png`);
}
async function noOverflow(page, name) {
  const dimensions = await page.evaluate(() => ({ viewport: window.innerWidth, document: document.documentElement.scrollWidth }));
  assert.ok(dimensions.document <= dimensions.viewport + 1, JSON.stringify(dimensions)); checked(name, dimensions);
}
async function reviewedCase(context, value) {
  for (const link of value.links) {
    value = await api(context, 'POST', `/api/editor/cases/${value.id}/links/${link.id}`, {
      expected_version: value.working_version, status: ['I01', 'I02', 'I03', 'I04', 'I05', 'I09', 'I10'].includes(link.message_id) ? 'confirmed' : 'rejected',
      kind: link.kind, reason: 'Учебная редакционная проверка связи и области сообщения.' });
  }
  const draft = structuredClone(value.draft);
  draft.title = 'Учебный разбор: утверждения о записи у остановки';
  draft.summary = 'В учебной выборке проверяются утверждения о характере цели и принадлежности человека. Видео не предоставлено; цитирование чужого заявления не подтверждает его содержание.';
  draft.context_limitations = 'Весь эпизод и источники вымышлены. Доступны текстовые описания, не просмотренное видео.';
  draft.unknowns = 'Личность, гражданский статус человека и атрибуция атаки не установлены.';
  for (const claim of draft.claims) {
    const allegation = /военн|работал|служил/i.test(claim.text);
    claim.verdict = allegation ? 'unsupported' : 'insufficient';
    claim.explanation = allegation ? 'В проверенной учебной выборке подтверждений не найдено. Это не равнозначно опровержению.' : 'Текстового описания недостаточно для проверки факта по видеозаписи.';
    claim.limitations = 'Вывод ограничен перечисленными материалами; реальное видео не исследовалось.';
    claim.next_step = 'Получить исходный файл и проверить сведения, относящиеся именно к этому утверждению.';
    claim.evidence_links = [{ evidence_id: draft.evidence[0].id, relation: 'context', explanation: 'Описание задаёт контекст, но не устанавливает истинность тезиса.' }];
  }
  value = await api(context, 'PUT', `/api/editor/cases/${value.id}/draft`, { expected_version: value.working_version, ...draft });
  value = await api(context, 'POST', `/api/editor/cases/${value.id}/approve`, { expected_version: value.working_version });
  return api(context, 'POST', `/api/editor/cases/${value.id}/publish`, { expected_version: value.working_version, idempotency_key: `browser-publish-${value.working_version}` });
}

try {
  const editorContext = await browser.newContext({ viewport: { width: 1440, height: 1100 } });
  editor = await editorContext.newPage();
  editor.on('pageerror', error => errors.push(error.message));
  await login(editor, 'editor');
  assert.equal((await api(editorContext, 'GET', '/api/editor/cases')).items.length, 0, 'Use a fresh isolated database for the browser check.');
  assert.equal((await api(editorContext, 'GET', '/api/editor/casework/feed')).items.length, 0, 'Use a fresh source store.');
  await editor.getByRole('button', { name: 'Загрузить учебный эпизод', exact: true }).click();
  await editor.locator('.material-entry').first().waitFor();
  await noOverflow(editor, 'desktop_feed_no_horizontal_overflow');
  await screenshot(editor, '01-editor-feed');
  await editor.locator('.material-entry').filter({ hasText: 'Місцевий огляд' }).first().getByRole('button', { name: 'Начать разбор', exact: true }).click();
  await editor.getByRole('heading', { name: 'Проверьте связь материалов', exact: true }).waitFor();
  let value = (await api(editorContext, 'GET', '/api/editor/cases')).items[0];
  value = await api(editorContext, 'GET', `/api/editor/cases/${value.id}`);
  assert.equal(value.origin_stream, 'ua'); assert.equal(value.draft_status, 'draft');
  assert.ok(value.draft.claims.every(claim => claim.verdict === 'unverified'));
  checked('ui_start_from_ua_without_auto_verdict');
  await editor.getByRole('button', { name: 'Материалы RU и UA', exact: true }).click();
  await editor.locator('.material-entry').first().waitFor();
  await editor.getByRole('combobox', { name: /^Поток/ }).selectOption('ru');
  await editor.locator('.material-entry').filter({ hasText: 'Сводка Север' }).first().getByRole('button', { name: 'Начать разбор', exact: true }).click();
  await editor.getByRole('region', { name: 'Выбор существующего разбора' }).waitFor();
  assert.equal((await api(editorContext, 'GET', '/api/editor/cases')).items.length, 1);
  checked('ui_ru_entry_proposes_existing_case_without_automatic_merge');
  await editor.getByRole('button', { name: 'Открыть этот разбор', exact: true }).first().click();
  value = await reviewedCase(editorContext, value);
  await editor.getByRole('button', { name: 'Обновить разбор', exact: true }).click();
  await editor.getByRole('heading', { name: value.title, exact: true }).waitFor();
  checked('published_case_prepared_with_explicit_limits');

  const journalistContext = await browser.newContext({ viewport: { width: 1440, height: 1100 } });
  writer = await journalistContext.newPage(); writer.on('pageerror', error => errors.push(error.message));
  await login(writer, 'journalist');
  await writer.locator('.event-list-item').filter({ hasText: value.title }).click();
  await writer.getByRole('button', { name: 'Подготовить черновик материала', exact: true }).waitFor();
  assert.ok(await writer.getByText('Цитирует для проверки', { exact: true }).count());
  assert.ok(!(await writer.locator('body').innerText()).includes('EDITOR_ONLY_'));
  await noOverflow(writer, 'desktop_case_no_horizontal_overflow');
  await screenshot(writer, '02-journalist-case');
  await writer.setViewportSize({ width: 390, height: 844 });
  await noOverflow(writer, 'mobile_case_390_no_horizontal_overflow');
  const sourceLayout = await writer.locator('.case-source-versions').evaluateAll(nodes => nodes.map(node => getComputedStyle(node).gridTemplateColumns));
  assert.ok(sourceLayout.every(layout => !layout.trim().includes(' ')), JSON.stringify(sourceLayout));
  checked('mobile_versions_stacked_inside_claim', { viewport: 390 });
  await screenshot(writer, '03-mobile-case');
  const claimWithBothStreams = writer.locator('.case-claim').filter({ has: writer.getByRole('heading', { name: 'Объект удара был военным.', exact: true }) }).first();
  // Capture the actual viewport: a long element clip can include off-viewport
  // fixed controls that are not visible to a reader on the phone-sized page.
  await claimWithBothStreams.evaluate(node => node.scrollIntoView({ block: 'start' }));
  await screenshot(writer, '03b-mobile-claim');
  await claimWithBothStreams.locator('.case-source-versions').evaluate(node => node.scrollIntoView({ block: 'start' }));
  await screenshot(writer, '03c-mobile-sources');
  await writer.getByRole('button', { name: 'Подготовить черновик материала', exact: true }).click();
  await writer.getByLabel('Рабочий заголовок материала', { exact: true }).waitFor();
  await noOverflow(writer, 'mobile_article_390_no_horizontal_overflow');
  await screenshot(writer, '04-mobile-article');
  await writer.setViewportSize({ width: 1440, height: 1100 });
  const title = 'Учебный материал: что подтверждают доступные сведения';
  await writer.getByLabel('Рабочий заголовок материала', { exact: true }).fill(title);
  await writer.getByRole('button', { name: 'Сохранить текст', exact: true }).click();
  await writer.getByText('Текст сохранён на сервере. Изменённые фрагменты требуют проверки.', { exact: true }).waitFor();
  assert.equal(await writer.getByLabel('Рабочий заголовок материала', { exact: true }).inputValue(), title);
  await writer.getByRole('button', { name: 'Передать редактору на проверку', exact: true }).click();
  await writer.getByText('Материал передан редактору на проверку.', { exact: true }).waitFor();
  let article = (await api(journalistContext, 'GET', '/api/journalist/articles')).items.find(entry => entry.title === title);
  assert.equal(article.review_status, 'in_review'); checked('ui_generate_edit_save_submit_article');
  await writer.getByRole('button', { name: 'Прочитать текст', exact: true }).click();
  await screenshot(writer, '05-article-preview');

  await editor.getByRole('button', { name: 'Проверка материалов', exact: true }).click();
  await editor.locator('.article-list-entry').filter({ hasText: title }).getByRole('button', { name: 'Открыть материал', exact: true }).click();
  await editor.getByLabel('Рабочий заголовок материала', { exact: true }).waitFor();
  const verdicts = editor.getByRole('combobox', { name: /^Проверка формулировки и основания/ });
  for (let index = 0; index < await verdicts.count(); index++) {
    await verdicts.nth(index).selectOption('reviewed');
    await editor.getByRole('textbox', { name: /^Обоснование редакционной проверки/ }).nth(index).fill('Сверены разрешённые основания, атрибуция и ограничения. Это учебный текст.');
  }
  await editor.getByRole('button', { name: 'Сохранить проверку разделов', exact: true }).click();
  await editor.getByText('Редакционная проверка разделов сохранена.', { exact: true }).waitFor();
  await editor.getByRole('button', { name: 'Утвердить версию материала', exact: true }).click();
  await editor.getByText('Конкретная версия материала утверждена редактором.', { exact: true }).waitFor();
  article = (await api(editorContext, 'GET', `/api/editor/articles/${article.id}`)).article;
  assert.equal(article.effective_approved, true); checked('ui_independent_editor_approval', { article_version: article.working_version });

  // Reload the author to inspect the approved version, then actual offline/back behavior.
  await writer.reload();
  await writer.getByRole('button', { name: 'Мои материалы', exact: true }).click();
  await writer.locator('.article-list-entry').filter({ hasText: title }).getByRole('button', { name: 'Открыть материал', exact: true }).click();
  await writer.getByLabel('Рабочий заголовок материала', { exact: true }).waitFor();
  await journalistContext.setOffline(true);
  await writer.getByRole('heading', { name: 'Нет соединения', exact: true }).waitFor();
  assert.equal(await writer.locator('.article-editor').count(), 0);
  assert.ok(!(await writer.locator('body').innerText()).includes(title)); checked('offline_clears_article_and_grounds');
  await journalistContext.setOffline(false);
  await writer.getByLabel('Рабочий заголовок материала', { exact: true }).waitFor();
  assert.equal(await writer.getByLabel('Рабочий заголовок материала', { exact: true }).inputValue(), title);
  checked('online_revalidates_saved_server_version');
  const storage = await writer.evaluate(async () => ({ local: localStorage.length, session: sessionStorage.length,
    indexed: (await indexedDB.databases()).length, workers: (await navigator.serviceWorker.getRegistrations()).length }));
  assert.deepEqual(storage, { local: 0, session: 0, indexed: 0, workers: 0 }); checked('no_application_browser_persistence', storage);
  const rawResponse = await journalistContext.request.get(`${base}/api/editor/raw/I01`);
  assert.equal(rawResponse.status(), 403); checked('journalist_raw_direct_request_denied', { status: 403 });

  value = await api(editorContext, 'GET', `/api/editor/cases/${value.id}`);
  await api(editorContext, 'POST', `/api/editor/cases/${value.id}/revoke`, { expected_version: value.working_version, reason: 'Контрольный отзыв после браузерной проверки.' });
  await writer.locator('.gate-page').waitFor({ timeout: 20000 });
  assert.equal(await writer.locator('.article-editor').count(), 0);
  assert.ok(!(await writer.locator('body').innerText()).includes(title));
  checked('server_withdrawal_clears_open_dependent_article');
  await screenshot(writer, '06-withdrawn-view');
  await writer.goto('about:blank');
  await writer.goBack();
  await writer.getByRole('navigation', { name: 'Этапы работы RuANAL' }).waitFor();
  assert.ok(!(await writer.locator('body').innerText()).includes(title));
  const after = await api(journalistContext, 'GET', '/api/journalist/articles');
  assert.equal(after.items.length, 0); checked('back_navigation_does_not_restore_withdrawn_article');
  const denied = await journalistContext.request.get(`${base}/api/journalist/articles/${article.id}`);
  assert.equal(denied.status(), 410);
  assert.match(denied.headers()['cache-control'], /no-store/);
  checked('withdrawn_article_get_410_no_store');
  assert.deepEqual(errors, [], 'Browser runtime errors occurred');
  results.passed = true;
  await writeFile(`${output}/observed.json`, JSON.stringify(results, null, 2));
  console.log(JSON.stringify({ passed: true, checks: results.checks.length, output }));
} catch (error) {
  results.passed = false; results.error = error.message; results.browser_errors = errors;
  if (writer) await screenshot(writer, 'failure-journalist').catch(() => {});
  if (editor) await screenshot(editor, 'failure-editor').catch(() => {});
  await writeFile(`${output}/observed.json`, JSON.stringify(results, null, 2));
  console.error(error.stack); process.exitCode = 1;
} finally { await browser.close(); }
