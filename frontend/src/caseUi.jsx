import React from 'react';
import { Badge, EmptyState, formatDate, Icon, SyntheticBadge } from './ui.jsx';

export const CASE_VERDICTS = {
  unverified: 'Ещё не проверено',
  supported: 'Подтверждено',
  refuted: 'Опровергнуто',
  unsupported: 'Подтверждений в проверенных материалах не найдено',
  insufficient: 'Данных недостаточно',
};
export const EVIDENCE_RELATIONS = { supports: 'Поддерживает', contradicts: 'Противоречит', context: 'Даёт контекст', inconclusive: 'Не позволяет проверить' };
export const CHECK_STATES = { unreviewed: 'Не проверено', confirmed: 'Проверено', inconclusive: 'Не установлено' };
export const CHECK_FIELDS = { origin: 'Происхождение', location: 'Место', time: 'Время', integrity: 'Целостность' };
export const LINK_KINDS = { about_event: 'Сообщение об этом эпизоде', reused_media: 'Повторное использование медиа', narrative: 'Общий нарратив' };
export const REPORTING_ROLES = { assertion: 'Утверждает', reprint: 'Перепечатка', translation: 'Перевод', citation: 'Цитирует для проверки', correction: 'Уточнение', unknown: 'Роль не установлена' };
export const ARTICLE_STATES = { draft: 'Черновик', submitted: 'На проверке', in_review: 'На проверке', changes_requested: 'Нужны правки', approved: 'Утверждён' };
export const newId = (prefix) => `${prefix}_${globalThis.crypto?.randomUUID?.() || `${Date.now()}_${Math.random().toString(16).slice(2)}`}`;

export function Verdict({ value }) { return <Badge tone={value === 'supported' ? 'success' : value === 'refuted' ? 'warning' : 'neutral'}>{CASE_VERDICTS[value] || 'Оценка не указана'}</Badge>; }

export function SourceLabel({ source }) {
  const reportingRole = source.reporting_role || source.source_metadata?.reporting_role;
  return <div className="case-source-label"><Badge tone={source.stream === 'ua' ? 'info' : 'neutral'}>{source.stream === 'ua' ? 'UA' : source.stream === 'ru' ? 'RU' : 'Источник'}</Badge><strong>{source.source_name || 'Название не указано'}</strong><time dateTime={source.published_at || undefined}>{formatDate(source.published_at)}</time>{reportingRole && <Badge>{REPORTING_ROLES[reportingRole] || 'Роль не установлена'}</Badge>}{source.material_relation && source.material_relation !== 'about_event' && <Badge tone="warning">{LINK_KINDS[source.material_relation]}</Badge>}</div>;
}

export function SectionTitle({ step, title, children }) { return <div className="section-heading">{step && <span className="section-step">{step}</span>}<div><h3>{title}</h3>{children && <p>{children}</p>}</div></div>; }

export function CaseStatus({ value }) {
  if (value.publication_status === 'withdrawn') return <Badge tone="warning">Разбор отозван</Badge>;
  if (value.publication_status === 'published') return <Badge tone="success">Опубликована версия {value.published_version}</Badge>;
  if (value.draft_status === 'approved') return <Badge tone="info">Утверждён · ожидает публикации</Badge>;
  return <Badge>Рабочий разбор</Badge>;
}

function EvidenceView({ evidence, relation, explanation }) {
  return <div className="case-evidence-view">
    <div className="case-evidence-top"><Badge icon="document">{evidence.kind === 'video' || evidence.kind === 'video_description' ? 'Материал о видео' : evidence.kind === 'document' ? 'Документ' : 'Материал для проверки'}</Badge>{relation && <Badge>{EVIDENCE_RELATIONS[relation] || relation}</Badge>}{evidence.material_relation && <Badge>{LINK_KINDS[evidence.material_relation]}</Badge>}</div>
    {evidence.source_name && <SourceLabel source={evidence} />}
    {evidence.locator && <p className="small"><strong>Фрагмент:</strong> {evidence.locator}</p>}
    <p>{evidence.observation || evidence.summary}</p>
    {explanation && <p><strong>Связь с утверждением:</strong> {explanation}</p>}
    {evidence.limitations && <p className="case-limitation"><strong>Границы вывода:</strong> {evidence.limitations}</p>}
    {evidence.checks && <div className="case-check-summary">{Object.entries(CHECK_FIELDS).map(([field, label]) => { const check = evidence.checks[field]; return check ? <span key={field}><strong>{label}:</strong> {CHECK_STATES[typeof check === 'string' ? check : check.status] || 'Не установлено'}{typeof check === 'object' && check.note ? ` — ${check.note}` : ''}</span> : null; })}</div>}
  </div>;
}

/** Public projections only. No raw fields or URLs are consulted by this view. */
export function CaseDocument({ value, children, preview = false }) {
  const claims = value.claims || [];
  const evidenceById = new Map((value.evidence || []).map((entry) => [entry.id, entry]));
  const unknown = claims.filter((claim) => claim.next_step || claim.limitations || ['unverified', 'insufficient', 'unsupported'].includes(claim.verdict));
  return <article className="case-document" aria-label={preview ? 'Предпросмотр разбора' : 'Утверждённый разбор'}>
    <header className="case-document-header"><div className="case-document-kicker"><span className="eyebrow">Разбор эпизода{value.revision ? ` · версия ${value.revision}` : ''}</span>{value.synthetic && <SyntheticBadge />}</div><h2>{value.title}</h2><p className="case-intro">{value.summary}</p><div className="event-metadata"><span><Icon name="location" size={15} />{value.location || 'Место не установлено'}</span><span><Icon name="clock" size={15} />{value.event_at ? formatDate(value.event_at) : 'Время эпизода не установлено'}</span></div>{!preview && <p className="small muted">Утверждено {formatDate(value.approved_at)} · опубликовано {formatDate(value.published_at)}</p>}{children}</header>
    <div className="case-provenance-counts"><span><strong>{value.publication_count ?? '—'}</strong> включённых публикаций</span><span><strong>{value.chain_count ?? '—'}</strong> цепочек происхождения утверждений</span><p>Перепечатки и цитирование не создают независимое подтверждение.</p></div><section className="case-overview"><div><h3>Что установлено</h3><ul>{claims.map((claim) => <li key={claim.id}><p><strong>{claim.text}</strong></p><Verdict value={claim.verdict} /><p>{claim.explanation || 'Проверка ещё не завершена.'}</p></li>)}</ul></div><div><h3>Что проверяем</h3><ol>{claims.map((claim) => <li key={claim.id}>{claim.text}</li>)}</ol></div><div><h3>Что ещё неизвестно</h3>{value.unknowns && <p>{Array.isArray(value.unknowns) ? value.unknowns.join(' ') : value.unknowns}</p>}{unknown.length ? <ul>{unknown.map((claim) => <li key={claim.id}>{claim.next_step || claim.limitations || `${claim.text} — ${CASE_VERDICTS[claim.verdict]?.toLocaleLowerCase('ru')}`}</li>)}</ul> : <p>Ограничения конкретных материалов приведены ниже.</p>}</div>{value.context_limitations && <p>{value.context_limitations}</p>}</section>
    <div className="case-claims">{claims.map((claim, index) => {
      const sources = claim.attributions || [];
      const evidence = claim.evidence_summaries || (claim.evidence_links || []).map((link) => ({ ...evidenceById.get(link.evidence_id), relation: link.relation, explanation: link.explanation })).filter((entry) => entry.id);
      return <section className="case-claim" key={claim.id} aria-labelledby={`public-claim-${claim.id}`}><header><span className="item-number">{String(index + 1).padStart(2, '0')}</span><h3 id={`public-claim-${claim.id}`}>{claim.text}</h3><Verdict value={claim.verdict} /></header>
        <div className="case-finding"><h4>Что установила редакция</h4><p>{claim.explanation || 'Проверка ещё не завершена.'}</p>{claim.limitations && <p><strong>Ограничения:</strong> {claim.limitations}</p>}{claim.next_step && <p><strong>Следующий шаг:</strong> {claim.next_step}</p>}</div>
        {sources.length > 0 && <section className="case-versions"><h4>Кто и что сообщает</h4><div className="case-source-versions">{sources.map((source, sourceIndex) => <div key={`${source.source_name}-${sourceIndex}`} className={`case-source-version stream-${source.stream}`}><SourceLabel source={source} />{(source.text || source.statement) && <p>{source.text || source.statement}</p>}{source.chain_id && <span className="small muted">Цепочка происхождения: {source.chain_id}</span>}</div>)}</div></section>}
        <section className="case-evidence-list"><h4>На чём основан вывод</h4>{evidence.length ? evidence.map((entry, evidenceIndex) => <EvidenceView key={entry.id || evidenceIndex} evidence={entry} relation={entry.relation} explanation={entry.explanation} />) : <p className="muted">Материалов для определённого вывода в этой версии не указано.</p>}</section>
      </section>;
    })}{!claims.length && <EmptyState compact title="Утверждения ещё не подготовлены">Редактор сформулирует их и укажет основания.</EmptyState>}</div>
    {value.timeline?.length > 0 && <section className="case-timeline"><SectionTitle title="Как распространялись сообщения">Первая найденная публикация не обязательно является первоисточником.</SectionTitle><ol>{value.timeline.map((entry, index) => <li key={entry.id || index}><SourceLabel source={entry} />{entry.summary && <p>{entry.summary}</p>}{entry.relation_type && <Badge>{REPORTING_ROLES[entry.relation_type] || entry.relation_type}</Badge>}</li>)}</ol></section>}
  </article>;
}
