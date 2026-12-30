import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { isDiscarded } from './api.js';
import { Badge, Button, EmptyState, ErrorNotice, formatDate, Icon, LoadingState, Notice } from './ui.jsx';
import { CaseDocument, CaseStatus, newId, SourceLabel } from './caseUi.jsx';
import CaseReview, { RawMessage } from './CaseReview.jsx';
import useProtectedCollection from './useProtectedCollection.js';
import AnalysisReview, { AnalysisAvailability, analysisActionLabel } from './AnalysisReview.jsx';

export function MaterialFeed({ api, demoMode, assistant, onOpenCase }) {
  const [feed, setFeed] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState('');
  const [stream, setStream] = useState('');
  const [search, setSearch] = useState('');
  const [choice, setChoice] = useState(null);
  const [collector, setCollector] = useState(null);
  const [collectorError, setCollectorError] = useState(null);
  const [collectorLoading, setCollectorLoading] = useState(true);
  const [dataScope, setDataScope] = useState(null);
  const [importNotice, setImportNotice] = useState('');
  const collectorController = useRef(null);
  const collectorEpoch = useRef(0);
  const alive = useRef(true);
  const generation = useRef(0);
  const controller = useRef(null);
  const reload = useCallback(async () => {
    controller.current?.abort();
    const request = new AbortController(); controller.current = request;
    const epoch = ++generation.current;
    setLoading(true); setError(null);
    try { const result = await api('/api/editor/casework/feed', { signal: request.signal }); if (alive.current && epoch === generation.current) setFeed(result); }
    catch (problem) { if (alive.current && epoch === generation.current && !isDiscarded(problem)) setError(problem); }
    finally { if (alive.current && epoch === generation.current) setLoading(false); }
  }, [api]);
  const loadCollectorStatus = useCallback(async () => {
    collectorController.current?.abort(); const request = new AbortController(); collectorController.current = request;
    const current = ++collectorEpoch.current; setCollectorLoading(true); setCollectorError(null);
    try { const result = await api('/api/editor/casework/collector/status', { signal: request.signal }); if (alive.current && current === collectorEpoch.current) setCollector(result); }
    catch (problem) { if (alive.current && current === collectorEpoch.current && !isDiscarded(problem)) { setCollector(null); setCollectorError(problem); } }
    finally { if (alive.current && current === collectorEpoch.current) setCollectorLoading(false); }
  }, [api]);
  useEffect(() => { alive.current = true; reload(); loadCollectorStatus(); return () => { alive.current = false; generation.current += 1; collectorEpoch.current += 1; controller.current?.abort(); collectorController.current?.abort(); }; }, []);
  async function importWorking() {
    if (!collector?.enabled || !collector.available || busy) return;
    setBusy('collector'); setError(null); setImportNotice('');
    try {
      const result = await api('/api/editor/casework/collector/import', { method: 'POST', body: {} });
      if (!alive.current) return;
      setFeed(result); setDataScope('working'); setSearch('');
      const imported = result.import;
      if (imported) {
        const limited = Object.values(imported.streams || {}).some((entry) => entry.truncated);
        const skipped = Object.values(imported.streams || {}).reduce((count, entry) => count + Number(entry.skipped_without_text || 0), 0);
        setImportNotice(`Додано дописів: ${imported.inserted_messages ?? 0}. Уже отримано раніше: ${imported.duplicate_messages ?? 0}. Пропущено дописів без тексту: ${skipped}.${limited ? ' Отримано обмежену вибірку. У джерелах є раніші дописи.' : ''}`);
      }
      if (!result.items) await reload();
      await loadCollectorStatus();
    } catch (problem) { if (alive.current && !isDiscarded(problem)) setError(problem); }
    finally { if (alive.current) setBusy(''); }
  }
  async function importStage(stage) {
    setBusy(stage); setError(null); setImportNotice('');
    try { const result = await api('/api/editor/casework/demo/import', { method: 'POST', body: { stage } }); if (!alive.current) return; setFeed(result); setDataScope('demo'); if (!result?.items) await reload(); }
    catch (problem) { if (alive.current && !isDiscarded(problem)) setError(problem); }
    finally { if (alive.current) setBusy(''); }
  }
  async function start(message, createSeparate = false, commandKey = newId('start'), prepare = Boolean(assistant.value?.available)) {
    setBusy(message.id); setError(null);
    try {
      const result = await api('/api/editor/cases/from-message', { method: 'POST', body: { message_id: message.id, idempotency_key: commandKey, create_separate: createSeparate } });
      if (!alive.current) return;
      if (result.requires_choice) setChoice({ message, key: commandKey, suggestions: result.suggestions || [], prepare });
      else if (result.case?.id) { setChoice(null); onOpenCase(result.case.id, prepare); }
    } catch (problem) { if (alive.current && !isDiscarded(problem)) setError(problem); }
    finally { if (alive.current) setBusy(''); }
  }
  const allItems = feed?.items || [];
  const hasWorking = allItems.some((message) => !message.synthetic);
  const hasDemo = allItems.some((message) => message.synthetic);
  const scope = dataScope || (hasWorking || collector?.enabled ? 'working' : 'demo');
  const items = useMemo(() => allItems.filter((message) => scope === 'demo' ? message.synthetic : !message.synthetic), [allItems, scope]);
  const visible = useMemo(() => items.filter((message) => (!stream || message.stream === stream) && `${message.source_name} ${message.raw_text} ${(message.claims || []).map((claim) => claim.text).join(' ')}`.toLocaleLowerCase('uk-UA').includes(search.trim().toLocaleLowerCase('uk-UA'))), [items, stream, search]);
  const status = feed?.source_status;
  return <main className="workspace case-workspace" id="workspace-main">
    <section className="workspace-heading"><div><div className="eyebrow">Крок 1 із 3</div><h1>Оберіть допис для перевірки</h1><p>Оберіть допис. Знайдемо пов’язані повідомлення та підготуємо перевірку тверджень.</p><AnalysisAvailability assistant={assistant} /></div><div className="workspace-heading-actions">{collector?.enabled && <Button icon="refresh" loading={busy === 'collector'} disabled={busy || !collector.available} onClick={importWorking}>Отримати свіжі дописи</Button>}<Button icon="refresh" loading={loading} onClick={reload} disabled={busy}>Оновити стрічку</Button></div></section>
    <ErrorNotice error={error} />{importNotice && <Notice kind="success" onDismiss={() => setImportNotice('')}>{importNotice}</Notice>}
    <div className="collector-status">{collectorLoading ? <span className="small muted" role="status">Перевіряємо налаштування джерел…</span> : collectorError ? <><span>Не вдалося перевірити підключення джерел.</span><Button disabled={busy} onClick={loadCollectorStatus}>Перевірити стан джерел</Button></> : collector?.enabled ? <><span className={`health-dot ${collector.live_verified ? 'live' : ''}`} /><span>{collector.message || (collector.live_verified ? 'Отримання дописів перевірено.' : 'Підключення налаштовано. Отримання дописів ще не перевірено.')}{collector.last_import_at && <span className="collector-last-import"> Останнє отримання: {formatDate(collector.last_import_at)}</span>}</span></> : <details><summary>Робочі джерела не підключені</summary><p>{collector?.message || 'Джерела підключає адміністратор. Навчальний приклад доступний окремо.'}</p><Button disabled={busy} onClick={loadCollectorStatus}>Перевірити стан джерел</Button></details>}</div>
    {(hasWorking && hasDemo || demoMode && collector?.enabled) && <div className="feed-dataset-choice"><label className="field-label">Показувати<select value={scope} onChange={(event) => { setDataScope(event.target.value); setSearch(''); }}><option value="working">Робочі дописи RuANAL</option><option value="demo">Навчальний приклад</option></select></label><p className="small muted">{scope === 'demo' ? 'Усі показані дописи вигадані.' : 'Робочі дописи. Отримання не змінює даних у джерелах.'}</p></div>}
    {demoMode && <details className="feed-tools"><summary>Навчальні дані та джерела</summary><p className="small">Вигадані дописи показують шлях до статті. Справжнього відеофайла немає.</p>{status && <p className="small muted">{typeof status === 'string' ? status : status.message || status.description}</p>}<div className="case-sticky-actions"><Button icon="upload" onClick={() => importStage('initial')} loading={busy === 'initial'} disabled={busy}>Оновити навчальний приклад</Button><Button disabled={busy || !hasDemo} loading={busy === 'late'} onClick={() => importStage('late')}>Додати пізніше уточнення</Button></div></details>}
    {!demoMode && !collectorLoading && !collector?.enabled && status && <p className="small muted">{typeof status === 'string' ? status : status.message || status.description}</p>}
    {choice && <section className="case-panel" role="region" aria-label="Вибір наявної перевірки"><h2>Схожу подію вже перевіряють</h2><p>Відкрийте наявну перевірку або створіть окрему.</p>{choice.suggestions.map((entry) => <div className="case-suggestion" key={entry.id}><h3>{entry.title}</h3><p className="small">{entry.reason}</p><Button variant="primary" disabled={busy} onClick={() => onOpenCase(entry.id)}>Відкрити цю перевірку</Button></div>)}<div className="case-sticky-actions"><Button disabled={busy} onClick={() => start(choice.message, true, choice.key, choice.prepare)}>Створити окрему перевірку</Button><Button disabled={busy} onClick={() => setChoice(null)}>Закрити вибір</Button></div></section>}
    {items.length > 0 && <div className="case-filters"><label className="field-label">Стрічка<select value={stream} onChange={(event) => setStream(event.target.value)}><option value="">RU та UA — усі дописи</option><option value="ru">RU</option><option value="ua">UA</option></select></label><label className="field-label">Пошук дописів<input type="search" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Джерело, твердження чи місце" autoComplete="off" /></label></div>}
    {loading && !feed ? <LoadingState label="Завантажуємо матеріали…" /> : <div className="material-list">{visible.map((message) => <article className="material-entry" key={message.id}><SourceLabel source={message} /><h2>{message.title || message.claims?.[0]?.text || `Допис ${message.id}`}</h2><p>{message.raw_text?.slice(0, 360)}{message.raw_text?.length > 360 ? '…' : ''}</p><RawMessage message={message} /><div className="material-entry-footer"><Button variant="primary" icon="search" disabled={Boolean(busy) || assistant.loading} loading={busy === message.id} onClick={() => start(message)}>{assistant.value?.available ? analysisActionLabel(assistant.value) : 'Перевірити вручну'}</Button>{(message.related_cases || []).map((entry) => <Button disabled={busy} key={entry.id} onClick={() => onOpenCase(entry.id)}>Відкрити пов’язану перевірку</Button>)}</div></article>)}</div>}
    {!loading && !visible.length && <EmptyState title={items.length ? 'Дописів за цим запитом немає' : scope === 'demo' && demoMode ? 'Спробуйте навчальний приклад' : 'Робочих дописів ще немає'} action={!items.length && scope === 'demo' && demoMode ? <Button icon="upload" variant="primary" onClick={() => importStage('initial')} loading={busy === 'initial'} disabled={busy}>Відкрити навчальний приклад</Button> : undefined}>{items.length ? 'Змініть запит або виберіть обидві стрічки.' : scope === 'demo' && demoMode ? 'Оберіть допис, перевірте запропоновані висновки й створіть чернетку статті. Усі дані вигадані.' : collector?.available ? 'Натисніть «Отримати свіжі дописи», щоб завантажити останні повідомлення RU та UA.' : 'Після підключення джерел тут з’являться робочі дописи.'}</EmptyState>}
  </main>;

}

export function EditorCases({ api, initialId, onNavigate, onDirtyChange, assistant, analysisRequest, onAnalysisConsumed, onOpenArticle, onAccessProblem }) {
  const [items, setItems] = useState([]);
  const [selectedId, setSelectedId] = useState(initialId || null);
  const [value, setValue] = useState(null);
  const [listLoading, setListLoading] = useState(true);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState('');
  const [notice, setNotice] = useState('');
  const [caseDirty, setCaseDirty] = useState(false);
  const [assistantDirty, setAssistantDirty] = useState(false);
  const [presentation, setPresentation] = useState('loading');
  const dirty = caseDirty || assistantDirty;
  const alive = useRef(true);
  const epoch = useRef(0);
  const controller = useRef(null);
  const selectedRef = useRef(initialId || null);
  const articleCommand = useRef(null);
  const region = useRef(null);
  useEffect(() => { onDirtyChange(dirty); }, [dirty]);
  const loadList = useCallback(async () => {
    setListLoading(true);
    try { const result = await api('/api/editor/cases'); if (alive.current) setItems(result.items || []); }
    catch (problem) { if (alive.current && !isDiscarded(problem)) setError(problem); }
    finally { if (alive.current) setListLoading(false); }
  }, [api]);
  const open = useCallback(async (id) => {
    controller.current?.abort(); const currentController = new AbortController(); controller.current = currentController;
    const current = ++epoch.current;
    selectedRef.current = id; setSelectedId(id); setValue(null); setLoading(Boolean(id)); setError(null); setNotice(''); setCaseDirty(false); setAssistantDirty(false); setPresentation('loading'); onDirtyChange(false); onNavigate(id);
    if (!id) return;
    try {
      const result = await api(`/api/editor/cases/${encodeURIComponent(id)}`, { signal: currentController.signal });
      if (alive.current && current === epoch.current) { setValue(result); window.requestAnimationFrame(() => { region.current?.focus({ preventScroll: true }); if (window.innerWidth < 920) region.current?.scrollIntoView?.({ block: 'start' }); }); return result; }
    } catch (problem) { if (alive.current && current === epoch.current && !isDiscarded(problem)) setError(problem); }
    finally { if (alive.current && current === epoch.current) setLoading(false); }
  }, [api, onDirtyChange, onNavigate]);
  // Refresh for a retry without unmounting the job panel or discarding its command.
  const reloadForAnalysis = useCallback(async () => {
    const id = selectedRef.current; const current = epoch.current;
    if (!id) return null;
    const result = await api(`/api/editor/cases/${encodeURIComponent(id)}`, { signal: controller.current?.signal });
    if (!alive.current || current !== epoch.current) return null;
    setValue(result); return result;
  }, [api]);
  useEffect(() => { alive.current = true; loadList(); if (initialId) open(initialId); return () => { alive.current = false; epoch.current += 1; controller.current?.abort(); onDirtyChange(false); }; }, []);
  async function mutate(label, path, options) {
    const current = epoch.current; setBusy(label); setError(null); setNotice('');
    try {
      const result = await api(path, options);
      if (!alive.current || current !== epoch.current) return;
      setValue(result); setCaseDirty(false); onDirtyChange(assistantDirty);
      setNotice(({ save: 'Перевірку збережено.', link: 'Рішення про зв’язок збережено.', search: 'Знайдені зв’язки доступні в докладній перевірці.', approve: 'Версію погоджено. Далі — публікація для журналіста.', publish: 'Перевірку опубліковано. Можна створити статтю.', revoke: 'Перевірку відкликано. Доступ до залежних статей закрито.' })[label] || 'Зміни збережено.');
      await loadList();
    } catch (problem) { if (alive.current && current === epoch.current && !isDiscarded(problem)) setError(problem); }
    finally { if (alive.current && current === epoch.current) setBusy(''); }
  }
  function applied(result) {
    setValue(result); setCaseDirty(false); setAssistantDirty(false); onDirtyChange(false); setPresentation('applied');
    setNotice('Перевірені пропозиції збережено. Погодьте їх після остаточної перевірки.'); loadList();
  }
  async function prepareArticle() {
    if (!value || dirty || busy) return;
    if (!articleCommand.current || articleCommand.current.case_id !== value.id || articleCommand.current.case_revision !== value.published_version) articleCommand.current = { case_id: value.id, case_revision: value.published_version, idempotency_key: newId('article') };
    const current = epoch.current; setBusy('article'); setError(null);
    try { const result = await api('/api/editor/articles', { method: 'POST', body: articleCommand.current }); if (alive.current && current === epoch.current && result.article?.id) onOpenArticle(result.article.id); }
    catch (problem) { if (alive.current && current === epoch.current && !isDiscarded(problem)) setError(problem); }
    finally { if (alive.current && current === epoch.current) setBusy(''); }
  }
  const assistantFirst = !['manual', 'applied'].includes(presentation);
  const review = value ? <CaseReview key={`${value.id}-${value.working_version}`} value={value} busy={busy || (assistantDirty ? 'analysis_selection' : '')} onMutation={mutate} onRefresh={() => open(value.id)} onDirtyChange={setCaseDirty} onOpenRelated={open} onPrepareArticle={prepareArticle} api={api} /> : null;
  return <main className="workspace case-workspace case-editor-workspace" id="workspace-main">
    <section className="workspace-heading"><div><div className="eyebrow">Крок 2 із 3</div><h1>Перевірка</h1><p>Ви вирішуєте, які дописи пов’язані та які висновки обґрунтовані.</p></div><Button icon="refresh" disabled={busy || dirty} loading={listLoading} onClick={loadList}>Оновити список</Button></section>
    <details className="case-picker" key={selectedId ? 'selected' : 'list'} open={!selectedId}><summary>{selectedId ? 'Інші перевірки' : 'Виберіть перевірку'} · {items.length}</summary><div className="event-list">{items.map((entry) => <button type="button" className={`event-list-item ${entry.id === selectedId ? 'selected' : ''}`} key={entry.id} onClick={() => open(entry.id)} disabled={busy || dirty} aria-current={entry.id === selectedId ? 'true' : undefined}><div className="event-list-topline"><span>Почато з {entry.origin_stream?.toUpperCase() || 'джерела'}</span></div><h3>{entry.title}</h3><CaseStatus value={entry} /></button>)}</div>{!listLoading && !items.length && <p className="sidebar-empty">Оберіть початковий допис на кроці «Дописи».</p>}</details>
    <section className="review-content" ref={region} tabIndex="-1" aria-label="Перевірка вибраної події"><ErrorNotice error={error} />{notice && <Notice kind="success" onDismiss={() => setNotice('')}>{notice}</Notice>}
      {loading ? <LoadingState label="Відкриваємо перевірку…" /> : value ? <>
        <AnalysisReview key={value.id} api={api} value={value} assistant={assistant} autoStart={analysisRequest?.caseId === value.id ? analysisRequest.key : null} onAutoStartConsumed={onAnalysisConsumed} disabled={Boolean(busy || caseDirty)} onApplied={applied} onReloadCase={reloadForAnalysis} onDirtyChange={setAssistantDirty} onPresentationChange={setPresentation} onAccessProblem={onAccessProblem} />
        {assistantFirst ? <details className="manual-dossier case-panel"><summary>Збережена перевірка й ручне редагування</summary>{review}</details> : review}
      </> : <EmptyState title="Виберіть перевірку або почніть із допису">Дописи RU та UA доступні на першому кроці.</EmptyState>}
    </section>
  </main>;
}

export function JournalistCases({ api, config, initialId, onNavigate, onOpenArticle, onAccessProblem }) {
  const collection = useProtectedCollection({ api, config, listPath: '/api/journalist/cases', detailPath: '/api/journalist/cases', resourceKey: 'case', initialId, onNavigate, onAccessProblem });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [search, setSearch] = useState('');
  const alive = useRef(true);
  const command = useRef(null);
  useEffect(() => () => { alive.current = false; }, []);
  const shown = collection.entries.filter((entry) => `${entry.title} ${entry.summary || ''}`.toLocaleLowerCase('uk-UA').includes(search.toLocaleLowerCase('uk-UA')));
  async function createArticle() {
    const value = collection.document;
    if (!value) return;
    if (!command.current || command.current.case_id !== value.id || command.current.case_revision !== value.revision) command.current = { case_id: value.id, case_revision: value.revision, idempotency_key: newId('article') };
    setBusy(true); setError(null);
    try { const result = await api('/api/journalist/articles', { method: 'POST', body: command.current }); if (alive.current && result.article?.id) onOpenArticle(result.article.id); }
    catch (problem) { if (!alive.current || isDiscarded(problem)) return; if ([403, 409, 410].includes(problem.status)) collection.fail(problem); else setError(problem); }
    finally { if (alive.current) setBusy(false); }
  }
  return <main className="workspace case-workspace" id="workspace-main"><section className="workspace-heading"><div><div className="eyebrow">Підстави для статті</div><h1>Погоджені перевірки</h1><p>Прочитайте висновки й обмеження, потім створіть чернетку статті.</p></div><Button icon="refresh" loading={collection.listLoading} onClick={() => collection.refresh(true)}>Оновити список</Button></section><div className="case-flow-hint"><Icon name="document" size={19} /><span>Відкрийте перевірку → створіть чернетку статті → відредагуйте й передайте редактору.</span></div><div className="workspace-grid"><aside className="event-sidebar" aria-label="Погоджені перевірки"><div className="sidebar-heading"><h2>Події</h2><span>{collection.entries.length}</span></div><label className="search-field"><Icon name="search" size={17} /><input type="search" aria-label="Пошук перевірок" placeholder="Подія чи твердження" value={search} onChange={(event) => setSearch(event.target.value)} /></label><div className="event-list">{shown.map((entry) => <button className={`event-list-item ${entry.id === collection.selectedId ? 'selected' : ''}`} type="button" key={entry.id} onClick={() => { setError(null); collection.open(entry.id); }}><div className="event-list-topline"><span>{entry.location || 'Місце не встановлено'}</span><span>v{entry.revision}</span></div><h3>{entry.title}</h3><p className="list-summary">{entry.summary}</p><Badge tone="success">Опублікована перевірка</Badge></button>)}</div>{!collection.listLoading && !shown.length && <p className="sidebar-empty">{search ? 'Перевірок за цим запитом немає.' : 'Редакція ще не опублікувала доступних перевірок.'}</p>}</aside><section className="review-content" aria-label="Вибрана перевірка"><ErrorNotice error={collection.error || error} />{collection.loading ? <LoadingState label="Перевіряємо доступ…" /> : collection.document ? <><div className="connection-strip"><span className="health-dot live" /><span>Доступ підтверджено</span><time dateTime={collection.checkedAt || undefined}>{formatDate(collection.checkedAt)}</time></div><CaseDocument value={collection.document}><Button variant="primary" icon="document" onClick={createArticle} loading={busy}>Створити чернетку статті</Button><p className="field-hint">Текст спиратиметься на цю опубліковану версію й збережеться окремо.</p></CaseDocument></> : <EmptyState title="Відкрийте перевірку для підготовки статті">Усередині — твердження, підстави, висновки й невирішені питання.</EmptyState>}</section></div></main>;
}
