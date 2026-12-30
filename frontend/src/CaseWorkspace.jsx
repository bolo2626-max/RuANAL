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
        setImportNotice(`Добавлено материалов: ${imported.inserted_messages ?? 0}. Уже получено ранее: ${imported.duplicate_messages ?? 0}. Пропущено публикаций без текста: ${skipped}.${limited ? ' Получена ограниченная выборка; в источниках есть более ранние материалы.' : ''}`);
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
  const visible = useMemo(() => items.filter((message) => (!stream || message.stream === stream) && `${message.source_name} ${message.raw_text} ${(message.claims || []).map((claim) => claim.text).join(' ')}`.toLocaleLowerCase('ru').includes(search.trim().toLocaleLowerCase('ru'))), [items, stream, search]);
  const status = feed?.source_status;
  return <main className="workspace case-workspace" id="workspace-main">
    <section className="workspace-heading"><div><div className="eyebrow">Шаг 1 из 3</div><h1>С чего начнём разбор?</h1><p>Выберите сообщение из RU или UA. Помощник подготовит его к вашей проверке.</p><AnalysisAvailability assistant={assistant} /></div><div className="workspace-heading-actions">{collector?.enabled && <Button icon="refresh" loading={busy === 'collector'} disabled={busy || !collector.available} onClick={importWorking}>Получить свежие материалы</Button>}<Button icon="refresh" loading={loading} onClick={reload} disabled={busy}>Обновить ленту</Button></div></section>
    <ErrorNotice error={error} />{importNotice && <Notice kind="success" onDismiss={() => setImportNotice('')}>{importNotice}</Notice>}
    <div className="collector-status">{collectorLoading ? <span className="small muted" role="status">Проверяем настройку источников…</span> : collectorError ? <><span>Не удалось проверить подключение источников.</span><Button disabled={busy} onClick={loadCollectorStatus}>Проверить статус источников</Button></> : collector?.enabled ? <><span className={`health-dot ${collector.live_verified ? 'live' : ''}`} /><span>{collector.message || (collector.live_verified ? 'Рабочий импорт проверен.' : 'Настройка готова, рабочий импорт ещё не проверен.')}{collector.last_import_at && <span className="collector-last-import"> Последнее получение: {formatDate(collector.last_import_at)}</span>}</span></> : <details><summary>Рабочие источники не подключены</summary><p>{collector?.message || 'Подключение настраивает администратор. Учебный набор доступен отдельно.'}</p><Button disabled={busy} onClick={loadCollectorStatus}>Проверить статус источников</Button></details>}</div>
    {(hasWorking && hasDemo || demoMode && collector?.enabled) && <div className="feed-dataset-choice"><label className="field-label">Показывать<select value={scope} onChange={(event) => { setDataScope(event.target.value); setSearch(''); }}><option value="working">Рабочие материалы RuANAL</option><option value="demo">Учебный набор</option></select></label><p className="small muted">{scope === 'demo' ? 'Показаны только вымышленные сообщения.' : 'Показаны публикации из рабочего хранилища. Импорт читает источники, не изменяя их.'}</p></div>}
    {demoMode && <details className="feed-tools"><summary>Учебные данные и подключение источников</summary><p className="small">Вымышленные сообщения проверяют путь от публикации к материалу. Видеофайла в наборе нет.</p>{status && <p className="small muted">{typeof status === 'string' ? status : status.message || status.description}</p>}<div className="case-sticky-actions"><Button icon="upload" onClick={() => importStage('initial')} loading={busy === 'initial'} disabled={busy}>Проверить учебный импорт</Button><Button disabled={busy || !hasDemo} loading={busy === 'late'} onClick={() => importStage('late')}>Добавить позднее уточнение</Button></div></details>}
    {!demoMode && !collectorLoading && !collector?.enabled && status && <p className="small muted">{typeof status === 'string' ? status : status.message || status.description}</p>}
    {choice && <section className="case-panel" role="region" aria-label="Выбор существующего разбора"><h2>Похожий эпизод уже разбирают</h2><p>Откройте существующий разбор или явно создайте отдельный.</p>{choice.suggestions.map((entry) => <div className="case-suggestion" key={entry.id}><h3>{entry.title}</h3><p className="small">{entry.reason}</p><Button variant="primary" disabled={busy} onClick={() => onOpenCase(entry.id)}>Открыть этот разбор</Button></div>)}<div className="case-sticky-actions"><Button disabled={busy} onClick={() => start(choice.message, true, choice.key, choice.prepare)}>Создать отдельный разбор</Button><Button disabled={busy} onClick={() => setChoice(null)}>Закрыть выбор</Button></div></section>}
    {items.length > 0 && <div className="case-filters"><label className="field-label">Поток<select value={stream} onChange={(event) => setStream(event.target.value)}><option value="">RU и UA — все материалы</option><option value="ru">RU</option><option value="ua">UA</option></select></label><label className="field-label">Поиск по сообщениям<input type="search" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Источник, утверждение или место" autoComplete="off" /></label></div>}
    {loading && !feed ? <LoadingState label="Загружаем материалы…" /> : <div className="material-list">{visible.map((message) => <article className="material-entry" key={message.id}><SourceLabel source={message} /><h2>{message.title || message.claims?.[0]?.text || `Сообщение ${message.id}`}</h2><p>{message.raw_text?.slice(0, 360)}{message.raw_text?.length > 360 ? '…' : ''}</p><RawMessage message={message} /><div className="material-entry-footer"><Button variant="primary" icon="search" disabled={Boolean(busy) || assistant.loading} loading={busy === message.id} onClick={() => start(message)}>{assistant.value?.available ? analysisActionLabel(assistant.value) : 'Начать ручной разбор'}</Button>{(message.related_cases || []).map((entry) => <Button disabled={busy} key={entry.id} onClick={() => onOpenCase(entry.id)}>Открыть связанный разбор</Button>)}</div></article>)}</div>}
    {!loading && !visible.length && <EmptyState title={items.length ? 'По запросу нет материалов' : scope === 'demo' && demoMode ? 'Попробуйте на учебном эпизоде' : 'Рабочих материалов пока нет'} action={!items.length && scope === 'demo' && demoMode ? <Button icon="upload" variant="primary" onClick={() => importStage('initial')} loading={busy === 'initial'} disabled={busy}>Загрузить учебный эпизод</Button> : undefined}>{items.length ? 'Измените поиск или выберите оба потока.' : scope === 'demo' && demoMode ? 'Выберете исходное сообщение, проверите подготовленные предложения и получите черновик материала. Все данные вымышлены.' : collector?.available ? 'Нажмите «Получить свежие материалы», чтобы прочитать последние публикации RU и UA.' : 'После подключения источников здесь появятся рабочие публикации.'}</EmptyState>}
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
      setNotice(({ save: 'Разбор сохранён.', link: 'Решение о связи сохранено.', search: 'Найденные связи доступны в подробной проверке.', approve: 'Версия утверждена. Следующий шаг — публикация для журналиста.', publish: 'Разбор опубликован. Можно подготовить материал.', revoke: 'Разбор отозван. Дальнейшая выдача зависимых материалов закрыта.' })[label] || 'Изменения сохранены.');
      await loadList();
    } catch (problem) { if (alive.current && current === epoch.current && !isDiscarded(problem)) setError(problem); }
    finally { if (alive.current && current === epoch.current) setBusy(''); }
  }
  function applied(result) {
    setValue(result); setCaseDirty(false); setAssistantDirty(false); onDirtyChange(false); setPresentation('applied');
    setNotice('Проверенные предложения приняты в редакционный черновик. Утвердите его после окончательной проверки.'); loadList();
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
    <section className="workspace-heading"><div><div className="eyebrow">Шаг 2 из 3</div><h1>Проверка разбора</h1><p>Связи, формулировки и выводы принимает редактор.</p></div><Button icon="refresh" disabled={busy || dirty} loading={listLoading} onClick={loadList}>Обновить список</Button></section>
    <details className="case-picker" key={selectedId ? 'selected' : 'list'} open={!selectedId}><summary>{selectedId ? 'Другие разборы' : 'Выберите разбор'} · {items.length}</summary><div className="event-list">{items.map((entry) => <button type="button" className={`event-list-item ${entry.id === selectedId ? 'selected' : ''}`} key={entry.id} onClick={() => open(entry.id)} disabled={busy || dirty} aria-current={entry.id === selectedId ? 'true' : undefined}><div className="event-list-topline"><span>Начат из {entry.origin_stream?.toUpperCase() || 'источника'}</span></div><h3>{entry.title}</h3><CaseStatus value={entry} /></button>)}</div>{!listLoading && !items.length && <p className="sidebar-empty">Выберите исходное сообщение на первом шаге «Материалы».</p>}</details>
    <section className="review-content" ref={region} tabIndex="-1" aria-label="Проверка выбранного эпизода"><ErrorNotice error={error} />{notice && <Notice kind="success" onDismiss={() => setNotice('')}>{notice}</Notice>}
      {loading ? <LoadingState label="Открываем разбор…" /> : value ? <>
        <AnalysisReview key={value.id} api={api} value={value} assistant={assistant} autoStart={analysisRequest?.caseId === value.id ? analysisRequest.key : null} onAutoStartConsumed={onAnalysisConsumed} disabled={Boolean(busy || caseDirty)} onApplied={applied} onReloadCase={reloadForAnalysis} onDirtyChange={setAssistantDirty} onPresentationChange={setPresentation} onAccessProblem={onAccessProblem} />
        {assistantFirst ? <details className="manual-dossier case-panel"><summary>Текущий редакционный разбор и ручная проверка</summary>{review}</details> : review}
      </> : <EmptyState title="Выберите разбор или начните с сообщения">Материалы из обоих потоков доступны на первом шаге.</EmptyState>}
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
  const shown = collection.entries.filter((entry) => `${entry.title} ${entry.summary || ''}`.toLocaleLowerCase('ru').includes(search.toLocaleLowerCase('ru')));
  async function createArticle() {
    const value = collection.document;
    if (!value) return;
    if (!command.current || command.current.case_id !== value.id || command.current.case_revision !== value.revision) command.current = { case_id: value.id, case_revision: value.revision, idempotency_key: newId('article') };
    setBusy(true); setError(null);
    try { const result = await api('/api/journalist/articles', { method: 'POST', body: command.current }); if (alive.current && result.article?.id) onOpenArticle(result.article.id); }
    catch (problem) { if (!alive.current || isDiscarded(problem)) return; if ([403, 409, 410].includes(problem.status)) collection.fail(problem); else setError(problem); }
    finally { if (alive.current) setBusy(false); }
  }
  return <main className="workspace case-workspace" id="workspace-main"><section className="workspace-heading"><div><div className="eyebrow">Основания для журналистского материала</div><h1>Утверждённые разборы</h1><p>Проверьте выводы и ограничения, затем подготовьте черновик текста.</p></div><Button icon="refresh" loading={collection.listLoading} onClick={() => collection.refresh(true)}>Обновить список</Button></section><div className="case-flow-hint"><Icon name="document" size={19} /><span>Откройте разбор → «Подготовить черновик материала» → отредактируйте текст и передайте его редактору.</span></div><div className="workspace-grid"><aside className="event-sidebar" aria-label="Утверждённые разборы"><div className="sidebar-heading"><h2>Эпизоды</h2><span>{collection.entries.length}</span></div><label className="search-field"><Icon name="search" size={17} /><input type="search" aria-label="Поиск по разборам" placeholder="Эпизод или утверждение" value={search} onChange={(event) => setSearch(event.target.value)} /></label><div className="event-list">{shown.map((entry) => <button className={`event-list-item ${entry.id === collection.selectedId ? 'selected' : ''}`} type="button" key={entry.id} onClick={() => { setError(null); collection.open(entry.id); }}><div className="event-list-topline"><span>{entry.location || 'Место не установлено'}</span><span>v{entry.revision}</span></div><h3>{entry.title}</h3><p className="list-summary">{entry.summary}</p><Badge tone="success">Опубликованный разбор</Badge></button>)}</div>{!collection.listLoading && !shown.length && <p className="sidebar-empty">{search ? 'По запросу нет разборов.' : 'Редакция ещё не опубликовала доступные разборы.'}</p>}</aside><section className="review-content" aria-label="Выбранный разбор"><ErrorNotice error={collection.error || error} />{collection.loading ? <LoadingState label="Проверяем доступ к разбору…" /> : collection.document ? <><div className="connection-strip"><span className="health-dot live" /><span>Доступ подтверждён</span><time dateTime={collection.checkedAt || undefined}>{formatDate(collection.checkedAt)}</time></div><CaseDocument value={collection.document}><Button variant="primary" icon="document" onClick={createArticle} loading={busy}>Подготовить черновик материала</Button><p className="field-hint">Текст будет основан на этой опубликованной версии и сохранён как отдельный черновик.</p></CaseDocument></> : <EmptyState title="Откройте разбор для подготовки текста">Внутри — проверяемые утверждения, основания, выводы редакции и оставшиеся вопросы.</EmptyState>}</section></div></main>;
}
