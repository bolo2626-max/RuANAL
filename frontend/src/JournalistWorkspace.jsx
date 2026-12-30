import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ApiError, isDiscarded } from './api.js';
import { Badge, Button, ComparisonCard, EmptyState, ErrorNotice, formatDate, Icon, LoadingState, locationLabel } from './ui.jsx';

export default function JournalistWorkspace({ api, config, initialId, onNavigate, onAccessProblem }) {
  const [cards, setCards] = useState([]);
  const [listLoading, setListLoading] = useState(true);
  const [selectedId, setSelectedId] = useState(initialId || null);
  const [card, setCard] = useState(null);
  const [cardLoading, setCardLoading] = useState(false);
  const [cardError, setCardError] = useState(null);
  const [search, setSearch] = useState('');
  const [checkedAt, setCheckedAt] = useState(null);
  const alive = useRef(true);
  const listGeneration = useRef(0);
  const viewGeneration = useRef(0);
  const viewController = useRef(null);
  const leaseTimers = useRef({ renewal: null, expiry: null });
  const listTimers = useRef({ renewal: null, expiry: null });
  const listController = useRef(null);
  const listInFlight = useRef(false);
  const accessBlocked = useRef(false);
  const activeCardIdentity = useRef(null);
  const selectedRequest = useRef(null);
  const latestListSnapshot = useRef(null);
  const observationOrder = useRef(0);
  const cardRegion = useRef(null);

  const stopLease = useCallback(() => {
    window.clearTimeout(leaseTimers.current.renewal);
    window.clearTimeout(leaseTimers.current.expiry);
    leaseTimers.current = { renewal: null, expiry: null };
  }, []);

  const stopListTimers = useCallback(() => {
    window.clearTimeout(listTimers.current.renewal);
    window.clearTimeout(listTimers.current.expiry);
    listTimers.current = { renewal: null, expiry: null };
  }, []);

  const failAccess = useCallback((error) => {
    if (!alive.current || accessBlocked.current) return;
    accessBlocked.current = true;
    activeCardIdentity.current = null;
    selectedRequest.current = null;
    viewGeneration.current += 1;
    listGeneration.current += 1;
    viewController.current?.abort();
    listController.current?.abort();
    stopLease();
    stopListTimers();
    setCard(null);
    setCards([]);
    setCardLoading(false);
    setListLoading(false);
    onAccessProblem(error);
  }, [onAccessProblem, stopLease, stopListTimers]);

  const loadList = useCallback(async (showLoading = false) => {
    // Never overlap refreshes: an older request must not suppress a newer denial.
    if (listInFlight.current || accessBlocked.current) return;
    listInFlight.current = true;
    window.clearTimeout(listTimers.current.renewal);
    const controller = new AbortController();
    listController.current = controller;
    const epoch = ++listGeneration.current;
    const started = performance.now();
    if (showLoading) setListLoading(true);
    try {
      const data = await api('/api/journalist/cards', { signal: controller.signal });
      if (!alive.current || epoch !== listGeneration.current) return;
      const remaining = config.lease_seconds * 1000 - (performance.now() - started);
      if (remaining <= 0) { failAccess(new ApiError('Час перегляду списку минув.', 0)); return; }
      const next = Array.isArray(data?.items) ? data.items : [];
      const byId = new Map(next.map((entry) => [entry.id, entry]));
      latestListSnapshot.current = { byId, observedAt: ++observationOrder.current };
      // The selected identity survives while its GET is pending. A fresh denial
      // invalidates that request even if the transport ignores cancellation.
      if (selectedRequest.current && !byId.has(selectedRequest.current.id)) {
        failAccess(new ApiError('Картка більше недоступна в поточному списку.', 403));
        return;
      }
      const current = activeCardIdentity.current;
      if (current) {
        const fresh = byId.get(current.id);
        if (!fresh) { failAccess(new ApiError('Картка більше недоступна в поточному списку.', 403)); return; }
        if (Number(fresh.revision) > Number(current.revision)) { failAccess(new ApiError('Опубліковано нову версію картки.', 409)); return; }
      }
      stopListTimers();
      // Only a successful list response can extend this list's lifetime.
      listTimers.current.expiry = window.setTimeout(() => failAccess(new ApiError('Час підтвердженого перегляду списку минув.', 0)), remaining);
      listTimers.current.renewal = window.setTimeout(() => loadList(), Math.max(0, Math.min(config.renew_seconds * 1000, remaining - config.check_timeout_seconds * 1000 - 100)));
      setCards((current) => {
        // Refresh permitted entries without moving existing targets under the pointer.
        const preserved = current.filter((entry) => byId.has(entry.id)).map((entry) => Number(entry.revision) > Number(byId.get(entry.id).revision) ? entry : byId.get(entry.id));
        const previousIds = new Set(preserved.map((entry) => entry.id));
        return [...preserved, ...next.filter((entry) => !previousIds.has(entry.id))];
      });
    } catch (error) {
      if (alive.current && epoch === listGeneration.current && !isDiscarded(error)) failAccess(error);
    } finally {
      listInFlight.current = false;
      if (alive.current && epoch === listGeneration.current) setListLoading(false);
    }
  }, [api, config, failAccess, stopListTimers]);

  const openCard = useCallback(async (id, moveFocus = false) => {
    viewController.current?.abort();
    stopLease();
    activeCardIdentity.current = null;
    const controller = new AbortController();
    viewController.current = controller;
    const epoch = ++viewGeneration.current;
    const requestOrder = ++observationOrder.current;
    selectedRequest.current = id ? { id, requestOrder } : null;
    setSelectedId(id);
    setCard(null);
    setCheckedAt(null);
    setCardError(null);
    setCardLoading(Boolean(id));
    onNavigate(id);
    if (!id) return;

    const isCurrent = () => alive.current && epoch === viewGeneration.current && !controller.signal.aborted;
    function adoptLease(lease, expectedCard, requestStarted) {
      if (!isCurrent()) return;
      if (!lease || String(lease.revision) !== String(expectedCard.revision)) throw new ApiError('Опубліковано нову версію картки.', 409);
      const serverDuration = Number(lease.expires_in);
      if (!Number.isFinite(serverDuration) || serverDuration <= 0) throw new ApiError('Сервер не підтвердив час перегляду.', 0);
      const datedDuration = (Date.parse(lease.expires_at) - Date.parse(lease.server_time)) / 1000;
      const duration = Math.min(serverDuration, config.lease_seconds, Number.isFinite(datedDuration) ? datedDuration : serverDuration);
      // Subtract the complete request duration; client wall-clock offsets cannot extend access.
      const remaining = duration * 1000 - (performance.now() - requestStarted);
      if (remaining <= 0) throw new ApiError('Час підтвердженого перегляду минув.', 0);
      stopLease();
      setCheckedAt(lease.server_time);
      leaseTimers.current.expiry = window.setTimeout(() => {
        if (isCurrent()) failAccess(new ApiError('Час підтвердженого перегляду минув.', 0));
      }, remaining);
      const suppliedRenewal = Number(lease.renew_after);
      const renewIn = Math.max(0, Math.min(Number.isFinite(suppliedRenewal) && suppliedRenewal > 0 ? suppliedRenewal * 1000 : config.renew_seconds * 1000, remaining - config.check_timeout_seconds * 1000 - 100));
      leaseTimers.current.renewal = window.setTimeout(async () => {
        const renewalStarted = performance.now();
        try {
          const response = await api(`/api/journalist/cards/${encodeURIComponent(id)}/lease`, { method: 'POST', body: { revision: expectedCard.revision }, signal: controller.signal });
          if (isCurrent()) adoptLease(response?.lease, expectedCard, renewalStarted);
        } catch (error) {
          if (!isCurrent() || isDiscarded(error)) return;
          failAccess(error);
        }
      }, renewIn);
    }

    const started = performance.now();
    try {
      const result = await api(`/api/journalist/cards/${encodeURIComponent(id)}`, { signal: controller.signal });
      if (!isCurrent()) return;
      if (!result?.card || result.card.id !== id || result.card.delivery_class !== 'PERSONAL_SUMMARY') throw new ApiError('Сервер не підтвердив доступ до картки.', 403);
      const snapshot = latestListSnapshot.current;
      const listed = snapshot?.byId.get(id);
      if (snapshot && snapshot.observedAt > requestOrder && !listed) throw new ApiError('Картка більше недоступна в поточному списку.', 403);
      if (listed && Number(result.card.revision) < Number(listed.revision)) throw new ApiError('Опубліковано нову версію картки.', 409);
      adoptLease(result.lease, result.card, started);
      activeCardIdentity.current = { id: result.card.id, revision: result.card.revision };
      setCard(result.card);
      setCards((current) => current.map((entry) => entry.id === id && Number(entry.revision) < Number(result.card.revision)
        ? { ...entry, revision: result.card.revision, title: result.card.title, summary: result.card.summary, location: result.card.location, event_at: result.card.event_at }
        : entry));
      if (moveFocus) window.requestAnimationFrame(() => { cardRegion.current?.focus({ preventScroll: true }); if (window.innerWidth < 920) cardRegion.current?.scrollIntoView({ block: 'start', behavior: 'instant' }); });
    } catch (error) {
      if (!isCurrent() || isDiscarded(error)) return;
      stopLease();
      setCard(null);
      if (error.status === 404) setCardError(error);
      else failAccess(error);
    } finally { if (isCurrent()) setCardLoading(false); }
  }, [api, config, failAccess, onNavigate, stopLease]);

  useEffect(() => {
    alive.current = true;
    accessBlocked.current = false;
    loadList(true);
    if (initialId) openCard(initialId);
    return () => { alive.current = false; listGeneration.current += 1; viewGeneration.current += 1; activeCardIdentity.current = null; selectedRequest.current = null; latestListSnapshot.current = null; viewController.current?.abort(); listController.current?.abort(); stopLease(); stopListTimers(); };
  }, []); // This data tree is remounted after every session or visibility gate.

  const visibleCards = useMemo(() => cards.filter((entry) => `${entry.title} ${entry.summary || ''} ${locationLabel(entry.location)}`.toLocaleLowerCase('uk-UA').includes(search.trim().toLocaleLowerCase('uk-UA'))), [cards, search]);

  return <main className="workspace journalist-workspace" id="workspace-main">
    <section className="workspace-heading"><div><div className="eyebrow">Для журналістів</div><h1>Картки подій</h1><p>Хто повідомив, де дані збігаються та що ще перевірити.</p></div><div className="workspace-heading-actions"><Badge tone="success" icon="check">Лише погоджені версії</Badge><Button icon="refresh" onClick={() => loadList(true)} loading={listLoading}>Оновити список</Button></div></section>
    <div className="journalist-caption"><span><strong>{cards.length}</strong> {cards.length === 1 ? 'доступна картка' : cards.length > 1 && cards.length < 5 ? 'доступні картки' : 'доступних карток'}</span><span><Icon name="lock" size={15} />Оригінали текстів і медіа бачить лише редактор</span></div>
    <div className="workspace-grid"><aside className="event-sidebar" aria-label="Погоджені картки"><div className="sidebar-heading"><h2>Події</h2><span>{cards.length}</span></div><label className="search-field"><Icon name="search" size={18} /><input type="search" aria-label="Пошук погоджених карток" placeholder="Назва, місце чи деталь" value={search} onChange={(change) => setSearch(change.target.value)} autoComplete="off" /></label>{listLoading && cards.length === 0 && <LoadingState label="Завантажуємо картки…" />}<div className="event-list">{visibleCards.map((entry) => <button type="button" className={`event-list-item ${entry.id === selectedId ? 'selected' : ''}`} key={entry.id} onClick={() => openCard(entry.id, true)} aria-current={entry.id === selectedId ? 'true' : undefined}><div className="event-list-topline"><span>{formatDate(entry.event_at, { dateOnly: true })}</span><span className="event-index">v{entry.revision}</span></div><h3>{entry.title}</h3><p>{locationLabel(entry.location)}</p>{entry.summary && <p className="list-summary">{entry.summary}</p>}<Badge tone="success">Погоджено редактором</Badge><span className="event-list-arrow"><Icon name="arrow" size={17} /></span></button>)}</div>{!listLoading && visibleCards.length === 0 && <p className="sidebar-empty">{search ? 'Погоджених карток за цим запитом немає.' : 'Редакція ще не опублікувала доступних вам карток.'}</p>}<p className="sidebar-note"><Icon name="info" size={17} />Збіг повідомлень і перевіреність факту вказані окремо для кожного пункту.</p></aside>
    <section className="review-content journalist-content" ref={cardRegion} tabIndex="-1" aria-label="Вибрана картка">{selectedId && <Button icon="back" className="mobile-list-return" onClick={() => document.querySelector(".event-sidebar")?.scrollIntoView({ block: "start", behavior: "instant" })}>До списку подій</Button>}<ErrorNotice error={cardError} />{cardLoading ? <LoadingState label="Перевіряємо доступ і завантажуємо картку…" /> : card ? <><div className="connection-strip"><span className="health-dot live" /><span>Доступ підтверджено</span><time dateTime={checkedAt || undefined}>{formatDate(checkedAt)}</time></div><ComparisonCard card={card} /></> : <EmptyState title={cards.length ? 'Виберіть картку події' : 'Погоджених карток ще немає'}>{cards.length ? 'Обидві версії будуть разом у кожному пункті: з джерелами, часом і оцінкою редакції.' : 'Картка з’явиться після погодження й публікації. Її відсутність не означає відсутності події.'}</EmptyState>}</section>
    </div>
  </main>;
}
