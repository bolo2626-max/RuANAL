import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { isDiscarded } from './api.js';
import { Badge, Button, EmptyState, ErrorNotice, formatDate, Icon, LoadingState, Notice } from './ui.jsx';
import { CaseDocument, CaseStatus, newId, SourceLabel } from './caseUi.jsx';
import CaseReview, { RawMessage } from './CaseReview.jsx';
import useProtectedCollection from './useProtectedCollection.js';

export function MaterialFeed({ api, demoMode, onOpenCase }) {
  const [feed, setFeed] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState('');
  const [stream, setStream] = useState('');
  const [search, setSearch] = useState('');
  const [choice, setChoice] = useState(null);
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
  useEffect(() => { alive.current = true; reload(); return () => { alive.current = false; generation.current += 1; controller.current?.abort(); }; }, []);
  async function importStage(stage) {
    setBusy(stage); setError(null);
    try { const result = await api('/api/editor/casework/demo/import', { method: 'POST', body: { stage } }); if (!alive.current) return; setFeed(result); if (!result?.items) await reload(); }
    catch (problem) { if (alive.current && !isDiscarded(problem)) setError(problem); }
    finally { if (alive.current) setBusy(''); }
  }
  async function start(message, createSeparate = false, commandKey = newId('start')) {
    setBusy(message.id); setError(null);
    try {
      const result = await api('/api/editor/cases/from-message', { method: 'POST', body: { message_id: message.id, idempotency_key: commandKey, create_separate: createSeparate } });
      if (!alive.current) return;
      if (result.requires_choice) setChoice({ message, key: commandKey, suggestions: result.suggestions || [] });
      else if (result.case?.id) { setChoice(null); onOpenCase(result.case.id); }
    } catch (problem) { if (alive.current && !isDiscarded(problem)) setError(problem); }
    finally { if (alive.current) setBusy(''); }
  }
  const items = feed?.items || [];
  const visible = useMemo(() => items.filter((message) => (!stream || message.stream === stream) && `${message.source_name} ${message.raw_text} ${(message.claims || []).map((claim) => claim.text).join(' ')}`.toLocaleLowerCase('ru').includes(search.trim().toLocaleLowerCase('ru'))), [items, stream, search]);
  const status = feed?.source_status;
  return <main className="workspace case-workspace" id="workspace-main"><section className="workspace-heading"><div><div className="eyebrow">От сообщения к проверке</div><h1>Материалы RU и UA</h1><p>Выберите публикацию из любого потока и начните разбор эпизода.</p></div><div className="workspace-heading-actions"><Button icon="refresh" loading={loading} onClick={reload} disabled={busy}>Обновить ленту</Button>{demoMode && <><Button icon="upload" variant={items.length ? 'secondary' : 'primary'} onClick={() => importStage('initial')} loading={busy === 'initial'} disabled={busy}>{items.length ? 'Проверить учебный импорт' : 'Загрузить учебный эпизод'}</Button><Button disabled={busy || !items.length} loading={busy === 'late'} onClick={() => importStage('late')}>Добавить позднее уточнение</Button></>}</div></section>
    <div className="case-onboarding"><h2>Одна публикация — начало разбора</h2><p>Например, видео из UA-потока или утверждение о военном объекте из RU-потока. RuANAL предложит связанные материалы, редактор проверит отдельные утверждения, журналист подготовит текст на основе опубликованного разбора.</p><ol><li>Выбрать сообщение</li><li>Проверить связи и утверждения</li><li>Подготовить черновик материала</li></ol></div>
    <ErrorNotice error={error} />{status && <Notice>{typeof status === 'string' ? status : status.message || status.description || 'Рабочие подключения показываются отдельно от учебного сценария.'}</Notice>}
    {choice && <section className="case-panel" role="region" aria-label="Выбор существующего разбора"><h2>Возможно, этот эпизод уже разбирают</h2><p>Проверьте предложенные разборы. Совпадение признаков не объединяет события автоматически.</p>{choice.suggestions.map((entry) => <div className="case-suggestion" key={entry.id}><h3>{entry.title}</h3><p className="small">{entry.reason}</p><Button disabled={busy} onClick={() => onOpenCase(entry.id)}>Открыть этот разбор</Button></div>)}<div className="case-sticky-actions"><Button disabled={busy} onClick={() => start(choice.message, true, choice.key)}>Создать отдельный разбор</Button><Button disabled={busy} onClick={() => setChoice(null)}>Закрыть выбор</Button></div></section>}
    <div className="case-filters"><label className="field-label">Поток<select value={stream} onChange={(event) => setStream(event.target.value)}><option value="">RU и UA — все материалы</option><option value="ru">RU</option><option value="ua">UA</option></select></label><label className="field-label">Поиск по сообщениям<input type="search" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Источник, утверждение или место" autoComplete="off" /></label></div>
    {loading && !feed ? <LoadingState label="Загружаем материалы…" /> : <div className="material-list">{visible.map((message) => <article className="material-entry" key={message.id}><SourceLabel source={message} /><h2>{message.title || message.claims?.[0]?.text || `Сообщение ${message.id}`}</h2><p>{message.raw_text?.slice(0, 360)}{message.raw_text?.length > 360 ? '…' : ''}</p><p className="small muted">Эпизод: {message.location || 'место не установлено'} · {message.event_at ? formatDate(message.event_at) : 'время не установлено'}</p><RawMessage message={message} /><div className="material-entry-footer"><Button variant="primary" icon="search" disabled={Boolean(busy)} loading={busy === message.id} onClick={() => start(message)}>Начать разбор</Button>{(message.related_cases || []).map((entry) => <Button disabled={busy} key={entry.id} onClick={() => onOpenCase(entry.id)}>Открыть связанный разбор</Button>)}</div></article>)}</div>}
    {!loading && !visible.length && <EmptyState title={items.length ? 'По запросу нет материалов' : 'Начните с учебного эпизода'}>{items.length ? 'Измените поиск или выберите оба потока.' : 'Кнопка «Загрузить учебный эпизод» добавит сообщения о вымышленном видео, утверждения и перепечатки. Проверка связей и выводов останется за редактором.'}</EmptyState>}
  </main>;
}

export function EditorCases({ api, initialId, onNavigate, onDirtyChange }) {
  const [items, setItems] = useState([]);
  const [selectedId, setSelectedId] = useState(initialId || null);
  const [value, setValue] = useState(null);
  const [listLoading, setListLoading] = useState(true);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState('');
  const [notice, setNotice] = useState('');
  const [dirty, setDirty] = useState(false);
  const alive = useRef(true);
  const epoch = useRef(0);
  const controller = useRef(null);
  const selectedRef = useRef(initialId || null);
  const region = useRef(null);
  const loadList = useCallback(async () => { setListLoading(true); try { const result = await api('/api/editor/cases'); if (alive.current) setItems(result.items || []); } catch (problem) { if (alive.current && !isDiscarded(problem)) setError(problem); } finally { if (alive.current) setListLoading(false); } }, [api]);
  const open = useCallback(async (id) => {
    controller.current?.abort(); const currentController = new AbortController(); controller.current = currentController;
    const current = ++epoch.current; selectedRef.current = id; setSelectedId(id); setValue(null); setLoading(Boolean(id)); setError(null); setNotice(''); setDirty(false); onDirtyChange(false); onNavigate(id);
    if (!id) return;
    try { const result = await api(`/api/editor/cases/${encodeURIComponent(id)}`, { signal: currentController.signal }); if (alive.current && current === epoch.current) { setValue(result); window.requestAnimationFrame(() => { region.current?.focus({ preventScroll: true }); if (window.innerWidth < 920) region.current?.scrollIntoView?.({ block: 'start' }); }); } }
    catch (problem) { if (alive.current && current === epoch.current && !isDiscarded(problem)) setError(problem); }
    finally { if (alive.current && current === epoch.current) setLoading(false); }
  }, [api, onDirtyChange, onNavigate]);
  useEffect(() => { alive.current = true; loadList(); if (initialId) open(initialId); return () => { alive.current = false; epoch.current += 1; controller.current?.abort(); onDirtyChange(false); }; }, []);
  async function mutate(label, path, options) {
    const current = epoch.current; setBusy(label); setError(null); setNotice('');
    try { const result = await api(path, options); if (!alive.current || current !== epoch.current) return; setValue(result); setDirty(false); onDirtyChange(false); setNotice(({ save: 'Разбор сохранён на сервере.', link: 'Решение о связи сохранено. Проверка утверждений выполняется отдельно.', search: 'Поиск выполнен. Проверьте предложенные связи.', approve: 'Версия утверждена. Её можно опубликовать для журналистов.', publish: 'Разбор опубликован. Журналист сможет подготовить черновик материала.', revoke: 'Разбор отозван. Последующая выдача зависимых материалов закрыта.' })[label] || 'Изменения сохранены.'); await loadList(); }
    catch (problem) { if (alive.current && current === epoch.current && !isDiscarded(problem)) setError(problem); }
    finally { if (alive.current && current === epoch.current) setBusy(''); }
  }
  return <main className="workspace case-workspace" id="workspace-main"><section className="workspace-heading"><div><div className="eyebrow">Проверка эпизодов</div><h1>Разборы редакции</h1><p>Отдельные утверждения, их основания и результат проверки.</p></div><Button icon="refresh" disabled={busy || dirty} loading={listLoading} onClick={loadList}>Обновить список</Button></section><div className="workspace-grid"><aside className="event-sidebar" aria-label="Список разборов"><div className="sidebar-heading"><h2>Эпизоды</h2><span>{items.length}</span></div><div className="event-list">{items.map((entry) => <button type="button" className={`event-list-item ${entry.id === selectedId ? 'selected' : ''}`} key={entry.id} onClick={() => open(entry.id)} disabled={busy || dirty} aria-current={entry.id === selectedId ? 'true' : undefined}><div className="event-list-topline"><span>Начат из {entry.origin_stream?.toUpperCase() || 'источника'}</span><span>v{entry.working_version}</span></div><h3>{entry.title}</h3><CaseStatus value={entry} /></button>)}</div>{!listLoading && !items.length && <p className="sidebar-empty">Начните разбор с выбранного сообщения в разделе «Материалы».</p>}</aside><section className="review-content" ref={region} tabIndex="-1" aria-label="Проверка выбранного эпизода"><ErrorNotice error={error} />{notice && <Notice kind="success">{notice}</Notice>}{loading ? <LoadingState label="Открываем разбор…" /> : value ? <CaseReview key={`${value.id}-${value.working_version}`} value={value} busy={busy} onMutation={mutate} onRefresh={() => open(value.id)} onDirtyChange={(next) => { setDirty(next); onDirtyChange(next); }} onOpenRelated={open} api={api} /> : <EmptyState title="Выберите разбор эпизода">Сначала подтвердите связь материалов, затем оцените каждое утверждение и опубликуйте выводы.</EmptyState>}</section></div></main>;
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
