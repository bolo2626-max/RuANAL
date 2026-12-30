import React, { useCallback, useEffect, useRef, useState } from 'react';
import { isDiscarded } from './api.js';
import { Badge, Button, ErrorNotice, LoadingState, Notice } from './ui.jsx';
import { CASE_VERDICTS, EVIDENCE_RELATIONS, LINK_KINDS, SourceLabel, newId } from './caseUi.jsx';

export const analysisActionLabel = (status) => status?.mode === 'demo' ? 'Подготовить учебный разбор' : 'Разобрать с ИИ';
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
  if (assistant.loading) return <p className="small muted" role="status">Проверяем доступность помощника…</p>;
  if (assistant.error) return <div className="assistant-availability"><span>Помощник пока недоступен. Ручной разбор работает.</span><Button onClick={assistant.reload}>Проверить подключение</Button></div>;
  if (!assistant.value?.available) return <p className="small muted">Помощник не подключён. Можно начать ручной разбор; модель подключает администратор.</p>;
  if (assistant.value.mode === 'openai_compatible' && !assistant.value.live_model_connected) return <p className="small muted assistant-mode">Подключение настроено; первый запрос ещё не проверен. ИИ подготовит предложения, которые проверит редактор.</p>;
  return <p className="small muted assistant-mode">{assistant.value.mode === 'demo' ? 'Учебный помощник · работает по сценарию, языковая модель не подключена.' : 'ИИ подготовит предложения по доступным сообщениям. Вы проверите их перед применением.'}</p>;
}

function Snippet({ quote, messages, evidence = false }) {
  const source = messages.find((message) => message.id === quote.message_id);
  return <div className={`analysis-snippet stream-${source?.stream || 'unknown'}`}>
    <SourceLabel source={{ ...(source || {}), reporting_role: quote.reporting_role || source?.reporting_role || source?.source_metadata?.reporting_role }} />
    {evidence && quote.relation && <Badge>{EVIDENCE_RELATIONS[quote.relation] || 'Связь требует проверки'}</Badge>}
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
  return <div className="analysis-proposal" aria-label="Предложения помощника для проверки">
    <header className="analysis-proposal-heading"><Badge tone="info">Предложения · ещё не решение редакции</Badge><h2>{plan.title}</h2><p>{plan.summary}</p>{(plan.unknowns || plan.limitations) && <div className="case-unknowns"><strong>Что пока нельзя установить</strong>{plan.unknowns && <p>{plan.unknowns}</p>}{plan.limitations && <p>{plan.limitations}</p>}</div>}</header>
    <section className="analysis-selection" aria-labelledby="analysis-materials-heading"><div className="analysis-section-heading"><div><span className="eyebrow">Сначала материалы</span><h3 id="analysis-materials-heading">Что относится к этому эпизоду?</h3></div>{eligible.length > 1 && <Button disabled={disabled || applying} onClick={() => select(selected.length === eligible.length ? [] : eligible.map((candidate) => candidate.message_id))}>{selected.length === eligible.length ? 'Снять выбор материалов' : 'Выбрать материалы эпизода'}</Button>}</div>
      <p className="small muted">Выберите связанные сообщения. Общая формулировка или перепечатка не становятся независимым подтверждением.</p>
      <div className="analysis-candidates">{candidates.filter((candidate) => eligibleIds.has(candidate.message_id) || confirmed.has(candidate.message_id)).map((candidate) => {
        const source = messages.find((message) => message.id === candidate.message_id);
        const already = confirmed.has(candidate.message_id);
        return <article className={`analysis-candidate ${selected.includes(candidate.message_id) || already ? 'is-selected' : ''}`} key={candidate.message_id}>
          <label className="case-choice"><input type="checkbox" checked={already || selected.includes(candidate.message_id)} disabled={disabled || applying || already} onChange={(event) => select(event.target.checked ? [...selected, candidate.message_id] : selected.filter((id) => id !== candidate.message_id))} /><span><SourceLabel source={source || {}} /><strong>{excerpt(source?.title || source?.claims?.[0]?.text || candidate.quotes?.[0]?.text || 'Материал эпизода')}</strong></span></label>
          <p>{candidate.reason}</p>{already && <p className="small muted">Связь уже подтверждена редактором: {LINK_KINDS[candidate.existing_kind || candidate.kind]?.toLocaleLowerCase('ru') || 'тип сохранён'}.</p>}
          {candidate.quotes?.length > 0 && <details><summary>Посмотреть точные фрагменты</summary>{candidate.quotes.map((quote, index) => <Snippet quote={quote} messages={messages} key={index} />)}</details>}
        </article>;
      })}</div>
      {other.length > 0 && <details className="analysis-other-materials"><summary>Другие найденные материалы · {other.length}</summary><p className="small">Они не включаются в эпизод этой кнопкой. Другую связь или прежнее отклонение можно пересмотреть в подробной проверке.</p>{other.map((candidate) => <article key={candidate.message_id}><SourceLabel source={messages.find((message) => message.id === candidate.message_id) || {}} /><Badge>{LINK_KINDS[candidate.kind] || 'Нужна отдельная проверка'}</Badge><p>{candidate.reason}</p></article>)}</details>}
    </section>
    <section className="analysis-claims" aria-labelledby="analysis-claims-heading"><div className="analysis-section-heading"><div><span className="eyebrow">Затем утверждения</span><h3 id="analysis-claims-heading">Проверьте каждый вывод</h3></div><span className="small muted">Отмечено {reviewed.length} из {claims.length}</span></div><p className="small muted">Сверьте точные фрагменты, вывод и его ограничения. Отметьте только те формулировки, которые готовы принять в редакционный черновик.</p>
      {claims.map((original, index) => {
        const claim = { ...original, ...(edits[original.id] || {}) };
        const modified = Boolean(edits[claim.id]);
        const editing = editingId === claim.id;
        return <article className={`analysis-claim ${reviewed.includes(claim.id) ? 'is-reviewed' : ''}`} key={claim.id} aria-labelledby={`analysis-claim-${claim.id}`}>
          <header><span className="item-number">{String(index + 1).padStart(2, '0')}</span><h3 id={`analysis-claim-${claim.id}`}>{claim.text}</h3></header>
          {modified && <div className="analysis-edit-badge"><Badge tone="info">Исправлено редактором</Badge></div>}
          {editing ? <section className="analysis-claim-edit" aria-label={`Исправить вывод №${index + 1}`}>
            <h4>Редакторская правка</h4>
            <label className="field-label">Формулировка утверждения<textarea value={claim.text} maxLength="8000" rows="2" disabled={disabled || applying} onChange={(event) => onEdit(claim.id, { text: event.target.value })} /></label>
            <label className="field-label">Результат проверки<select value={claim.suggested_verdict} disabled={disabled || applying} onChange={(event) => onEdit(claim.id, { suggested_verdict: event.target.value })}>{Object.entries(CASE_VERDICTS).map(([key, label]) => <option value={key} key={key}>{label}</option>)}</select></label>
            <label className="field-label">Обоснование вывода<textarea value={claim.explanation} maxLength="8000" rows="3" disabled={disabled || applying} onChange={(event) => onEdit(claim.id, { explanation: event.target.value })} /></label>
            <label className="field-label">Ограничения вывода<textarea value={claim.limitations || ''} maxLength="8000" rows="2" disabled={disabled || applying} onChange={(event) => onEdit(claim.id, { limitations: event.target.value })} /></label>
            <label className="field-label">Что ещё проверить<textarea value={claim.next_step || ''} maxLength="8000" rows="2" disabled={disabled || applying} onChange={(event) => onEdit(claim.id, { next_step: event.target.value })} /></label>
            <p className="field-hint">Источники и точные фрагменты остаются прежними. После «Готово» ещё раз отметьте вывод как проверенный.</p>
            <div className="case-sticky-actions"><Button icon="check" disabled={disabled || applying || !claim.text.trim() || !claim.explanation.trim()} onClick={onFinishEdit}>Готово</Button>{modified && <Button disabled={disabled || applying} onClick={() => onEdit(claim.id, editFields(original))}>Вернуть предложение помощника</Button>}</div>
          </section> : <div className="analysis-suggested-finding"><span className="small"><strong>{modified ? 'Редакторская формулировка:' : 'Предложенный результат:'}</strong> {CASE_VERDICTS[claim.suggested_verdict] || 'Требует проверки'}</span><p>{claim.explanation}</p>{claim.limitations && <p className="case-limitation"><strong>Ограничения:</strong> {claim.limitations}</p>}{claim.next_step && <p className="small"><strong>Следующий шаг:</strong> {claim.next_step}</p>}<Button disabled={disabled || applying || Boolean(editingId)} onClick={() => onStartEdit(claim.id)}>Исправить вывод</Button></div>}
          {modified && <details className="analysis-original"><summary>Предложение помощника до правки</summary><p><strong>{original.text}</strong></p><p>{CASE_VERDICTS[original.suggested_verdict]} — {original.explanation}</p>{original.limitations && <p>{original.limitations}</p>}{original.next_step && <p>{original.next_step}</p>}</details>}
          <div className="case-source-versions analysis-source-versions">{(original.sources || []).map((quote, position) => <Snippet quote={quote} messages={messages} key={`${quote.message_id}-${position}`} />)}</div>
          {original.evidence?.length > 0 && <details className="analysis-evidence"><summary>На какие фрагменты опирается предложение · {original.evidence.length}</summary>{original.evidence.map((quote, position) => <Snippet quote={quote} messages={messages} evidence key={`${quote.message_id}-${position}`} />)}</details>}
          <label className="case-choice analysis-reviewed-choice"><input type="checkbox" checked={reviewed.includes(claim.id)} disabled={disabled || applying || editing || !canReview(original)} onChange={(event) => setReviewed(event.target.checked ? [...reviewed, claim.id] : reviewed.filter((id) => id !== claim.id))} /><span>Проверил формулировку, основания и ограничения</span></label>
          {!canReview(original) && <p className="field-hint">Сначала выберите относящиеся к этому выводу материалы выше. Для остальных типов связи используйте подробную проверку.</p>}
        </article>;
      })}
      {!claims.length && <p className="small">Помощник не выделил утверждений для принятия. Продолжите проверку вручную или повторите подготовку.</p>}
    </section>
    <div className="analysis-apply"><div><strong>Принять проверенное в черновик</strong><p>Только отмеченные утверждения и выбранные связи. Утверждение версии и публикация будут отдельными действиями.</p></div><Button variant="primary" icon="check" loading={applying} disabled={disabled || applying || Boolean(editingId) || !reviewed.length} onClick={onApply}>Применить проверенный разбор</Button></div>
    <details className="analysis-secondary"><summary>Продолжить вручную</summary><p className="small">Предложения останутся в истории подготовки. Редакционный разбор ещё не изменён.</p><Button disabled={disabled || applying} onClick={onDiscard}>{Object.keys(edits).length ? 'Отменить правки и перейти к ручной проверке' : 'Перейти к ручной проверке'}</Button></details>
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
  const modeNotice = assistant.value?.mode === 'demo' ? 'Учебная подготовка по сценарию. Языковая модель не подключена.' : 'Предложения ИИ проверяет редактор. Исходные фрагменты остаются в редакторском пространстве.';
  if (loading) return <section className="case-panel"><LoadingState label="Проверяем подготовленный разбор…" /></section>;
  if (!assistant.loading && !assistant.value?.available && !job && !starting) return <section className="case-panel"><h2>Продолжайте проверку вручную</h2><AnalysisAvailability assistant={assistant} /></section>;
  if (manual) return <details className="case-panel analysis-secondary"><summary>Помощник разбора</summary><AnalysisAvailability assistant={assistant} /><Button disabled={disabled || !assistant.value?.available} onClick={() => { setManual(false); if (!job || ['failed', 'stale', 'applied'].includes(job.status)) start(); }}>Вернуться к помощнику</Button></details>;
  if (job?.status === 'applied' && !starting) return <details className="case-panel analysis-secondary"><summary>Предложения проверены и применены</summary><p className="small">Принята редактором версия {job.applied_version}. Далее — отдельное утверждение и публикация.</p><p className="small muted">{modeNotice}</p><Button disabled={disabled || !assistant.value?.available} onClick={() => start()}>Подготовить новые предложения</Button></details>;
  return <section className="analysis-review case-panel">
    <ErrorNotice error={error} action={<Button disabled={starting || applying} onClick={() => read(job?.id || null)}>Проверить состояние подготовки</Button>} />
    {starting || activeJob(job) ? <div className="analysis-progress" role="status" aria-live="polite"><span className="spinner" /><div><h2>{assistant.value?.mode === 'demo' ? 'Готовим учебный разбор' : 'Готовим предложения для проверки'}</h2><p>{job?.progress?.message || 'Сопоставляем доступные сообщения и выделяем отдельные утверждения.'}</p><p className="small muted">{modeNotice} Можно вернуться позже: задача выполняется на сервере.</p></div></div>
      : job?.status === 'succeeded' && job.result && !stale ? <><p className="small muted">{modeNotice}</p><p className="analysis-scope small">Охват подготовки: {job.metadata?.selected_count ?? '—'} сообщений из {job.metadata?.corpus_count ?? '—'} доступных.{job.metadata?.truncated_message_ids?.length > 0 ? ` Текст ${job.metadata.truncated_message_ids.length} сообщений сокращён для анализа; полные исходники доступны в подробной проверке.` : ''}</p><AnalysisProposal job={job} value={value} disabled={disabled} applying={applying} selected={selected} reviewed={reviewed} edits={edits} editingId={editingId} onStartEdit={startEdit} onEdit={editClaim} onFinishEdit={() => setEditingId(null)} setSelected={setSelected} setReviewed={setReviewed} onApply={apply} onDiscard={manualReview} /></>
        : <div className="analysis-start"><div><h2>{stale ? 'Материалы или разбор изменились' : job?.status === 'failed' ? 'Подготовка не завершилась' : 'Подготовить разбор к проверке'}</h2><p>{stale ? 'Предложения относятся к прежнему состоянию. Подготовьте их заново по текущим материалам.' : job?.status === 'failed' ? job.error?.message || 'Не удалось получить проверяемый результат. Редакционный разбор сохранён без изменений.' : 'Помощник предложит связанные материалы, отдельные утверждения и выводы с ограничениями.'}</p><AnalysisAvailability assistant={assistant} /></div><div className="case-sticky-actions"><Button variant="primary" icon="search" disabled={disabled || assistant.loading || !assistant.value?.available} onClick={() => start()}>{stale || job?.status === 'failed' ? 'Повторить подготовку' : analysisActionLabel(assistant.value)}</Button><Button disabled={disabled} onClick={manualReview}>Проверить вручную</Button></div></div>}
  </section>;
}
