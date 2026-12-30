import React from 'react';

export const RELATIONS = {
  unreviewed: 'Требует решения',
  agrees: 'Сообщения сходятся',
  contradicts: 'Есть противоречие',
  updates: 'Позднее уточнение',
  complements: 'Сведения дополняют друг друга',
  not_comparable: 'Нельзя сопоставить',
  missing: 'Недостаточно сведений в одном потоке',
};
export const VERIFICATIONS = {
  unverified: 'Не проверено редакцией',
  verified: 'Проверено редакцией',
  refuted: 'Опровергнуто редакцией',
  insufficient: 'Данных для проверки недостаточно',
};
export const DELIVERY_CLASSES = {
  PERSONAL_SUMMARY: 'Сводка для личных устройств',
  MANAGED_REMOTE: 'Только управляемый удалённый просмотр',
  EDITOR_ONLY: 'Только редакторский контур',
};
export const CANDIDATE_STATES = {
  proposed: 'Предложенная связь',
  pending: 'Предложенная связь',
  confirmed: 'Связь подтверждена',
  rejected: 'Другое событие',
  uncertain: 'Связь не установлена',
};

export function Icon({ name = 'document', size = 20, className = '' }) {
  const paths = {
    arrow: <><path d="M5 12h14M13 6l6 6-6 6" /></>,
    back: <><path d="M19 12H5M11 18l-6-6 6-6" /></>,
    check: <path d="m5 12 4 4L19 6" />,
    close: <path d="m6 6 12 12M6 18 18 6" />,
    search: <><circle cx="10.5" cy="10.5" r="6.5" /><path d="m16 16 4 4" /></>,
    refresh: <><path d="M20 7v5h-5M4 17v-5h5" /><path d="M6.1 6a8 8 0 0 1 13.7 5M4.2 13A8 8 0 0 0 18 18" /></>,
    lock: <><rect x="5" y="10" width="14" height="11" rx="2" /><path d="M8 10V7a4 4 0 0 1 8 0v3M12 14v3" /></>,
    source: <><path d="M10 13a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-2 2M14 11a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l2-2" /></>,
    document: <><path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9zM14 3v6h6M8 13h8M8 17h5" /></>,
    compare: <><path d="M4 6h6M4 10h6M4 14h6M14 6h6M14 10h6M14 14h6M12 3v18" /><path d="M4 18h3M17 18h3" /></>,
    clock: <><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /></>,
    location: <><path d="M19 10c0 5-7 11-7 11S5 15 5 10a7 7 0 1 1 14 0Z" /><circle cx="12" cy="10" r="2" /></>,
    info: <><circle cx="12" cy="12" r="9" /><path d="M12 11v6M12 7h.01" /></>,
    warning: <><path d="m12 3 10 18H2L12 3Z" /><path d="M12 9v5M12 17h.01" /></>,
    eye: <><path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12Z" /><circle cx="12" cy="12" r="3" /></>,
    logout: <><path d="M10 4H4v16h6M10 12h11M17 8l4 4-4 4" /></>,
    upload: <><path d="M12 16V3M7 8l5-5 5 5M4 15v6h16v-6" /></>,
    layers: <><path d="m12 3 10 6-10 6L2 9l10-6ZM2 13l10 6 10-6M2 17l10 6 10-6" /></>,
    save: <><path d="M4 3h13l4 4v14H3V3h1ZM7 3v6h9V3M7 21v-8h10v8" /></>,
    offline: <><path d="m3 3 18 18M2 8a17 17 0 0 1 3-2M9 4.3A17 17 0 0 1 22 8M5 12a12 12 0 0 1 4-2M14 9.7a12 12 0 0 1 5 2.3M8 16a6 6 0 0 1 6-1.6M12 20h.01" /></>,
  };
  return <svg className={className} width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{paths[name] || paths.document}</svg>;
}

export function Brand({ compact = false }) {
  return <div className={`brand ${compact ? 'brand-compact' : ''}`}>
    <span className="brand-symbol" aria-hidden="true"><svg width="28" height="28" viewBox="0 0 28 28" fill="none"><path d="M4 5h8v18H4zM16 5h8v18h-8z" stroke="currentColor" strokeWidth="1.6" /><path d="M8 10h4M16 10h4M8 15h4M16 15h4M12 19h4" stroke="currentColor" strokeWidth="1.6" /></svg></span>
    <span className="brand-name">RuANAL<span className="brand-subtitle">редакционное сравнение</span></span>
  </div>;
}

export function Button({ children, icon, variant = 'secondary', className = '', loading = false, disabled, ...props }) {
  return <button type="button" className={`button button-${variant} ${className}`} disabled={disabled || loading} aria-busy={loading || undefined} {...props}>
    {loading ? <span className="spinner" aria-hidden="true" /> : icon && <Icon name={icon} size={17} />}{children}
  </button>;
}

export function Badge({ children, tone = 'neutral', icon }) {
  return <span className={`badge badge-${tone}`}>{icon && <Icon name={icon} size={13} />}{children}</span>;
}

export function SyntheticBadge() { return <Badge tone="synthetic" icon="layers">Синтетические данные</Badge>; }

export function Notice({ children, kind = 'info', onDismiss, className = '' }) {
  return <div className={`notice notice-${kind} ${className}`} role={kind === 'error' ? 'alert' : 'status'}>
    <Icon name={kind === 'error' || kind === 'warning' ? 'warning' : kind === 'success' ? 'check' : 'info'} size={19} />
    <div>{children}</div>
    {onDismiss && <button type="button" className="icon-button notice-dismiss" onClick={onDismiss} aria-label="Закрыть сообщение"><Icon name="close" size={17} /></button>}
  </div>;
}

export function ErrorNotice({ error, action }) {
  if (!error) return null;
  return <Notice kind="error"><span data-response-status={error.status || 0}>{error.message || String(error)}</span>{action}</Notice>;
}

export function EmptyState({ icon = 'compare', title, children, action, compact = false }) {
  return <div className={`empty-state ${compact ? 'empty-compact' : ''}`}>
    <span className="empty-icon"><Icon name={icon} size={29} /></span>
    <h2>{title}</h2><div className="empty-description">{children}</div>{action}
  </div>;
}

export function LoadingState({ label = 'Загружаем данные…' }) {
  return <div className="loading-state" role="status"><span className="spinner" /><span>{label}</span></div>;
}

export function formatDate(value, { dateOnly = false } = {}) {
  if (!value) return 'Время не установлено';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return new Intl.DateTimeFormat('ru-RU', dateOnly
    ? { day: 'numeric', month: 'long', year: 'numeric' }
    : { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', timeZoneName: 'short' }).format(date);
}

export function locationLabel(value) {
  if (!value) return 'Место не установлено';
  if (typeof value === 'string') return value;
  return value.name || value.label || value.city || 'Место не установлено';
}

export function PublicationBadge({ event }) {
  const state = event.publication_status;
  if (state === 'published') return <Badge tone="success">Опубликована · v{event.published_version}</Badge>;
  if (state === 'revoked' || state === 'withdrawn') return <Badge tone="warning">Отозвана</Badge>;
  if (event.approved_version) return <Badge tone="success">Утверждена · v{event.approved_version}</Badge>;
  return <Badge>Черновик</Badge>;
}

export function SourceAttribution({ entry, chainLabels }) {
  const chainLabel = entry.chain_id && chainLabels?.get(entry.chain_id);
  return <div className="attribution">
    <strong>{entry.source_name || 'Источник не указан'}</strong>
    <time dateTime={entry.published_at || undefined}>{formatDate(entry.published_at)}</time>
    <span className="chain-label"><Icon name="source" size={13} />{chainLabel ? `Цепочка ${chainLabel}` : 'Происхождение не установлено'}</span>
  </div>;
}

export function SourceSide({ entries = [], stream, chainLabels }) {
  return <section className="comparison-side" aria-label={`${stream === 'ru' ? 'Российский' : 'Украинский'} поток`}>
    <h4 className="stream-label"><span className="stream-mark" aria-hidden="true">{stream === 'ru' ? 'Р' : 'У'}</span>{stream === 'ru' ? 'Российский поток' : 'Украинский поток'}</h4>
    {entries.length === 0
      ? <p className="missing-side">В отобранных сообщениях этого потока сведения не найдены.</p>
      : entries.map((entry, index) => <div className="side-entry" key={`${entry.claim_id || entry.chain_id || 'source'}-${index}`}>
        <p className="claim-text">{entry.text}</p><SourceAttribution entry={entry} chainLabels={chainLabels} />
      </div>)}
  </section>;
}

export function getChainLabels(items = []) {
  const labels = new Map();
  for (const item of items) for (const entry of [...(item.ru || []), ...(item.ua || [])]) {
    if (entry.chain_id && !labels.has(entry.chain_id)) labels.set(entry.chain_id, labels.size + 1);
  }
  return labels;
}

export function ComparisonCard({ card, preview = false }) {
  const items = card.items || [];
  const chainLabels = getChainLabels(items);
  return <article className="comparison-document" aria-label={preview ? 'Предпросмотр карточки' : 'Утверждённая карточка'}>
    <header className="document-header">
      <div className="document-kicker"><span className="eyebrow">Карточка события</span>{preview ? <Badge tone="warning">Предпросмотр черновика</Badge> : <Badge tone="success" icon="check">Утверждено редактором · v{card.revision}</Badge>}</div>
      <h2 className="document-title">{card.title}</h2>
      <div className="event-metadata"><span><Icon name="location" size={16} />{locationLabel(card.location)}</span><span><Icon name="clock" size={16} />Время события: {formatDate(card.event_at)}</span></div>
      {card.synthetic && <div className="synthetic-inline"><SyntheticBadge /><span>Учебный пример. Сведения не описывают реальные события.</span></div>}
      <p className="document-summary">{card.summary || 'Редакционная сводка ещё не заполнена.'}</p>
      {!preview && <div className="approval-signature">
        <span><strong>Утвердил:</strong> {card.approved_by || 'редактор'} · {formatDate(card.approved_at)}</span>
        <span><strong>Опубликовано:</strong> {formatDate(card.published_at)}</span>
      </div>}
      <div className="interpretation-note"><Icon name="info" size={17} /><span>Редактор утвердил эту версию для работы. Проверенность каждой детали указана отдельно.</span></div>
    </header>
    {(Number.isFinite(card.publication_count) || Number.isFinite(card.chain_count)) && <dl className="provenance-summary">
      <div><dt>Публикаций в карточке</dt><dd>{card.publication_count ?? '—'}</dd></div>
      <div><dt>Цепочек происхождения</dt><dd>{card.chain_count ?? '—'}</dd></div>
      {card.unknown_chain_count > 0 && <div><dt>Деталей с неустановленным происхождением</dt><dd>{card.unknown_chain_count}</dd></div>}
      <p>Количество перепечаток не увеличивает число независимых подтверждений.</p>
    </dl>}
    <div className="comparison-section-title"><h3>Сравнение по деталям</h3><span>{items.length} {items.length === 1 ? 'пункт' : items.length > 1 && items.length < 5 ? 'пункта' : 'пунктов'}</span></div>
    <div className="comparison-items">
      {items.map((item, index) => <section key={item.id || index} className="comparison-item" aria-labelledby={`comparison-${item.id || index}`}>
        <header className="comparison-item-header"><span className="item-number">{String(index + 1).padStart(2, '0')}</span><h3 id={`comparison-${item.id || index}`}>{item.question}</h3><Badge tone={item.relation === 'contradicts' ? 'warning' : item.relation === 'updates' ? 'info' : 'neutral'}>{RELATIONS[item.relation] || 'Редакционная оценка не указана'}</Badge></header>
        <div className="comparison-pair"><SourceSide stream="ru" entries={item.ru} chainLabels={chainLabels} /><SourceSide stream="ua" entries={item.ua} chainLabels={chainLabels} /></div>
        <footer className="comparison-verdict">
          <span className={`verification-label verification-${item.verification}`}><Icon name={item.verification === 'verified' ? 'check' : item.verification === 'refuted' ? 'close' : 'info'} size={16} />{VERIFICATIONS[item.verification] || 'Статус проверки не указан'}</span>
          {item.evidence_note && <p><strong>Редакционное пояснение.</strong> {item.evidence_note}</p>}
        </footer>
      </section>)}
      {!items.length && <EmptyState compact title="Пункты сравнения ещё не подготовлены">Редактор добавит их после проверки связи сообщений.</EmptyState>}
    </div>
  </article>;
}
