import React, { useCallback, useEffect, useRef, useState } from 'react';
import { isDiscarded } from './api.js';
import { Badge, Button, ErrorNotice, LoadingState, Notice } from './ui.jsx';
import { CASE_VERDICTS, EVIDENCE_RELATIONS, LINK_KINDS, SourceLabel, newId } from './caseUi.jsx';

export const analysisActionLabel = (status) => status?.mode === 'demo' ? 'Переглянути навчальний приклад' : 'Перевірити з ШІ';
const activeJob = (job) => ['queued', 'running'].includes(job?.status);
const excerpt = (text, length = 160) => text.length > length ? `${text.slice(0, length)}…` : text;
const EDITABLE_FIELDS = ['text', 'suggested_verdict', 'explanation', 'limitations', 'next_step'];
const editFields = (claim) => Object.fromEntries(EDITABLE_FIELDS.map((field) => [field, claim[field] || (field === 'suggested_verdict' ? 'unverified' : '')]));

/** Capability checks are editor-only. No provider URLs, keys or config are displayed. */
export function useAnalysisStatus(api, enabled) {
  const [value, setValue] = useState(null);
  const [loading, setLoading] = useState(Boolean(enabled));
  const [error, setError] = useState(null);
  const alive = useRef(false);
  const epoch = useRef(0);
  const request = useRef(null);
  const reload = useCallback(async () => {
    if (!enabled) return;
    request.current?.abort();
    const controller = new AbortController(); request.current = controller;
    const current = ++epoch.current;
    setLoading(true); setError(null);
    try {
      const result = await api('/api/editor/ai/status', { signal: controller.signal });
      if (alive.current && current === epoch.current) setValue(result);
    } catch (problem) {
      if (alive.current && current === epoch.current && !isDiscarded(problem)) { setValue(null); setError(problem); }
    } finally { if (alive.current && current === epoch.current) setLoading(false); }
  }, [api, enabled]);
  useEffect(() => {
    alive.current = true;
    if (enabled) reload();
    return () => { alive.current = false; epoch.current += 1; request.current?.abort(); };
  }, [reload, enabled]);
  return { value, loading, error, reload };
}

export function AnalysisAvailability({ assistant }) {
  if (assistant.loading) return <p className="small muted" role="status">Перевіряємо доступність помічника…</p>;
  if (assistant.error) return <div className="assistant-availability"><span>Помічник недоступний. Можна перевірити вручну.</span><Button onClick={assistant.reload}>Перевірити підключення</Button></div>;
  if (!assistant.value?.available) return <p className="small muted">ШІ ще не підключено. Можна працювати вручну.</p>;
  if (assistant.value.mode === 'openai_compatible' && !assistant.value.live_model_connected) return <p className="small muted assistant-mode">Підключення налаштовано. Перший запит ще не перевірено.</p>;
  return <p className="small muted assistant-mode">{assistant.value.mode === 'demo' ? 'Навчальний приклад — усі дані вигадані. Справжній ШІ не підключений.' : 'ШІ запропонує матеріали й висновки. Остаточне рішення — за редактором.'}</p>;
}

function Snippet({ quote, messages, evidence = false }) {
  const source = messages.find((message) => message.id === quote.message_id);
  return <div className={`analysis-snippet stream-${source?.stream || 'unknown'}`}>
    <SourceLabel source={{ ...(source || {}), reporting_role: quote.reporting_role || source?.reporting_role || source?.source_metadata?.reporting_role }} />
    {evidence && quote.relation && <Badge>{EVIDENCE_RELATIONS[quote.relation] || 'Зв’язок потребує перевірки'}</Badge>}
    <blockquote>{quote.text}</blockquote>
    {evidence && quote.summary && <p>{quote.summary}</p>}
    {evidence && quote.explanation && <p className="small">{quote.explanation}</p>}
  </div>;
}

function AnalysisProposal({ job, value, disabled, applying, selected, reviewed, edits, editingId, setSelected, setReviewed, onStartEdit, onEdit, onFinishEdit, onApply, onDiscard }) {
  const plan = job.result;
  const candidates = plan?.candidates || [];
  const claims = plan?.claims || [];
  const messages = [...(value.messages || []), ...(job.messages || [])];
  const confirmed = new Set((value.links || []).filter((link) => link.status === 'confirmed').map((link) => link.message_id));
  const eligible = candidates.filter((candidate) => candidate.batch_eligible === true);
  const eligibleIds = new Set(eligible.map((candidate) => candidate.message_id));
  const available = new Set([...confirmed, ...selected]);
  const dependencies = (claim) => [...(claim.sources || []), ...(claim.evidence || [])].map((quote) => quote.message_id);
  const canReview = (claim, ids = available) => dependencies(claim).every((id) => ids.has(id));
  function select(ids) {
    const next = [...new Set(ids)].filter((id) => eligibleIds.has(id));
    const nextAvailable = new Set([...confirmed, ...next]);
    setSelected(next);
    setReviewed(reviewed.filter((id) => claims.some((claim) => claim.id === id && canReview(claim, nextAvailable))));
  }
  const other = candidates.filter((candidate) => !eligibleIds.has(candidate.message_id) && !confirmed.has(candidate.message_id));
  return <div className="analysis-proposal" aria-label="Пропозиції для перевірки">
    <header className="analysis-proposal-heading"><Badge tone="info">Пропозиції — ще не рішення редакції</Badge><h2>{plan.title}</h2><p>{plan.summary}</p>{(plan.unknowns || plan.limitations) && <div className="case-unknowns"><strong>Що ще невідомо</strong>{plan.unknowns && <p>{plan.unknowns}</p>}{plan.limitations && <p>{plan.limitations}</p>}</div>}</header>
    <section className="analysis-selection" aria-labelledby="analysis-materials-heading"><div className="analysis-section-heading"><div><span className="eyebrow">Дописи</span><h3 id="analysis-materials-heading">Які дописи стосуються цієї події?</h3></div>{eligible.length > 1 && <Button disabled={disabled || applying} onClick={() => select(selected.length === eligible.length ? [] : eligible.map((candidate) => candidate.message_id))}>{selected.length === eligible.length ? 'Зняти вибір' : 'Вибрати дописи цієї події'}</Button>}</div>
      <p className="small muted">Виберіть пов’язані дописи. Перепублікація не є незалежним підтвердженням.</p>
      <div className="analysis-candidates">{candidates.filter((candidate) => eligibleIds.has(candidate.message_id) || confirmed.has(candidate.message_id)).map((candidate) => {
        const source = messages.find((message) => message.id === candidate.message_id);
        const already = confirmed.has(candidate.message_id);
        return <article className={`analysis-candidate ${selected.includes(candidate.message_id) || already ? 'is-selected' : ''}`} key={candidate.message_id}>
          <label className="case-choice"><input type="checkbox" checked={already || selected.includes(candidate.message_id)} disabled={disabled || applying || already} onChange={(event) => select(event.target.checked ? [...selected, candidate.message_id] : selected.filter((id) => id !== candidate.message_id))} /><span><SourceLabel source={source || {}} /><strong>{excerpt(source?.title || source?.claims?.[0]?.text || candidate.quotes?.[0]?.text || 'Допис про подію')}</strong></span></label>
          <p>{candidate.reason}</p>{already && <p className="small muted">Редактор уже підтвердив зв’язок: {LINK_KINDS[candidate.existing_kind || candidate.kind]?.toLocaleLowerCase('uk-UA') || 'тип збережено'}.</p>}
          {candidate.quotes?.length > 0 && <details><summary>Показати точні фрагменти</summary>{candidate.quotes.map((quote, index) => <Snippet quote={quote} messages={messages} key={index} />)}</details>}
        </article>;
      })}</div>
      {other.length > 0 && <details className="analysis-other-materials"><summary>Інші знайдені дописи · {other.length}</summary><p className="small">Ці дописи потребують окремої перевірки. Тип зв’язку можна змінити в докладних налаштуваннях.</p>{other.map((candidate) => <article key={candidate.message_id}><SourceLabel source={messages.find((message) => message.id === candidate.message_id) || {}} /><Badge>{LINK_KINDS[candidate.kind] || 'Потрібна окрема перевірка'}</Badge><p>{candidate.reason}</p></article>)}</details>}
    </section>
    <section className="analysis-claims" aria-labelledby="analysis-claims-heading"><div className="analysis-section-heading"><div><span className="eyebrow">Твердження</span><h3 id="analysis-claims-heading">Що стверджують?</h3></div><span className="small muted">Перевірено {reviewed.length} із {claims.length}</span></div><p className="small muted">Звірте фрагменти, висновок і його межі. Позначте лише те, що перевірили.</p>
      {claims.map((original, index) => {
        const claim = { ...original, ...(edits[original.id] || {}) };
        const modified = Boolean(edits[claim.id]);
        const editing = editingId === claim.id;
        return <article className={`analysis-claim ${reviewed.includes(claim.id) ? 'is-reviewed' : ''}`} key={claim.id} aria-labelledby={`analysis-claim-${claim.id}`}>
          <header><span className="item-number">{String(index + 1).padStart(2, '0')}</span><h3 id={`analysis-claim-${claim.id}`}>{claim.text}</h3></header>
          {modified && <div className="analysis-edit-badge"><Badge tone="info">Виправлено редактором</Badge></div>}
          {editing ? <section className="analysis-claim-edit" aria-label={`Виправити висновок №${index + 1}`}>
            <h4>Правка редактора</h4>
            <label className="field-label">Формулювання твердження<textarea value={claim.text} maxLength="8000" rows="2" disabled={disabled || applying} onChange={(event) => onEdit(claim.id, { text: event.target.value })} /></label>
            <label className="field-label">Результат перевірки<select value={claim.suggested_verdict} disabled={disabled || applying} onChange={(event) => onEdit(claim.id, { suggested_verdict: event.target.value })}>{Object.entries(CASE_VERDICTS).map(([key, label]) => <option value={key} key={key}>{label}</option>)}</select></label>
            <label className="field-label">Обґрунтування висновку<textarea value={claim.explanation} maxLength="8000" rows="3" disabled={disabled || applying} onChange={(event) => onEdit(claim.id, { explanation: event.target.value })} /></label>
            <label className="field-label">Межі висновку<textarea value={claim.limitations || ''} maxLength="8000" rows="2" disabled={disabled || applying} onChange={(event) => onEdit(claim.id, { limitations: event.target.value })} /></label>
            <label className="field-label">Що ще перевірити<textarea value={claim.next_step || ''} maxLength="8000" rows="2" disabled={disabled || applying} onChange={(event) => onEdit(claim.id, { next_step: event.target.value })} /></label>
            <p className="field-hint">Фрагменти джерел залишаються точними. Після «Готово» знову підтвердьте перевірку.</p>
            <div className="case-sticky-actions"><Button icon="check" disabled={disabled || applying || !claim.text.trim() || !claim.explanation.trim()} onClick={onFinishEdit}>Готово</Button>{modified && <Button disabled={disabled || applying} onClick={() => onEdit(claim.id, editFields(original))}>Повернути пропозицію помічника</Button>}</div>
          </section> : <div className="analysis-suggested-finding"><span className="small"><strong>{modified ? 'Висновок редактора:' : 'Висновок перевірки (пропозиція):'}</strong> {CASE_VERDICTS[claim.suggested_verdict] || 'Потребує перевірки'}</span><p>{claim.explanation}</p>{claim.limitations && <p className="case-limitation"><strong>Обмеження:</strong> {claim.limitations}</p>}{claim.next_step && <p className="small"><strong>Наступний крок:</strong> {claim.next_step}</p>}<Button disabled={disabled || applying || Boolean(editingId)} onClick={() => onStartEdit(claim.id)}>Виправити висновок</Button></div>}
          {modified && <details className="analysis-original"><summary>Пропозиція помічника до правки</summary><p><strong>{original.text}</strong></p><p>{CASE_VERDICTS[original.suggested_verdict]} — {original.explanation}</p>{original.limitations && <p>{original.limitations}</p>}{original.next_step && <p>{original.next_step}</p>}</details>}
          <div className="case-source-versions analysis-source-versions">{(original.sources || []).map((quote, position) => <Snippet quote={quote} messages={messages} key={`${quote.message_id}-${position}`} />)}</div>
          {original.evidence?.length > 0 && <details className="analysis-evidence"><summary>На чому це ґрунтується? · {original.evidence.length}</summary>{original.evidence.map((quote, position) => <Snippet quote={quote} messages={messages} evidence key={`${quote.message_id}-${position}`} />)}</details>}
          <label className="case-choice analysis-reviewed-choice"><input type="checkbox" checked={reviewed.includes(claim.id)} disabled={disabled || applying || editing || !canReview(original)} onChange={(event) => setReviewed(event.target.checked ? [...reviewed, claim.id] : reviewed.filter((id) => id !== claim.id))} /><span>Я перевірив цей висновок і його підстави</span></label>
          {!canReview(original) && <p className="field-hint">Спочатку виберіть відповідні дописи вище. Інший тип зв’язку можна вказати в докладній перевірці.</p>}
        </article>;
      })}
      {!claims.length && <p className="small">Помічник не виділив тверджень. Перевірте вручну або повторіть підготовку.</p>}
    </section>
    <div className="analysis-apply"><div><strong>Зберегти перевірене</strong><p>Збережуться лише вибрані дописи й перевірені твердження. Погодження та публікація — окремо.</p></div><Button variant="primary" icon="check" loading={applying} disabled={disabled || applying || Boolean(editingId) || !reviewed.length} onClick={onApply}>Зберегти перевірене</Button></div>
    <details className="analysis-secondary"><summary>Продовжити вручну</summary><p className="small">Пропозиції залишаться в історії. Збережена перевірка ще не змінилася.</p><Button disabled={disabled || applying} onClick={onDiscard}>{Object.keys(edits).length ? 'Скасувати правки й перевірити вручну' : 'Перевірити вручну'}</Button></details>
  </div>;
}

export default function AnalysisReview({ api, value, assistant, autoStart, onAutoStartConsumed, disabled, onApplied, onReloadCase, onDirtyChange, onPresentationChange, onAccessProblem }) {
  const [job, setJob] = useState(null);
  const [loading, setLoading] = useState(true);
  const [starting, setStarting] = useState(false);
  const [applying, setApplying] = useState(false);
  const [manual, setManual] = useState(false);
  const [error, setError] = useState(null);
  const [selected, setSelected] = useState([]);
  const [reviewed, setReviewed] = useState([]);
  const [edits, setEdits] = useState({});
  const [editingId, setEditingId] = useState(null);
  const alive = useRef(true);
  const epoch = useRef(0);
  const controller = useRef(null);
  const consumed = useRef(null);
  const jobRef = useRef(null);
  const command = useRef(null);
  const caseId = value.id;
  function valid(current) { return alive.current && epoch.current === current; }
  function adopt(next) {
    if (next?.id) command.current = null;
    if (next?.id !== jobRef.current?.id) { setSelected([]); setReviewed([]); setEdits({}); setEditingId(null); }
    jobRef.current = next; setJob(next);
  }
  const read = useCallback(async (id = null) => {
    controller.current?.abort(); const request = new AbortController(); controller.current = request;
    const current = ++epoch.current;
    try {
      const result = await api(id ? `/api/editor/analysis-jobs/${encodeURIComponent(id)}` : `/api/editor/cases/${encodeURIComponent(caseId)}/analysis`, { signal: request.signal });
      if (valid(current)) { adopt(result.job || null); setError(null); }
    } catch (problem) {
      if (!valid(current) || isDiscarded(problem)) return;
      if ([401, 403, 410].includes(problem.status)) { adopt(null); onAccessProblem?.(problem); }
      else setError(problem);
    } finally { if (valid(current)) setLoading(false); }
  }, [api, caseId, onAccessProblem]);
  useEffect(() => {
    alive.current = true; read();
    return () => { alive.current = false; epoch.current += 1; controller.current?.abort(); onDirtyChange(false); };
  }, [caseId]);
  useEffect(() => {
    if (!activeJob(job) || error) return;
    const timeout = window.setTimeout(() => read(job.id), 1000);
    return () => window.clearTimeout(timeout);
  }, [job, error, read]);
  useEffect(() => {
    if (['succeeded', 'failed'].includes(job?.status)) assistant.reload();
  }, [job?.id, job?.status]);
  const stale = job?.status === 'stale' || (job?.status === 'succeeded' && job.base_version !== value.working_version);
  const presentation = manual ? 'manual' : loading || starting ? 'loading' : job?.status === 'applied' ? 'applied' : activeJob(job) ? 'preparing' : job?.status === 'succeeded' && !stale ? 'proposal' : assistant.value?.available ? 'setup' : 'manual';
  useEffect(() => { onPresentationChange(presentation); }, [presentation]);
  useEffect(() => { onDirtyChange(Boolean(selected.length || reviewed.length || Object.keys(edits).length || editingId)); }, [selected, reviewed, edits, editingId]);
  function startEdit(id) { setEditingId(id); setReviewed((current) => current.filter((entry) => entry !== id)); }
  function editClaim(id, patch) {
    const original = job?.result?.claims.find((claim) => claim.id === id);
    if (!original) return;
    setEdits((current) => {
      const next = { ...editFields(original), ...(current[id] || {}), ...patch };
      if (EDITABLE_FIELDS.every((field) => next[field] === editFields(original)[field])) { const copy = { ...current }; delete copy[id]; return copy; }
      return { ...current, [id]: next };
    });
    setReviewed((current) => current.filter((entry) => entry !== id));
  }
  async function start(key = null) {
    if (disabled || starting || applying || !assistant.value?.available) return;
    controller.current?.abort(); const request = new AbortController(); controller.current = request;
    const current = ++epoch.current;
    setStarting(true); setError(null); setManual(false); setSelected([]); setReviewed([]); setEdits({}); setEditingId(null);
    try {
      const latest = stale || job?.status === 'failed' ? await onReloadCase() : value;
      if (!valid(current) || !latest) return;
      const body = !key && command.current?.uncertain && !stale ? command.current.body : { expected_version: latest.working_version, idempotency_key: key || newId('analysis') };
      command.current = { body, uncertain: false };
      const result = await api(`/api/editor/cases/${encodeURIComponent(caseId)}/analysis`, { method: 'POST', signal: request.signal, body });
      if (valid(current)) { command.current = null; adopt(result.job); }
    } catch (problem) {
      if (!valid(current) || isDiscarded(problem)) return;
      if ([401, 403, 410].includes(problem.status)) { adopt(null); onAccessProblem?.(problem); }
      else if (problem.status === 409 && problem.detail?.code === 'analysis_in_progress') {
        command.current = null; setStarting(false); setLoading(false);
        await read(problem.detail.job_id || null);
      } else {
        setError(problem);
        if (problem.status === 0 && command.current) command.current.uncertain = true;
        if (problem.status === 409 && ['analysis_stale', 'version_conflict'].includes(problem.detail?.code)) { command.current = null; adopt({ ...(job || {}), status: 'stale' }); }
      }
    } finally { if (valid(current)) { setStarting(false); setLoading(false); } }
  }
  useEffect(() => {
    if (!autoStart || consumed.current === autoStart || loading || assistant.loading) return;
    consumed.current = autoStart; onAutoStartConsumed?.();
    if (assistant.value?.available && !activeJob(job)) start(autoStart);
  }, [autoStart, loading, assistant.loading, assistant.value]);
  async function apply() {
    if (!job || disabled || applying || editingId || !reviewed.length || stale) return;
    const current = epoch.current; setApplying(true); setError(null);
    const claimEdits = reviewed.filter((id) => edits[id]).map((id) => ({ id, ...editFields(edits[id]) }));
    try {
      const result = await api(`/api/editor/analysis-jobs/${encodeURIComponent(job.id)}/apply`, { method: 'POST', body: { expected_version: value.working_version, selected_message_ids: selected, reviewed_claim_ids: reviewed, ...(claimEdits.length ? { claim_edits: claimEdits } : {}) } });
      if (!valid(current)) return;
      setSelected([]); setReviewed([]); setEdits({}); setEditingId(null); onDirtyChange(false);
      adopt({ ...job, status: 'applied', applied_version: result.working_version });
      onApplied(result);
    } catch (problem) {
      if (!valid(current) || isDiscarded(problem)) return;
      if ([401, 403, 410].includes(problem.status)) { adopt(null); onAccessProblem?.(problem); }
      else { setError(problem); if (problem.status === 409 && ['analysis_stale', 'version_conflict'].includes(problem.detail?.code)) { adopt({ ...job, status: 'stale' }); setSelected([]); setReviewed([]); } }
    } finally { if (valid(current)) setApplying(false); }
  }
  function manualReview() { setSelected([]); setReviewed([]); setEdits({}); setEditingId(null); onDirtyChange(false); setManual(true); }
  const modeNotice = assistant.value?.mode === 'demo' ? 'Навчальний приклад — усі дані вигадані. Справжній ШІ не підключений.' : 'Пропозиції ШІ перевіряє редактор. Оригінали бачить лише редакція.';
  if (loading) return <section className="case-panel"><LoadingState label="Відкриваємо підготовлену перевірку…" /></section>;
  if (!assistant.loading && !assistant.value?.available && !job && !starting) return <section className="case-panel"><h2>Продовжуйте перевірку вручну</h2><AnalysisAvailability assistant={assistant} /></section>;
  if (manual) return <details className="case-panel analysis-secondary"><summary>Помічник перевірки</summary><AnalysisAvailability assistant={assistant} /><Button disabled={disabled || !assistant.value?.available} onClick={() => { setManual(false); if (!job || ['failed', 'stale', 'applied'].includes(job.status)) start(); }}>Повернутися до помічника</Button></details>;
  if (job?.status === 'applied' && !starting) return <details className="case-panel analysis-secondary"><summary>Пропозиції перевірено й збережено</summary><p className="small">Редактор зберіг версію {job.applied_version}. Далі — погодження та публікація.</p><p className="small muted">{modeNotice}</p><Button disabled={disabled || !assistant.value?.available} onClick={() => start()}>Підготувати нові пропозиції</Button></details>;
  return <section className="analysis-review case-panel">
    <ErrorNotice error={error} action={<Button disabled={starting || applying} onClick={() => read(job?.id || null)}>Перевірити стан підготовки</Button>} />
    {starting || activeJob(job) ? <div className="analysis-progress" role="status" aria-live="polite"><span className="spinner" /><div><h2>{assistant.value?.mode === 'demo' ? 'Готуємо навчальний приклад' : 'Готуємо пропозиції для перевірки'}</h2><p>{job?.progress?.message || 'Шукаємо пов’язані дописи й виділяємо окремі твердження.'}</p><p className="small muted">{modeNotice} Можна повернутися пізніше: підготовка триває на сервері.</p></div></div>
      : job?.status === 'succeeded' && job.result && !stale ? <><p className="small muted">{modeNotice}</p><p className="analysis-scope small">Опрацьовано: {job.metadata?.selected_count ?? '—'} дописів із {job.metadata?.corpus_count ?? '—'} доступних.{job.metadata?.truncated_message_ids?.length > 0 ? ` Текст ${job.metadata.truncated_message_ids.length} дописів скорочено для аналізу. Повні оригінали доступні в докладній перевірці.` : ''}</p><AnalysisProposal job={job} value={value} disabled={disabled} applying={applying} selected={selected} reviewed={reviewed} edits={edits} editingId={editingId} onStartEdit={startEdit} onEdit={editClaim} onFinishEdit={() => setEditingId(null)} setSelected={setSelected} setReviewed={setReviewed} onApply={apply} onDiscard={manualReview} /></>
        : <div className="analysis-start"><div><h2>{stale ? 'Дописи або перевірка змінилися' : job?.status === 'failed' ? 'Підготовку не завершено' : 'Підготувати перевірку'}</h2><p>{stale ? 'Ці пропозиції застаріли. Підготуйте їх заново за актуальними дописами.' : job?.status === 'failed' ? job.error?.message || 'Не вдалося підготувати результат. Збережена перевірка не змінилася.' : 'Помічник знайде пов’язані дописи й запропонує висновки з їхніми обмеженнями.'}</p><AnalysisAvailability assistant={assistant} /></div><div className="case-sticky-actions"><Button variant="primary" icon="search" disabled={disabled || assistant.loading || !assistant.value?.available} onClick={() => start()}>{stale || job?.status === 'failed' ? 'Спробувати ще раз' : analysisActionLabel(assistant.value)}</Button><Button disabled={disabled} onClick={manualReview}>Перевірити вручну</Button></div></div>}
  </section>;
}
