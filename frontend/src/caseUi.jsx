import React from 'react';
import { Badge, EmptyState, formatDate, Icon, SyntheticBadge } from './ui.jsx';

export const CASE_VERDICTS = {
  unverified: 'Ще не перевірено',
  supported: 'Підтверджено',
  refuted: 'Спростовано',
  unsupported: 'У перевірених матеріалах підтверджень не знайдено',
  insufficient: 'Недостатньо даних',
};
export const EVIDENCE_RELATIONS = { supports: 'Підтримує', contradicts: 'Суперечить', context: 'Дає контекст', inconclusive: 'Не дає змоги перевірити' };
export const CHECK_STATES = { unreviewed: 'Не перевірено', confirmed: 'Перевірено', inconclusive: 'Не встановлено' };
export const CHECK_FIELDS = { origin: 'Походження', location: 'Місце', time: 'Час', integrity: 'Цілісність' };
export const LINK_KINDS = { about_event: 'Допис про цю подію', reused_media: 'Повторне використання медіа', narrative: 'Спільний наратив' };
export const REPORTING_ROLES = { assertion: 'Стверджує', reprint: 'Перепублікація', translation: 'Переклад', citation: 'Цитує для перевірки', correction: 'Уточнення', unknown: 'Роль не встановлено' };
export const ARTICLE_STATES = { draft: 'Чернетка', submitted: 'На перевірці', in_review: 'На перевірці', changes_requested: 'Потрібні правки', approved: 'Погоджено' };
export const newId = (prefix) => `${prefix}_${globalThis.crypto?.randomUUID?.() || `${Date.now()}_${Math.random().toString(16).slice(2)}`}`;

export function Verdict({ value }) { return <Badge tone={value === 'supported' ? 'success' : value === 'refuted' ? 'warning' : 'neutral'}>{CASE_VERDICTS[value] || 'Оцінку не вказано'}</Badge>; }

export function SourceLabel({ source }) {
  const reportingRole = source.reporting_role || source.source_metadata?.reporting_role;
  return <div className="case-source-label"><Badge tone={source.stream === 'ua' ? 'info' : 'neutral'}>{source.stream === 'ua' ? 'UA' : source.stream === 'ru' ? 'RU' : 'Джерело'}</Badge><strong>{source.source_name || 'Назву не вказано'}</strong><time dateTime={source.published_at || undefined}>{formatDate(source.published_at)}</time>{reportingRole && <Badge>{REPORTING_ROLES[reportingRole] || 'Роль не встановлено'}</Badge>}{source.material_relation && source.material_relation !== 'about_event' && <Badge tone="warning">{LINK_KINDS[source.material_relation]}</Badge>}</div>;
}

export function SectionTitle({ step, title, children }) { return <div className="section-heading">{step && <span className="section-step">{step}</span>}<div><h3>{title}</h3>{children && <p>{children}</p>}</div></div>; }

export function CaseStatus({ value }) {
  if (value.publication_status === 'withdrawn') return <Badge tone="warning">Перевірку відкликано</Badge>;
  if (value.publication_status === 'published') return <Badge tone="success">Версію опубліковано {value.published_version}</Badge>;
  if (value.draft_status === 'approved') return <Badge tone="info">Погоджено — очікує публікації</Badge>;
  return <Badge>Робоча перевірка</Badge>;
}

function EvidenceView({ evidence, relation, explanation }) {
  return <div className="case-evidence-view">
    <div className="case-evidence-top"><Badge icon="document">{evidence.kind === 'video' || evidence.kind === 'video_description' ? 'Матеріал про відео' : evidence.kind === 'document' ? 'Документ' : 'Матеріал для перевірки'}</Badge>{relation && <Badge>{EVIDENCE_RELATIONS[relation] || relation}</Badge>}{evidence.material_relation && <Badge>{LINK_KINDS[evidence.material_relation]}</Badge>}</div>
    {evidence.source_name && <SourceLabel source={evidence} />}
    {evidence.locator && <p className="small"><strong>Фрагмент:</strong> {evidence.locator}</p>}
    <p>{evidence.observation || evidence.summary}</p>
    {explanation && <p><strong>Зв’язок із твердженням:</strong> {explanation}</p>}
    {evidence.limitations && <p className="case-limitation"><strong>Межі висновку:</strong> {evidence.limitations}</p>}
    {evidence.checks && <div className="case-check-summary">{Object.entries(CHECK_FIELDS).map(([field, label]) => { const check = evidence.checks[field]; return check ? <span key={field}><strong>{label}:</strong> {CHECK_STATES[typeof check === 'string' ? check : check.status] || 'Не встановлено'}{typeof check === 'object' && check.note ? ` — ${check.note}` : ''}</span> : null; })}</div>}
  </div>;
}

/** Public projections only. No raw fields or URLs are consulted by this view. */
export function CaseDocument({ value, children, preview = false }) {
  const claims = value.claims || [];
  const evidenceById = new Map((value.evidence || []).map((entry) => [entry.id, entry]));
  const unknown = claims.filter((claim) => claim.next_step || claim.limitations || ['unverified', 'insufficient', 'unsupported'].includes(claim.verdict));
  return <article className="case-document" aria-label={preview ? 'Попередній перегляд перевірки' : 'Погоджена перевірка'}>
    <header className="case-document-header"><div className="case-document-kicker"><span className="eyebrow">Перевірка події{value.revision ? ` · версія ${value.revision}` : ''}</span>{value.synthetic && <SyntheticBadge />}</div><h2>{value.title}</h2><p className="case-intro">{value.summary}</p><div className="event-metadata"><span><Icon name="location" size={15} />{value.location || 'Місце не встановлено'}</span><span><Icon name="clock" size={15} />{value.event_at ? formatDate(value.event_at) : 'Час події не встановлено'}</span></div>{!preview && <p className="small muted">Погоджено {formatDate(value.approved_at)} · опубліковано {formatDate(value.published_at)}</p>}{children}</header>
    <div className="case-provenance-counts"><span><strong>{value.publication_count ?? '—'}</strong> включених дописів</span><span><strong>{value.chain_count ?? '—'}</strong> ланцюжків походження тверджень</span><p>Перепублікації й цитування не є незалежними підтвердженнями.</p></div><section className="case-overview"><div><h3>Висновок перевірки</h3><ul>{claims.map((claim) => <li key={claim.id}><p><strong>{claim.text}</strong></p><Verdict value={claim.verdict} /><p>{claim.explanation || 'Перевірку ще не завершено.'}</p></li>)}</ul></div><div><h3>Що стверджують?</h3><ol>{claims.map((claim) => <li key={claim.id}>{claim.text}</li>)}</ol></div><div><h3>Що ще невідомо</h3>{value.unknowns && <p>{Array.isArray(value.unknowns) ? value.unknowns.join(' ') : value.unknowns}</p>}{unknown.length ? <ul>{unknown.map((claim) => <li key={claim.id}>{claim.next_step || claim.limitations || `${claim.text} — ${CASE_VERDICTS[claim.verdict]?.toLocaleLowerCase('uk-UA')}`}</li>)}</ul> : <p>Обмеження кожного матеріалу наведено нижче.</p>}</div>{value.context_limitations && <p>{value.context_limitations}</p>}</section>
    <div className="case-claims">{claims.map((claim, index) => {
      const sources = claim.attributions || [];
      const evidence = claim.evidence_summaries || (claim.evidence_links || []).map((link) => ({ ...evidenceById.get(link.evidence_id), relation: link.relation, explanation: link.explanation })).filter((entry) => entry.id);
      return <section className="case-claim" key={claim.id} aria-labelledby={`public-claim-${claim.id}`}><header><span className="item-number">{String(index + 1).padStart(2, '0')}</span><h3 id={`public-claim-${claim.id}`}>{claim.text}</h3><Verdict value={claim.verdict} /></header>
        <div className="case-finding"><h4>Висновок перевірки</h4><p>{claim.explanation || 'Перевірку ще не завершено.'}</p>{claim.limitations && <p><strong>Обмеження:</strong> {claim.limitations}</p>}{claim.next_step && <p><strong>Наступний крок:</strong> {claim.next_step}</p>}</div>
        {sources.length > 0 && <section className="case-versions"><h4>Хто й що повідомляє</h4><div className="case-source-versions">{sources.map((source, sourceIndex) => <div key={`${source.source_name}-${sourceIndex}`} className={`case-source-version stream-${source.stream}`}><SourceLabel source={source} />{(source.text || source.statement) && <p>{source.text || source.statement}</p>}{source.chain_id && <span className="small muted">Походження: {source.chain_id}</span>}</div>)}</div></section>}
        <section className="case-evidence-list"><h4>На чому це ґрунтується?</h4>{evidence.length ? evidence.map((entry, evidenceIndex) => <EvidenceView key={entry.id || evidenceIndex} evidence={entry} relation={entry.relation} explanation={entry.explanation} />) : <p className="muted">У цій версії не вказано достатніх підстав для висновку.</p>}</section>
      </section>;
    })}{!claims.length && <EmptyState compact title="Твердження ще не підготовлено">Редактор сформулює їх і вкаже підстави.</EmptyState>}</div>
    {value.timeline?.length > 0 && <section className="case-timeline"><SectionTitle title="Як поширювалися дописи">Перший знайдений допис не обов’язково є першоджерелом.</SectionTitle><ol>{value.timeline.map((entry, index) => <li key={entry.id || index}><SourceLabel source={entry} />{entry.summary && <p>{entry.summary}</p>}{entry.relation_type && <Badge>{REPORTING_ROLES[entry.relation_type] || entry.relation_type}</Badge>}</li>)}</ol></section>}
  </article>;
}
