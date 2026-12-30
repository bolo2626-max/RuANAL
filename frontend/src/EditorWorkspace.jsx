import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { isDiscarded } from './api.js';
import { Badge, Button, CANDIDATE_STATES, ComparisonCard, DELIVERY_CLASSES, EmptyState, ErrorNotice, formatDate, getChainLabels, Icon, LoadingState, locationLabel, Notice, PublicationBadge, RELATIONS, SourceAttribution, SyntheticBadge, VERIFICATIONS } from './ui.jsx';

const clone = (value) => JSON.parse(JSON.stringify(value));
const HISTORY_LABELS = { source_imported: 'Дописи отримано', link_decided: 'Зв’язок перевірено', draft_saved: 'Чернетку збережено', approved: 'Версію погоджено', published: 'Версію опубліковано', withdrawn: 'Картку відкликано', revoked: 'Картку відкликано', publication_revoked: 'Картку відкликано' };
const MATCH_SIGNALS = { location_overlap: 'Збігається місце', reported_event_time_window: 'Близький час події', same_reported_event_type: 'Збігається тип події', lexical_overlap: 'Схожі формулювання' };

function CandidateReview({ candidate, message, disabled, onDecide }) {
  const [reason, setReason] = useState(candidate.reason || '');
  const status = candidate.status || 'proposed';
  return <article className={`candidate-card candidate-${status}`}>
    <header><span className="source-monogram" aria-hidden="true">{candidate.stream === 'ru' ? 'Р' : 'У'}</span><div><h4>{candidate.source_name}</h4><span className="muted small">{candidate.stream === 'ru' ? 'Російська стрічка' : 'Українська стрічка'} · {formatDate(message?.published_at)}</span></div><Badge tone={status === 'confirmed' ? 'success' : status === 'uncertain' ? 'warning' : 'neutral'}>{CANDIDATE_STATES[status] || 'Запропонований зв’язок'}</Badge></header>
    {message && <div className="candidate-context"><span>Подія: {formatDate(message.event_at)}</span><span>{locationLabel(message.location)}</span>{message.late && <Badge tone="info">Пізніший допис</Badge>}</div>}
    {candidate.signals?.length > 0 && <div className="match-signals"><span>Підстави пропозиції:</span> {candidate.signals.map((signal, index) => <span className="signal" key={index}>{typeof signal === 'string' ? MATCH_SIGNALS[signal] || 'Ознака збігу' : signal.label || signal.reason || 'Ознака збігу'}</span>)}</div>}
    {message && <details className="raw-details"><summary><Icon name="document" size={16} />Оригінал — лише для редактора</summary><div className="raw-content"><p>{message.raw_text || 'Текст оригіналу не отримано.'}</p>{message.claims?.length > 0 && <dl className="raw-claims">{message.claims.map((claim) => <div key={claim.id || claim.claim_id}><dt>{claim.question}</dt><dd>{claim.text}</dd></div>)}</dl>}</div></details>}
    <label className="field-label reason-field">Пояснення зв’язку<textarea rows="2" value={reason} onChange={(event) => setReason(event.target.value)} disabled={disabled} placeholder="Укажіть причину відхилення або сумніву" /></label>
    <div className="candidate-actions"><Button icon="check" variant={status === 'confirmed' ? 'secondary' : 'primary'} disabled={disabled || status === 'confirmed'} onClick={() => onDecide(candidate, 'confirmed', reason)}>Це одна подія</Button><Button disabled={disabled || !reason.trim() || status === 'rejected'} onClick={() => onDecide(candidate, 'rejected', reason)}>Інша подія</Button><Button disabled={disabled || !reason.trim() || status === 'uncertain'} onClick={() => onDecide(candidate, 'uncertain', reason)}>Зв’язок не встановлено</Button></div>
  </article>;
}

function EditableSide({ stream, item, onChange, disabled, chainLabels, eligibleClaims }) {
  const entries = item[stream] || [];
  const includedIds = new Set(entries.map((entry) => entry.claim_id));
  const extras = eligibleClaims.filter((entry) => entry.stream === stream && !includedIds.has(entry.claim_id));
  const updateText = (index, text) => onChange({ ...item, [stream]: entries.map((entry, current) => current === index ? { ...entry, text } : entry) });
  const remove = (claimId) => onChange({ ...item, [stream]: entries.filter((entry) => entry.claim_id !== claimId) });
  const add = (entry) => onChange({ ...item, [stream]: [...entries, { claim_id: entry.claim_id, text: '', source_name: entry.source_name, published_at: entry.published_at, chain_id: entry.chain_id }] });
  return <section className="comparison-side editable-side" aria-label={`${stream === 'ru' ? 'Російська' : 'Українська'} стрічка`}>
    <h4 className="stream-label"><span className="stream-mark" aria-hidden="true">{stream === 'ru' ? 'Р' : 'У'}</span>{stream === 'ru' ? 'Російська стрічка' : 'Українська стрічка'}</h4>
    {entries.length === 0 && <p className="missing-side">У цьому пункті немає даних із цієї стрічки.</p>}
    {entries.map((entry, index) => <div className="side-entry" key={entry.claim_id}>
      <SourceAttribution entry={entry} chainLabels={chainLabels} />
      <label className="field-label">Виклад для журналіста<textarea value={entry.text} onChange={(event) => updateText(index, event.target.value)} disabled={disabled} rows="3" required placeholder="Напишіть виклад цієї деталі для журналіста" /></label>
      <button type="button" className="text-button" onClick={() => remove(entry.claim_id)} disabled={disabled}>Не включати до цієї версії</button>
    </div>)}
    {extras.length > 0 && <details className="excluded-evidence"><summary>Не включено відомостей: {extras.length}</summary>{extras.map((entry) => <div className="excluded-entry" key={entry.claim_id}><strong>{entry.source_name}</strong><p>{entry.original_text}</p><Button disabled={disabled} onClick={() => add(entry)}>Додати виклад</Button></div>)}</details>}
  </section>;
}

function DraftItem({ item, index, onChange, disabled, chainLabels, eligibleClaims }) {
  const needsEvidence = ['verified', 'refuted'].includes(item.verification);
  return <section className="comparison-item draft-item" aria-labelledby={`edit-item-${item.id}`}>
    <header className="comparison-item-header"><span className="item-number">{String(index + 1).padStart(2, '0')}</span><h3 id={`edit-item-${item.id}`}>{item.question}</h3>{item.relation === 'unreviewed' && <Badge tone="warning">Потрібне рішення редактора</Badge>}</header>
    <div className="comparison-pair"><EditableSide stream="ru" item={item} onChange={onChange} disabled={disabled} chainLabels={chainLabels} eligibleClaims={eligibleClaims} /><EditableSide stream="ua" item={item} onChange={onChange} disabled={disabled} chainLabels={chainLabels} eligibleClaims={eligibleClaims} /></div>
    <div className="editor-verdict"><div className="form-two-column"><label className="field-label">Як співвідносяться повідомлення<select value={item.relation} onChange={(event) => onChange({ ...item, relation: event.target.value })} disabled={disabled}>{Object.entries(RELATIONS).map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select></label><label className="field-label">Перевірка цієї деталі<select value={item.verification} onChange={(event) => onChange({ ...item, verification: event.target.value })} disabled={disabled}>{Object.entries(VERIFICATIONS).map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select></label></div><label className="field-label">Пояснення редакції{needsEvidence && <span className="required-note">Обов’язково вкажіть підставу перевірки</span>}<textarea value={item.evidence_note || ''} onChange={(event) => onChange({ ...item, evidence_note: event.target.value })} disabled={disabled} rows="2" placeholder="Що встановлено, де розбіжності та що перевірити" required={needsEvidence} /></label><p className="field-hint">Це пояснення побачить журналіст. Не додавайте закритих відомостей.</p></div>
  </section>;
}

function EventReview({ event, busy, onMutation, onRefresh, onDirtyChange }) {
  const [draft, setDraft] = useState(() => clone(event.draft));
  const [preview, setPreview] = useState(false);
  const [revokeReason, setRevokeReason] = useState('');
  const publishKey = useRef(null);
  const originalDraft = useRef(JSON.stringify(event.draft));
  const dirty = JSON.stringify(draft) !== originalDraft.current;
  const items = draft.items || [];
  const chainLabels = getChainLabels(items);
  const messages = event.messages || [];
  const candidates = event.candidates || [];
  const confirmedMessages = new Set(candidates.filter((candidate) => candidate.status === 'confirmed').map((candidate) => candidate.message_id));
  const eligibleMessages = messages.filter((message) => candidates.some((candidate) => candidate.message_id === message.id && candidate.status !== 'rejected'));
  const claimOwner = new Map(messages.flatMap((message) => (message.claims || []).map((claim) => [claim.id || claim.claim_id, message.id])));
  const includedClaims = items.flatMap((item) => [...(item.ru || []), ...(item.ua || [])]);
  const unconfirmedClaims = includedClaims.filter((entry) => !confirmedMessages.has(claimOwner.get(entry.claim_id)));
  const unresolvedItems = items.filter((item) => item.relation === 'unreviewed');
  const missingBasis = items.filter((item) => ['verified', 'refuted'].includes(item.verification) && !item.evidence_note?.trim());
  const approved = event.draft_status === 'approved' && event.approved_version != null;
  const currentlyPublished = event.publication_status === 'published';
  const publishedCurrent = currentlyPublished && event.published_version === event.approved_version && approved;
  const readiness = [
    { label: 'Підсумок редакції заповнено', ready: Boolean(draft.summary?.trim()) },
    { label: 'Зв’язки включених дописів підтверджено', ready: includedClaims.length > 0 && unconfirmedClaims.length === 0 },
    { label: 'Кожен пункт зіставлення перевірено', ready: items.length > 0 && unresolvedItems.length === 0 },
    { label: 'Для перевірених і спростованих деталей указані підстави', ready: missingBasis.length === 0 },
  ];
  const readyToApprove = readiness.every((check) => check.ready) && !dirty;

  function updateDraft(next) { setDraft(next); onDirtyChange(JSON.stringify(next) !== originalDraft.current); }
  function updateItem(index, next) { updateDraft({ ...draft, items: items.map((item, current) => current === index ? next : item) }); }
  function save() { onMutation('save', `/api/editor/events/${encodeURIComponent(event.id)}/draft`, { method: 'PUT', body: { expected_version: event.working_version, ...draft } }, 'Правки збережено. Погодьте версію для передачі журналістам.'); }
  function decide(candidate, status, reason) { onMutation('decision', `/api/editor/candidates/${encodeURIComponent(candidate.id)}/decision`, { method: 'POST', body: { expected_version: event.working_version, status, reason } }, 'Рішення про зв’язок збережено. Перед погодженням перевірте окремі деталі.'); }
  function publish() {
    if (!publishKey.current) publishKey.current = globalThis.crypto?.randomUUID?.() || `publish-${Date.now()}-${Math.random().toString(16).slice(2)}`;
    onMutation('publish', `/api/editor/events/${encodeURIComponent(event.id)}/publish`, { method: 'POST', body: { expected_version: event.working_version, idempotency_key: publishKey.current } }, draft.delivery_class === 'PERSONAL_SUMMARY' ? 'Погоджену версію опубліковано для журналістів.' : 'Версію з обмеженим доступом збережено. Особисті пристрої не мають доступу.');
  }
  const previewCard = { ...draft, id: event.id, location: event.location, event_at: event.event_at, synthetic: event.synthetic };

  return <div className="event-review">
    <header className="review-header"><div><div className="eyebrow">Перевірка редактора · робоча версія {event.working_version}</div><h2>{event.title}</h2><div className="event-metadata"><span><Icon name="location" size={15} />{locationLabel(event.location)}</span><span><Icon name="clock" size={15} />{formatDate(event.event_at)}</span></div></div><PublicationBadge event={event} /></header>
    <div className="review-toolbar"><div className="view-switch" role="group" aria-label="Перегляд картки"><button type="button" aria-pressed={!preview} onClick={() => setPreview(false)}><Icon name="compare" size={16} />Перевірка</button><button type="button" aria-pressed={preview} onClick={() => setPreview(true)}><Icon name="eye" size={16} />Як бачить журналіст</button></div><Button icon="refresh" disabled={busy || dirty} onClick={onRefresh}>Оновити</Button></div>
    {dirty && <Notice kind="warning">Є незбережені зміни. Збережіть їх перед переходом до іншої події.</Notice>}
    {preview ? <><Notice>Це перегляд чернетки. Журналіст отримає лише погоджену й опубліковану версію.</Notice>{draft.delivery_class !== 'PERSONAL_SUMMARY' && <Notice kind="warning">{DELIVERY_CLASSES[draft.delivery_class]}. Журналіст не відкриє цю картку на особистому пристрої. Віддалений перегляд ще не підключено.</Notice>}<ComparisonCard card={previewCard} preview /></> : <>
      <section className="review-section"><div className="section-heading"><span className="section-step">1</span><div><h3>Перевірте зв’язок дописів</h3><p>Спільне місце чи схожі слова ще не доводять, що це одна подія.</p></div><span className="section-count">{candidates.length}</span></div>{dirty && <p className="inline-hint">Збережіть правки картки перед зміною зв’язків.</p>}<div className="candidate-list">{candidates.map((candidate) => <CandidateReview key={`${candidate.id}-${candidate.status}-${candidate.reason}`} candidate={candidate} message={messages.find((message) => message.id === candidate.message_id)} disabled={busy || dirty} onDecide={decide} />)}</div>{candidates.length === 0 && <p className="muted">Запропонованих зв’язків ще немає.</p>}</section>
      <section className="review-section"><div className="section-heading"><span className="section-step">2</span><div><h3>Підготуйте картку для журналіста</h3><p>Напишіть підсумок і окремо оцініть кожну деталь.</p></div></div><div className="draft-fields"><label className="field-label" htmlFor="draft-title">Заголовок редакції<input id="draft-title" value={draft.title || ''} onChange={(change) => updateDraft({ ...draft, title: change.target.value })} disabled={busy} required /></label><label className="field-label" htmlFor="draft-summary">Короткий підсумок для журналіста<textarea id="draft-summary" rows="4" value={draft.summary || ''} onChange={(change) => updateDraft({ ...draft, summary: change.target.value })} disabled={busy} placeholder="Що сталося, у чому дані збігаються та що ще невідомо" required /></label><label className="field-label" htmlFor="delivery-class">Кому доступна ця версія<select id="delivery-class" value={draft.delivery_class} onChange={(change) => updateDraft({ ...draft, delivery_class: change.target.value })} disabled={busy}>{Object.entries(DELIVERY_CLASSES).map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select></label>{draft.delivery_class !== 'PERSONAL_SUMMARY' && <Notice kind="warning">Ця версія закрита для особистого браузера журналіста. Віддалений перегляд ще не підключено.</Notice>}</div>
      <div className="comparison-items">{items.map((item, index) => {
        const originalQuestion = event.draft.items.find((entry) => entry.id === item.id)?.question || item.question;
        const eligibleClaims = eligibleMessages.flatMap((message) => (message.claims || []).filter((claim) => claim.question === originalQuestion).map((claim) => ({ claim_id: claim.id || claim.claim_id, stream: message.stream, source_name: message.source_name, published_at: message.published_at, chain_id: claim.chain_id, original_text: claim.text })));
        return <DraftItem key={item.id} item={item} index={index} onChange={(next) => updateItem(index, next)} disabled={busy} chainLabels={chainLabels} eligibleClaims={eligibleClaims} />;
      })}</div></section>
    </>}
    <section className="publication-panel"><div className="section-heading"><span className="section-step">3</span><div><h3>Погодьте й передайте версію</h3><p>Погодження й публікація — окремі дії.</p></div></div><ul className="readiness-list">{readiness.map((check) => <li key={check.label} className={check.ready ? 'ready' : ''}><Icon name={check.ready ? 'check' : 'info'} size={16} />{check.label}</li>)}</ul><div className="publication-actions"><Button icon="save" onClick={save} disabled={!dirty || busy || !draft.title?.trim()} loading={busy === 'save'}>Зберегти правки</Button><Button icon="check" onClick={() => onMutation('approve', `/api/editor/events/${encodeURIComponent(event.id)}/approve`, { method: 'POST', body: { expected_version: event.working_version } }, 'Версію погоджено. Щоб відкрити її журналістам, натисніть «Опублікувати версію».')} disabled={busy || !readyToApprove || approved} loading={busy === 'approve'}>Погодити версію</Button><Button variant="primary" icon="arrow" onClick={publish} disabled={busy || dirty || !approved || publishedCurrent} loading={busy === 'publish'}>Опублікувати версію</Button></div><div className="publication-state">{publishedCurrent ? <span><Icon name="check" size={16} />Опубліковано погоджену версію {event.published_version}.</span> : approved ? <span><Icon name="check" size={16} />Версія {event.approved_version} погоджена й готова до публікації.</span> : <span>Після збереження правок версію потрібно погодити знову.</span>}</div><p className="field-hint">Чернетка зберігається на сервері. Незбережені правки зникнуть після закриття перегляду.</p>
      {currentlyPublished && <details className="revoke-panel"><summary>Відкликати опубліковану картку</summary><p>Журналісти більше не отримуватимуть цю версію. Уже переданий пристрою вміст неможливо гарантовано видалити.</p><label className="field-label">Причина відкликання<textarea value={revokeReason} onChange={(change) => setRevokeReason(change.target.value)} rows="2" disabled={busy} placeholder="Укажіть причину для історії редакції" /></label><Button variant="danger" disabled={busy || !revokeReason.trim()} loading={busy === 'revoke'} onClick={() => onMutation('revoke', `/api/editor/events/${encodeURIComponent(event.id)}/revoke`, { method: 'POST', body: { expected_version: event.working_version, reason: revokeReason } }, 'Картку відкликано. Сервер більше не видає її журналістам.')}>Відкликати картку</Button></details>}
    </section>
    <details className="history-panel"><summary><Icon name="clock" size={17} />Історія редакції<span>{event.history?.length || 0}</span></summary><ol>{(event.history || []).map((entry, index) => <li key={entry.id || `${entry.version}-${index}`}><div><strong>{HISTORY_LABELS[entry.action] || 'Зміна редакції'}</strong><Badge>v{entry.version}</Badge></div><p>{entry.actor} · {formatDate(entry.at)}</p>{entry.reason && <p>{entry.reason}</p>}</li>)}</ol></details>
  </div>;
}

export default function EditorWorkspace({ api, demoMode, initialId, onNavigate, onDirtyChange }) {
  const [workspace, setWorkspace] = useState(null);
  const [workspaceLoading, setWorkspaceLoading] = useState(true);
  const [workspaceError, setWorkspaceError] = useState(null);
  const [selectedId, setSelectedId] = useState(initialId || null);
  const [event, setEvent] = useState(null);
  const [eventLoading, setEventLoading] = useState(false);
  const [eventError, setEventError] = useState(null);
  const [busy, setBusy] = useState('');
  const [notice, setNotice] = useState('');
  const [dirty, setDirty] = useState(false);
  useEffect(() => { onDirtyChange?.(dirty); return () => onDirtyChange?.(false); }, [dirty, onDirtyChange]);
  const [selectionIntent, setSelectionIntent] = useState(null);
  const [search, setSearch] = useState('');
  const listGeneration = useRef(0);
  const viewGeneration = useRef(0);
  const selectedRef = useRef(initialId || null);
  const detailController = useRef(null);
  const alive = useRef(true);
  const reviewRegion = useRef(null);

  const loadWorkspace = useCallback(async () => {
    const epoch = ++listGeneration.current;
    setWorkspaceLoading(true);
    setWorkspaceError(null);
    try {
      const data = await api('/api/editor/workspace');
      if (!alive.current || epoch !== listGeneration.current) return;
      setWorkspace(data);
    } catch (error) { if (alive.current && epoch === listGeneration.current && !isDiscarded(error)) setWorkspaceError(error); }
    finally { if (alive.current && epoch === listGeneration.current) setWorkspaceLoading(false); }
  }, [api]);

  const openEvent = useCallback(async (id, moveFocus = false) => {
    detailController.current?.abort();
    const controller = new AbortController();
    detailController.current = controller;
    const epoch = ++viewGeneration.current;
    selectedRef.current = id;
    setSelectedId(id);
    setEvent(null);
    setEventError(null);
    setEventLoading(Boolean(id));
    setNotice('');
    setDirty(false);
    setSelectionIntent(null);
    onNavigate(id);
    if (!id) return;
    try {
      const data = await api(`/api/editor/events/${encodeURIComponent(id)}`, { signal: controller.signal });
      if (!alive.current || epoch !== viewGeneration.current || selectedRef.current !== id) return;
      setEvent(data);
      if (moveFocus) window.requestAnimationFrame(() => { reviewRegion.current?.focus({ preventScroll: true }); if (window.innerWidth < 920) reviewRegion.current?.scrollIntoView({ block: 'start', behavior: 'instant' }); });
    } catch (error) { if (alive.current && epoch === viewGeneration.current && !isDiscarded(error)) setEventError(error); }
    finally { if (alive.current && epoch === viewGeneration.current) setEventLoading(false); }
  }, [api, onNavigate]);

  useEffect(() => {
    alive.current = true;
    loadWorkspace();
    if (initialId) openEvent(initialId);
    return () => { alive.current = false; listGeneration.current += 1; viewGeneration.current += 1; detailController.current?.abort(); };
  }, []); // Initial selection is restored only after the parent validates the session.

  async function mutate(label, path, options, success) {
    const epoch = viewGeneration.current;
    setBusy(label);
    setEventError(null);
    setNotice('');
    try {
      const result = await api(path, options);
      if (!alive.current || epoch !== viewGeneration.current) return;
      setEvent(result);
      setDirty(false);
      setNotice(success);
      await loadWorkspace();
    } catch (error) {
      if (!alive.current || epoch !== viewGeneration.current || isDiscarded(error)) return;
      setEventError(error);
    } finally { if (alive.current && epoch === viewGeneration.current) setBusy(''); }
  }

  async function importStage(stage) {
    setBusy(`import-${stage}`);
    setWorkspaceError(null);
    setNotice('');
    try {
      const result = await api('/api/editor/demo/import', { method: 'POST', body: { stage } });
      if (!alive.current) return;
      setWorkspace(result);
      const id = selectedRef.current || result.events?.[0]?.id;
      if (id) await openEvent(id);
      if (!alive.current) return;
      setNotice(stage === 'late' ? 'Уточнення додано до чернетки. Опублікована картка автоматично не змінюється.' : 'Навчальні дописи завантажено. Почніть із перевірки зв’язків.');
    } catch (error) { if (alive.current && !isDiscarded(error)) setWorkspaceError(error); }
    finally { if (alive.current) setBusy(''); }
  }

  function chooseEvent(id) {
    if (id === selectedId) return;
    if (dirty) { setSelectionIntent(id); return; }
    openEvent(id, true);
  }
  const events = workspace?.events || [];
  const candidates = workspace?.candidates || [];
  const waiting = candidates.filter((candidate) => !['confirmed', 'rejected'].includes(candidate.status)).length;
  const filteredEvents = useMemo(() => events.filter((entry) => `${entry.title} ${locationLabel(entry.location)}`.toLocaleLowerCase('uk-UA').includes(search.toLocaleLowerCase('uk-UA').trim())), [events, search]);

  return <main className="workspace" id="workspace-main">
    <section className="workspace-heading"><div><div className="eyebrow">Перевірка джерел</div><h1>Черга редактора</h1><p>Зв’язки дописів, походження деталей і погоджена версія.</p></div><div className="workspace-heading-actions">{demoMode && <><Button icon="upload" onClick={() => importStage('initial')} disabled={busy || dirty} loading={busy === 'import-initial'}>{events.length ? 'Перевірити початкове отримання' : 'Відкрити навчальний набір'}</Button><Button onClick={() => importStage('late')} disabled={busy || dirty || !events.length} loading={busy === 'import-late'}>Додати пізніше уточнення</Button></>}</div></section>
    <div className="workspace-overview"><div className="metric"><strong>{events.length}</strong><span>подій у роботі</span></div><div className="metric"><strong>{waiting}</strong><span>зв’язків потребують рішення</span></div><div className="metric"><strong>{events.filter((entry) => entry.publication_status === 'published').length}</strong><span>карток опубліковано</span></div><div className="source-health"><span className={`health-dot ${workspace?.source_status?.live_verified ? 'live' : ''}`} /><div><strong>{workspace?.synthetic ? 'Навчальне джерело' : 'Робочі джерела'}</strong><p>{workspace?.source_status?.message || 'Перевіряємо стан джерел…'}</p></div></div></div>
    <ErrorNotice error={workspaceError} action={<Button onClick={loadWorkspace} className="notice-action">Завантажити знову</Button>} />
    {workspaceLoading && !workspace && <LoadingState label="Завантажуємо чергу редактора…" />}
    <div className="workspace-grid"><aside className="event-sidebar" aria-label="Події редактора"><div className="sidebar-heading"><h2>Події</h2><span>{events.length}</span></div><label className="search-field"><Icon name="search" size={18} /><input type="search" aria-label="Знайти подію" placeholder="Назва чи місце" value={search} onChange={(change) => setSearch(change.target.value)} autoComplete="off" /></label><div className="event-list">{filteredEvents.map((entry) => <button type="button" key={entry.id} className={`event-list-item ${entry.id === selectedId ? 'selected' : ''}`} onClick={() => chooseEvent(entry.id)} disabled={Boolean(busy)} aria-current={entry.id === selectedId ? 'true' : undefined}><div className="event-list-topline"><span>{formatDate(entry.event_at, { dateOnly: true })}</span><span className="event-index">v{entry.working_version}</span></div><h3>{entry.title}</h3><p>{locationLabel(entry.location)}</p><PublicationBadge event={entry} /><span className="event-list-arrow"><Icon name="arrow" size={17} /></span></button>)}</div>{!workspaceLoading && filteredEvents.length === 0 && <p className="sidebar-empty">{search ? 'Подій за цим запитом немає.' : 'Події з’являться після отримання дописів.'}</p>}
    {workspace?.unmatched_messages?.length > 0 && <details className="unmatched-panel"><summary>Без запропонованого зв’язку <Badge>{workspace.unmatched_messages.length}</Badge></summary>{workspace.unmatched_messages.map((message) => <article key={message.id}><strong>{message.source_name}</strong><p className="small muted">{formatDate(message.published_at)}</p><p>{message.raw_text}</p><span className="small muted">Допис збережено для перевірки редактором.</span></article>)}</details>}
    <p className="sidebar-note"><Icon name="source" size={16} />Походження перепублікацій враховується окремо від їхньої кількості.</p></aside>
    <section className="review-content" ref={reviewRegion} tabIndex="-1" aria-label="Перевірка вибраної події">
      {selectedId && <Button icon="back" className="mobile-list-return" onClick={() => document.querySelector(".event-sidebar")?.scrollIntoView({ block: "start", behavior: "instant" })}>До списку подій</Button>}
      {selectionIntent && <Notice kind="warning">У картці є незбережені правки.<div className="notice-buttons"><Button onClick={() => openEvent(selectionIntent, true)}>Скасувати правки й відкрити подію</Button><Button onClick={() => setSelectionIntent(null)}>Залишитися</Button></div></Notice>}
      {notice && <Notice kind="success" onDismiss={() => setNotice('')}>{notice}</Notice>}
      <ErrorNotice error={eventError} action={eventError?.status === 409 ? <p>Інший редактор змінив версію. Збережіть потрібні правки в дозволеному середовищі й оновіть картку. Автоматичного перезапису не буде.</p> : null} />
      {eventError?.status === 409 && <Button onClick={() => openEvent(selectedId)} icon="refresh" className="conflict-refresh">Скасувати локальні правки й завантажити поточну версію</Button>}
      {eventLoading ? <LoadingState label="Завантажуємо матеріали події…" /> : event ? <EventReview key={`${event.id}-${event.working_version}`} event={event} busy={busy} onMutation={mutate} onRefresh={() => openEvent(selectedId)} onDirtyChange={setDirty} /> : <EmptyState title={events.length ? 'Виберіть подію для перевірки' : 'Почніть із дописів'}>{events.length ? 'Перевірте, чи стосуються матеріали однієї події. Потім підготуйте картку за окремими деталями.' : demoMode ? 'Відкрийте навчальний набір: перепублікації, різні події в одному місці, суперечності й допис без пари.' : 'Робочі джерела ще не підключені. Доступні події з’являться після отримання дописів.'}</EmptyState>}
    </section></div>
  </main>;
}
