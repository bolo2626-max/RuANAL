/** Actual UI acceptance on a fresh isolated, explicitly scripted demo.
 * This exercises the editorial workflow, not live model quality or real video.
 */
import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const base = process.env.RUANAL_BROWSER_BASE_URL || 'http://127.0.0.1:18082';
const output = resolve(process.env.RUANAL_BROWSER_OUTPUT || 'artifacts/ai-browser-check');
const { chromium } = await import(pathToFileURL(resolve(process.env.RUANAL_PLAYWRIGHT_MODULE || 'artifacts/browser/node_modules/playwright-core/index.mjs')));
let executablePath = process.env.RUANAL_BROWSER_PATH;
if (!executablePath) {
  const { default: binary } = await import(pathToFileURL(resolve(process.env.RUANAL_CHROMIUM_MODULE || 'artifacts/browser/node_modules/@sparticuz/chromium/build/index.js')));
  binary.setGraphicsMode = false;
  executablePath = await binary.executablePath();
}
const config = await (await fetch(`${base}/api/config`)).json();
assert.equal(config.demo_mode, true, 'Use a fresh synthetic instance, not working services.');
await mkdir(output, { recursive: true });
const browser = await chromium.launch({ executablePath, headless: true, args: ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu'] });
const results = { browser: browser.version(), synthetic_only: true, model_quality_tested: false,
  method: 'Fresh isolated stores; initial import, assistant preparation, editorial review, publication, authoring and approval through actual browser controls.',
  checks: [], screenshots: [] };
const errors = [];
let editor, writer;
function checked(name, extra = {}) { results.checks.push({ name, passed: true, ...extra }); console.log(`PASS ${name}`); }
async function login(page, role) {
  await page.goto(base);
  await page.getByRole('button', { name: role === 'editor' ? "Увійти як редактор" : "Увійти як журналіст", exact: true }).click();
  await page.getByRole('navigation', { name: "Кроки роботи RuANAL" }).waitFor();
}
async function api(context, method, path, body) {
  const session = await (await context.request.get(`${base}/api/session`)).json();
  const response = await context.request.fetch(`${base}${path}`, { method,
    ...(body ? { data: body } : {}), headers: { 'X-CSRF-Token': session.csrf_token } });
  assert.equal(response.status(), 200, `${method} ${path}: ${response.status()} ${await response.text()}`);
  return response.json();
}
async function shot(page, name) {
  await page.screenshot({ path: `${output}/${name}.png` }); results.screenshots.push(`${name}.png`);
}
async function noOverflow(page, name) {
  const size = await page.evaluate(() => ({ viewport: window.innerWidth, document: document.documentElement.scrollWidth }));
  assert.ok(size.document <= size.viewport + 1, JSON.stringify(size)); checked(name, size);
}
async function details(page, prefix) { await page.locator('summary').filter({ hasText: prefix }).first().click(); }

try {
  const editorContext = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  editor = await editorContext.newPage(); editor.on('pageerror', error => errors.push(error.message));
  await login(editor, 'editor');
  const capability = await api(editorContext, 'GET', '/api/editor/ai/status');
  assert.equal(capability.mode, 'demo'); assert.equal(capability.live_model_connected, false);
  assert.equal((await api(editorContext, 'GET', '/api/editor/cases')).items.length, 0);
  await editor.getByRole('button', { name: "Відкрити навчальний приклад", exact: true }).click();
  await editor.locator('.material-entry').first().waitFor();
  await noOverflow(editor, 'desktop_feed_no_horizontal_overflow');
  await shot(editor, '01-select-message');
  await editor.locator('.material-entry').filter({ hasText: 'Місцевий огляд' }).first()
    .getByRole('button', { name: "Переглянути навчальний приклад", exact: true }).click();
  await editor.getByRole('heading', { name: "Що стверджують?", exact: true }).waitFor();
  let value = (await api(editorContext, 'GET', '/api/editor/cases')).items[0];
  value = await api(editorContext, 'GET', `/api/editor/cases/${value.id}`);
  const firstJob = (await api(editorContext, 'GET', `/api/editor/cases/${value.id}/analysis`)).job;
  assert.equal(value.origin_stream, 'ua'); assert.equal(firstJob.status, 'succeeded');
  assert.ok(value.draft.claims.every(item => item.verdict === 'unverified'));
  assert.equal(value.publication_status, 'unpublished');
  checked('ua_one_action_prepares_proposals_without_auto_editorial_decision', { proposals: firstJob.result.claims.length });
  assert.equal(await editor.getByRole('textbox').count(), 0, 'Manual forms should be closed initially.');
  checked('prepared_review_has_no_exposed_manual_text_fields');
  await editor.locator('.analysis-proposal-heading').scrollIntoViewIfNeeded();
  await shot(editor, '02-prepared-investigation');
  const apply = editor.getByRole('button', { name: "Зберегти перевірене", exact: true });
  assert.equal(await apply.isDisabled(), true);
  await editor.getByRole('button', { name: "Вибрати дописи цієї події", exact: true }).click();
  const review = editor.getByRole('checkbox', { name: "Я перевірив цей висновок і його підстави", exact: true });
  assert.equal(await review.count(), 5);
  assert.equal(await apply.isDisabled(), true);
  await editor.setViewportSize({ width: 390, height: 844 });
  await editor.locator('.analysis-claim').filter({ has: editor.getByRole('heading', { name: firstJob.result.claims.find(claim => claim.sources.some(source => source.message_id === 'I02')).text, exact: true }) }).first().scrollIntoViewIfNeeded();
  await noOverflow(editor, 'mobile_prepared_review_390_no_overflow');
  const grids = await editor.locator('.analysis-source-versions').evaluateAll(nodes => nodes.map(node => getComputedStyle(node).gridTemplateColumns));
  assert.ok(grids.every(layout => !layout.trim().includes(' ')), JSON.stringify(grids));
  checked('mobile_ru_ua_quotes_stacked_in_same_claim');
  await shot(editor, '03-mobile-claim-review');
  await editor.setViewportSize({ width: 1440, height: 1000 });
  for (let index = 0; index < await review.count(); index++) await review.nth(index).check();
  await apply.click();
  await editor.getByRole('button', { name: "Погодити перевірку", exact: true }).waitFor();
  value = await api(editorContext, 'GET', `/api/editor/cases/${value.id}`);
  assert.equal(value.draft.claims.length, 5);
  assert.ok(value.draft.claims.every(item => ['unsupported', 'insufficient'].includes(item.verdict)));
  checked('selected_materials_and_individually_reviewed_findings_applied_without_typing', { typed_fields_for_case: 0 });
  await editor.getByRole('button', { name: "Погодити перевірку", exact: true }).click();
  await editor.getByRole('button', { name: "Опублікувати для журналістів", exact: true }).click();
  await editor.getByRole('button', { name: "Створити чернетку статті", exact: true }).waitFor();
  value = await api(editorContext, 'GET', `/api/editor/cases/${value.id}`);
  assert.equal(value.publication_status, 'published');
  checked('ui_separate_approval_and_publication');

  await editor.getByRole('button', { name: "Дописи", exact: true }).click();
  await editor.locator('.material-entry').first().waitFor();
  await editor.getByRole('combobox', { name: /^Стрічка/ }).selectOption('ru');
  await editor.locator('.material-entry').filter({ hasText: 'Сводка Север' }).first()
    .getByRole('button', { name: "Переглянути навчальний приклад", exact: true }).click();
  await editor.getByRole('region', { name: "Вибір наявної перевірки" }).waitFor();
  assert.equal((await api(editorContext, 'GET', '/api/editor/cases')).items.length, 1);
  checked('ru_entry_proposes_existing_episode_without_silent_merge');
  await editor.getByRole('button', { name: "Створити окрему перевірку", exact: true }).click();
  await editor.getByRole('heading', { name: "Що стверджують?", exact: true }).waitFor();
  const ruCase = (await api(editorContext, 'GET', '/api/editor/cases')).items.find(item => item.id !== value.id);
  assert.equal(ruCase.origin_stream, 'ru');
  const ruJob = (await api(editorContext, 'GET', `/api/editor/cases/${ruCase.id}/analysis`)).job;
  assert.equal(ruJob.status, 'succeeded'); assert.equal(ruJob.result.claims.length, 5);
  checked('explicit_separate_ru_entry_prepares_grounded_proposals');
  await editor.getByRole('button', { name: "Вибрати дописи цієї події", exact: true }).click();
  const firstRuClaim = editor.locator('.analysis-claim').first();
  const firstRuCheck = firstRuClaim.getByRole('checkbox', { name: "Я перевірив цей висновок і його підстави", exact: true });
  await firstRuCheck.check();
  await firstRuClaim.getByRole('button', { name: "Виправити висновок", exact: true }).click();
  const editedExplanation = 'Редактор уточнив межі: навчальний текстовий опис сам по собі не підтверджує подію на відеозаписі.';
  await firstRuClaim.getByRole('textbox', { name: /^Обґрунтування висновку/ }).fill(editedExplanation);
  assert.equal(await firstRuCheck.isChecked(), false);
  assert.equal(await firstRuCheck.isDisabled(), true);
  await editor.setViewportSize({ width: 390, height: 844 });
  await firstRuClaim.locator('.analysis-claim-edit').evaluate(node => node.scrollIntoView({ block: 'start' }));
  await noOverflow(editor, 'mobile_inline_correction_no_horizontal_overflow');
  await shot(editor, '03b-mobile-inline-correction');
  await firstRuClaim.getByRole('button', { name: "Готово", exact: true }).click();
  await firstRuCheck.check();
  await editor.getByRole('button', { name: "Зберегти перевірене", exact: true }).click();
  await editor.getByRole('button', { name: "Погодити перевірку", exact: true }).waitFor();
  const corrected = await api(editorContext, 'GET', `/api/editor/cases/${ruCase.id}`);
  assert.equal(corrected.draft.claims.length, 1);
  assert.equal(corrected.draft.claims[0].explanation, editedExplanation);
  const unchangedPlan = (await api(editorContext, 'GET', `/api/editor/analysis-jobs/${ruJob.id}`)).job;
  assert.equal(unchangedPlan.result.claims[0].explanation, ruJob.result.claims[0].explanation);
  checked('ui_inline_correction_requires_fresh_review_and_preserves_original_model_plan');
  await editor.setViewportSize({ width: 1440, height: 1000 });

  const journalistContext = await browser.newContext({ viewport: { width: 390, height: 844 } });
  writer = await journalistContext.newPage(); writer.on('pageerror', error => errors.push(error.message));
  await login(writer, 'journalist');
  await writer.locator('.event-list-item').filter({ hasText: value.title }).click();
  await writer.getByRole('button', { name: "Створити чернетку статті", exact: true }).waitFor();
  assert.ok(!(await writer.locator('body').innerText()).includes('EDITOR_ONLY_'));
  await noOverflow(writer, 'mobile_published_investigation_no_overflow');
  await shot(writer, '04-journalist-investigation');
  for (const path of ['/api/editor/raw/I01', `/api/editor/analysis-jobs/${firstJob.id}`]) {
    const response = await journalistContext.request.get(`${base}${path}`);
    assert.equal(response.status(), 403); assert.match(response.headers()['cache-control'], /no-store/);
  }
  checked('journalist_direct_raw_and_ai_job_requests_denied');
  await writer.getByRole('button', { name: "Створити чернетку статті", exact: true }).click();
  await writer.getByLabel("Робочий заголовок статті", { exact: true }).waitFor();
  await noOverflow(writer, 'mobile_article_editor_no_overflow');
  await shot(writer, '05-editable-article');
  const title = 'Навчальна стаття: що підтверджують наявні відомості';
  await writer.getByLabel("Робочий заголовок статті", { exact: true }).fill(title);
  await writer.getByRole('button', { name: "Зберегти текст", exact: true }).click();
  await writer.getByText("Текст збережено. Змінені фрагменти потребують перевірки.", { exact: true }).waitFor();
  await writer.getByRole('button', { name: "Передати редактору", exact: true }).click();
  await writer.getByText("Статтю передано редактору.", { exact: true }).waitFor();
  let article = (await api(journalistContext, 'GET', '/api/journalist/articles')).items.find(item => item.title === title);
  assert.equal(article.review_status, 'in_review'); checked('journalist_generated_edited_saved_and_submitted_article');

  await editor.getByRole('button', { name: "Стаття", exact: true }).click();
  await editor.locator('.article-list-entry').filter({ hasText: title }).getByRole('button', { name: "Відкрити статтю", exact: true }).click();
  await editor.getByLabel("Робочий заголовок статті", { exact: true }).waitFor();
  const verdicts = editor.getByRole('combobox', { name: /^Перевірка формулювання та підстав/ });
  for (let index = 0; index < await verdicts.count(); index++) {
    await verdicts.nth(index).selectOption('reviewed');
    await editor.getByRole('textbox', { name: /^Обґрунтування перевірки редактора/ }).nth(index).fill('Перевірено дозволені підстави, походження тверджень і межі навчальної статті.');
  }
  await editor.getByRole('button', { name: "Зберегти перевірку й коментар", exact: true }).click();
  await editor.getByText("Перевірку редактора збережено.", { exact: true }).waitFor();
  const reviewNote = 'Коментар автору: збережіть різницю між відсутністю підтвердження та спростуванням.';
  await editor.getByRole('textbox', { name: /^Коментар до статті/ }).fill(reviewNote);
  assert.equal(await editor.getByRole('button', { name: "Дописи", exact: true }).isDisabled(), true);
  assert.equal(await editor.getByRole('button', { name: "Зберегти перевірку й коментар", exact: true }).isEnabled(), true);
  await editor.getByRole('button', { name: "Зберегти перевірку й коментар", exact: true }).click();
  await editor.getByText("Перевірку редактора збережено.", { exact: true }).waitFor();
  await editor.getByRole('button', { name: "Погодити версію статті", exact: true }).click();
  await editor.getByText("Редактор погодив цю версію статті.", { exact: true }).waitFor();
  article = (await api(editorContext, 'GET', `/api/editor/articles/${article.id}`)).article;
  assert.equal(article.effective_approved, true);
  assert.equal(article.review_note, reviewNote);
  checked('editor_comment_only_change_is_protected_and_saved');
  checked('independent_specific_article_version_approval', { version: article.working_version });

  await journalistContext.setOffline(true);
  await writer.getByRole('heading', { name: "Немає з’єднання", exact: true }).waitFor();
  assert.equal(await writer.locator('.article-editor').count(), 0);
  assert.ok(!(await writer.locator('body').innerText()).includes(title));
  checked('offline_removes_open_article');
  await journalistContext.setOffline(false);
  await writer.getByLabel("Робочий заголовок статті", { exact: true }).waitFor();
  const storage = await writer.evaluate(async () => ({ local: localStorage.length, session: sessionStorage.length,
    indexed: (await indexedDB.databases()).length, workers: (await navigator.serviceWorker.getRegistrations()).length }));
  assert.deepEqual(storage, { local: 0, session: 0, indexed: 0, workers: 0 });
  checked('online_revalidates_without_browser_persistent_storage', storage);
  value = await api(editorContext, 'GET', `/api/editor/cases/${value.id}`);
  await api(editorContext, 'POST', `/api/editor/cases/${value.id}/revoke`, { expected_version: value.working_version, reason: 'Навчальна перевірка відкликання підстави після перевірки в браузері.' });
  await writer.locator('.gate-page').waitFor({ timeout: 20000 });
  assert.equal(await writer.locator('.article-editor').count(), 0);
  const withdrawn = await journalistContext.request.get(`${base}/api/journalist/articles/${article.id}`);
  assert.equal(withdrawn.status(), 410);
  checked('withdrawing_ground_closes_dependent_article_and_server_delivery');
  await shot(writer, '06-withdrawn-ground');
  await writer.goto('about:blank'); await writer.goBack();
  await writer.getByRole('navigation', { name: "Кроки роботи RuANAL" }).waitFor();
  assert.ok(!(await writer.locator('body').innerText()).includes(title));
  checked('back_does_not_restore_withdrawn_article');
  assert.deepEqual(errors, [], 'Browser runtime errors occurred');
  checked('no_browser_runtime_errors'); results.passed = true;
  await writeFile(`${output}/observed.json`, JSON.stringify(results, null, 2));
  console.log(JSON.stringify({ passed: true, checks: results.checks.length, output }));
} catch (error) {
  results.passed = false; results.error = String(error); results.browser_errors = errors;
  if (editor) { await shot(editor, 'failure-editor').catch(() => {}); await writeFile(`${output}/failure-editor.txt`, await editor.locator('body').innerText()).catch(() => {}); }
  if (writer) await shot(writer, 'failure-journalist').catch(() => {});
  await writeFile(`${output}/observed.json`, JSON.stringify(results, null, 2));
  throw error;
} finally { await browser.close(); }
