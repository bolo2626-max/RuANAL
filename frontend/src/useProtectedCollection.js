import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError, isDiscarded } from './api.js';

const versionOf = (entry) => entry?.revision ?? entry?.version ?? entry?.working_version;

/** A bounded list and one leased document. Successful session checks cannot
 * extend content lifetimes. All pending work is discarded on unmount or denial. */
export default function useProtectedCollection({ api, config, listPath, detailPath, resourceKey, onAccessProblem, initialId, onNavigate, allowBlocked = false }) {
  const [entries, setEntries] = useState([]);
  const [document, setDocument] = useState(null);
  const [selectedId, setSelectedId] = useState(initialId || null);
  const [listLoading, setListLoading] = useState(true);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [checkedAt, setCheckedAt] = useState(null);
  const alive = useRef(true);
  const blocked = useRef(false);
  const listEpoch = useRef(0);
  const documentEpoch = useRef(0);
  const controllers = useRef({ list: null, document: null });
  const timers = useRef({ listRenew: null, listExpiry: null, renew: null, expiry: null });
  const listInFlight = useRef(false);
  const identity = useRef(null);
  const selection = useRef(null);
  const latestList = useRef(null);
  const order = useRef(0);
  const mutation = useRef(null);
  const renewDocument = useRef(null);

  const stop = useCallback((keys) => { for (const key of keys) { window.clearTimeout(timers.current[key]); timers.current[key] = null; } }, []);
  const fail = useCallback((problem) => {
    if (!alive.current || blocked.current) return;
    blocked.current = true;
    listEpoch.current += 1;
    documentEpoch.current += 1;
    identity.current = null;
    selection.current = null;
    mutation.current = null;
    renewDocument.current = null;
    controllers.current.list?.abort();
    controllers.current.document?.abort();
    stop(['listRenew', 'listExpiry', 'renew', 'expiry']);
    setEntries([]); setDocument(null); setLoading(false); setListLoading(false);
    onAccessProblem(problem);
  }, [onAccessProblem, stop]);

  const refresh = useCallback(async (showLoading = false) => {
    if (listInFlight.current || blocked.current) return;
    listInFlight.current = true;
    stop(['listRenew']);
    const epoch = ++listEpoch.current;
    const controller = new AbortController();
    controllers.current.list = controller;
    const started = performance.now();
    if (showLoading) setListLoading(true);
    try {
      const result = await api(listPath, { signal: controller.signal });
      if (!alive.current || epoch !== listEpoch.current || controller.signal.aborted) return;
      const remaining = config.lease_seconds * 1000 - (performance.now() - started);
      if (remaining <= 0) throw new ApiError('Срок просмотра списка истёк.', 0);
      const next = Array.isArray(result?.items) ? result.items : [];
      const byId = new Map(next.map((entry) => [entry.id, entry]));
      if (selection.current && !byId.has(selection.current.id)) throw new ApiError('Материал больше не доступен.', 403);
      if (identity.current) {
        const fresh = byId.get(identity.current.id);
        if (!fresh) throw new ApiError('Материал больше не доступен.', 403);
        if (identity.current.hasCaseDependency && String(fresh.current_case_revision) !== String(identity.current.caseRevision)) throw new ApiError('Обновлено основание материала.', 409);
        if (!allowBlocked && (fresh.basis_status === 'access_blocked' || fresh.available === false)) throw new ApiError('Основание материала больше не доступно.', 403);
        if (Number(versionOf(fresh)) > Number(identity.current.version) && !(mutation.current?.id === identity.current.id && mutation.current.changesRevision)) throw new ApiError('Версия материала изменилась.', 409);
      }
      // The command can already have committed its next revision while its
      // response is in transit. Defer that revision observation, never a denial,
      // until settlement; the previous absolute list/document deadlines remain.
      if (mutation.current) return;
      latestList.current = { byId, observedAt: ++order.current };
      stop(['listRenew', 'listExpiry']);
      timers.current.listExpiry = window.setTimeout(() => fail(new ApiError('Срок просмотра списка истёк.', 0)), remaining);
      timers.current.listRenew = window.setTimeout(() => refresh(), Math.max(0, Math.min(config.renew_seconds * 1000, remaining - config.check_timeout_seconds * 1000 - 100)));
      setEntries((previous) => {
        const retained = previous.filter((entry) => byId.has(entry.id)).map((entry) => Number(versionOf(entry)) > Number(versionOf(byId.get(entry.id))) ? entry : byId.get(entry.id));
        const ids = new Set(retained.map((entry) => entry.id));
        return [...retained, ...next.filter((entry) => !ids.has(entry.id))];
      });
    } catch (problem) {
      if (alive.current && epoch === listEpoch.current && !isDiscarded(problem)) fail(problem);
    } finally {
      if (epoch === listEpoch.current) listInFlight.current = false;
      if (alive.current && epoch === listEpoch.current) setListLoading(false);
    }
  }, [allowBlocked, api, config, fail, listPath, stop]);

  const open = useCallback(async (id) => {
    controllers.current.document?.abort();
    stop(['renew', 'expiry']);
    identity.current = null;
    renewDocument.current = null;
    const epoch = ++documentEpoch.current;
    const controller = new AbortController();
    controllers.current.document = controller;
    const requestOrder = ++order.current;
    selection.current = id ? { id, requestOrder } : null;
    setSelectedId(id); setDocument(null); setError(null); setCheckedAt(null); setLoading(Boolean(id));
    onNavigate?.(id);
    if (!id) return;
    const current = () => alive.current && !blocked.current && epoch === documentEpoch.current && !controller.signal.aborted;
    const path = `${detailPath}/${encodeURIComponent(id)}`;
    let renewalBusy = false;
    let renewalAgain = false;
    async function renew(expectedVersion, caseRevision) {
      if (!current()) return;
      if (renewalBusy) { renewalAgain = true; return; }
      renewalBusy = true;
      const began = performance.now();
      try {
        const result = await api(`${path}/lease`, { method: 'POST', body: { revision: expectedVersion, ...(caseRevision != null ? { case_revision: caseRevision } : {}) }, signal: controller.signal });
        if (current()) { adopt(result?.lease, expectedVersion, caseRevision, began); if (!mutation.current) renewalAgain = false; }
      } catch (problem) {
        if (current() && !isDiscarded(problem) && !(problem.status === 409 && mutation.current?.id === id && mutation.current.changesRevision)) fail(problem);
      } finally {
        renewalBusy = false;
        if (renewalAgain && current() && !mutation.current) { renewalAgain = false; renew(expectedVersion, caseRevision); }
      }
    }
    function adopt(lease, expectedVersion, caseRevision, started) {
      if (!lease || String(lease.revision) !== String(expectedVersion)) throw new ApiError('Версия материала изменилась.', 409);
      if (caseRevision != null && String(lease.case_revision) !== String(caseRevision)) throw new ApiError('Обновлено основание материала.', 409);
      const seconds = Number(lease.expires_in);
      if (!Number.isFinite(seconds) || seconds <= 0) throw new ApiError('Срок просмотра не подтверждён.', 0);
      const dated = (Date.parse(lease.expires_at) - Date.parse(lease.server_time)) / 1000;
      const remaining = Math.min(config.lease_seconds, seconds, Number.isFinite(dated) ? dated : seconds) * 1000 - (performance.now() - started);
      if (remaining <= 0) throw new ApiError('Срок просмотра материала истёк.', 0);
      if (mutation.current?.id === id) return;
      stop(['renew', 'expiry']);
      setCheckedAt(lease.server_time);
      timers.current.expiry = window.setTimeout(() => { if (current()) fail(new ApiError('Срок просмотра материала истёк.', 0)); }, remaining);
      const renewal = Number(lease.renew_after);
      renewDocument.current = () => renew(expectedVersion, caseRevision);
      timers.current.renew = window.setTimeout(() => renew(expectedVersion, caseRevision), Math.max(0, Math.min(Number.isFinite(renewal) && renewal > 0 ? renewal * 1000 : config.renew_seconds * 1000, remaining - config.check_timeout_seconds * 1000 - 100)));
    }
    const started = performance.now();
    try {
      const result = await api(path, { signal: controller.signal });
      if (!current()) return;
      const next = result?.[resourceKey];
      if (!next || next.id !== id) throw new ApiError('Сервер не подтвердил разрешённый материал.', 403);
      const snapshot = latestList.current;
      const listed = snapshot?.byId.get(id);
      if (snapshot && snapshot.observedAt > requestOrder && !listed) throw new ApiError('Материал больше не доступен.', 403);
      if (listed && Number(versionOf(listed)) > Number(versionOf(next))) throw new ApiError('Версия материала изменилась.', 409);
      if (listed?.current_case_revision != null && Number(listed.current_case_revision) > Number(next.current_case_revision)) throw new ApiError('Обновлено основание материала.', 409);
      if (snapshot?.observedAt > requestOrder && listed && Object.hasOwn(next, 'current_case_revision') && String(listed.current_case_revision) !== String(next.current_case_revision)) throw new ApiError('Обновлено основание материала.', 409);
      if (!allowBlocked && (next.basis_status === 'access_blocked' || next.available === false)) throw new ApiError('Основание материала больше не доступно.', 403);
      adopt(result.lease, versionOf(next), result.lease?.case_revision ?? next.current_case_revision, started);
      identity.current = { id, version: versionOf(next), caseRevision: next.current_case_revision, hasCaseDependency: Object.hasOwn(next, 'current_case_revision') };
      setDocument(next);
      setEntries((previous) => previous.map((entry) => entry.id === id && Number(versionOf(entry)) < Number(versionOf(next)) ? { ...entry, revision: versionOf(next), version: versionOf(next), title: next.title, summary: next.summary } : entry));
    } catch (problem) {
      if (!current() || isDiscarded(problem)) return;
      stop(['renew', 'expiry']); setDocument(null);
      if (problem.status === 404) setError(problem); else fail(problem);
    } finally { if (current()) setLoading(false); }
  }, [allowBlocked, api, config, detailPath, fail, onNavigate, resourceKey, stop]);

  const beginMutation = useCallback((changesRevision = true) => {
    if (!identity.current || blocked.current) return;
    mutation.current = { id: identity.current.id, changesRevision };
    stop(['renew', 'listRenew']); // Expiry callbacks and their epochs remain intact.
  }, [stop]);

  const finishMutation = useCallback(() => {
    mutation.current = null;
    if (!alive.current || blocked.current) return;
    renewDocument.current?.();
    refresh();
  }, [refresh]);

  const afterMutation = useCallback(async (id) => {
    // An in-flight pre-command list cannot withdraw a document just created by
    // that command or supersede its returned version. Obtain a fresh list.
    listEpoch.current += 1;
    controllers.current.list?.abort();
    listInFlight.current = false;
    mutation.current = null;
    stop(['listRenew']);
    await open(id);
    if (alive.current && !blocked.current) await refresh();
  }, [open, refresh, stop]);

  useEffect(() => {
    alive.current = true;
    refresh(true);
    if (initialId) open(initialId);
    return () => {
      alive.current = false; listEpoch.current += 1; documentEpoch.current += 1;
      mutation.current = null; renewDocument.current = null;
      controllers.current.list?.abort(); controllers.current.document?.abort();
      stop(['listRenew', 'listExpiry', 'renew', 'expiry']);
    };
  }, []); // This protected subtree remounts on every access gate or section change.

  return { entries, document, selectedId, listLoading, loading, error, checkedAt, refresh, open, fail, beginMutation, finishMutation, afterMutation };
}
