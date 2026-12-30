import React, { useCallback, useEffect, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { ApiError, isDiscarded, requestJson, StaleResponseError } from './api.js';
import { Badge, Brand, Button, Icon, LoadingState, Notice, SyntheticBadge } from './ui.jsx';
import EditorWorkspace from './EditorWorkspace.jsx';
import JournalistWorkspace from './JournalistWorkspace.jsx';
import InvestigationWorkspace from './InvestigationWorkspace.jsx';

const DEFAULT_CONFIG = { demo_mode: false, casework_enabled: false, lease_seconds: 60, renew_seconds: 20, check_timeout_seconds: 5 };
const GATE_MESSAGES = {
  background: { title: 'Просмотр приостановлен', text: 'При возвращении проверим доступ заново и загрузим текущую версию.', button: 'Проверить доступ' },
  offline: { title: 'Нет соединения', text: 'Материалы скрыты. Для продолжения нужно подключение и повторная проверка доступа.', button: 'Повторить проверку', icon: 'offline' },
  expired: { title: 'Нужно проверить доступ', text: 'Время подтверждённого просмотра истекло. Материалы закрыты до проверки.', button: 'Проверить доступ' },
  network: { title: 'Доступ не подтверждён', text: 'Сервер не ответил вовремя. Материалы закрыты; попробуйте проверить доступ ещё раз.', button: 'Повторить проверку' },
  replaced: { title: 'Опубликована новая версия', text: 'Версия материала или его основания изменилась. Проверим доступ и откроем актуальное состояние.', button: 'Открыть актуальную версию', icon: 'refresh' },
  withdrawn: { title: 'Материал отозван', text: 'Редакция закрыла доступ к разбору или его основанию. Откройте список доступных материалов.', button: 'Вернуться к списку' },
  forbidden: { title: 'Материал больше недоступен', text: 'Для материала изменились условия доступа. Откройте список доступных материалов.', button: 'Вернуться к списку' },
  changed: { title: 'Сессия изменилась', text: 'Чтобы продолжить с текущими правами, нужно обновить рабочее пространство.', button: 'Проверить доступ' },
};

function normaliseConfig(value) {
  // A shorter server lifetime must never be extended by a client-side minimum.
  const number = (candidate, fallback, max) => Number.isFinite(Number(candidate)) && Number(candidate) > 0 ? Math.min(max, Number(candidate)) : fallback;
  return {
    demo_mode: value?.demo_mode === true,
    casework_enabled: value?.casework_enabled === true,
    lease_seconds: number(value?.lease_seconds, 60, 300),
    renew_seconds: number(value?.renew_seconds, 20, 60),
    check_timeout_seconds: number(value?.check_timeout_seconds, 5, 15),
  };
}

function validSession(data) {
  if (!data?.user?.username || !['editor', 'journalist'].includes(data.user.role) || !data.csrf_token) {
    throw new ApiError('Сервер не подтвердил права для редакционного пространства.', 403);
  }
  return data;
}

function Login({ demoMode, error, onLogin, logoutPending, logoutInFlight, onRetryLogout }) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  function submit(event) {
    event.preventDefault();
    const credentials = { username: username.trim(), password };
    setPassword('');
    onLogin(credentials);
  }
  return <main className="login-page">
    <section className="login-story">
      <Brand />
      <div className="login-story-body"><span className="eyebrow">Редакционное рабочее пространство</span><h1>От сообщения —<br /><em>к проверенному тексту.</em></h1><p>Начните разбор из публикации RU или UA. Проверьте конкретные утверждения и их основания, затем подготовьте журналистский материал.</p></div>
      <ol className="login-steps"><li><span>01</span><div><strong>Найти эпизод</strong><p>Связать материалы из обоих потоков</p></div></li><li><span>02</span><div><strong>Проверить утверждения</strong><p>Указать доказательства и ограничения</p></div></li><li><span>03</span><div><strong>Подготовить материал</strong><p>Написать и проверить журналистский текст</p></div></li></ol>
      <div className="login-story-footer"><Icon name="lock" size={16} /><span>Исходные материалы остаются в редакторском контуре.</span></div>
    </section>
    <section className="login-form-area">
      <div className="login-card">
        <Badge icon="lock">Закрытый доступ</Badge>
        <h2>Вход в RuANAL</h2><p className="login-lead">Используйте вашу редакционную учётную запись.</p>
        {error && <Notice kind="error">{error.message || error}{logoutPending && <Button onClick={onRetryLogout} className="notice-action">Повторить выход</Button>}</Notice>}
        {logoutInFlight && <Notice>Завершаем сессию на сервере. Новый вход станет доступен после ответа.</Notice>}
        <form onSubmit={submit} className="login-form">
          <label className="field-label" htmlFor="username">Имя пользователя<input id="username" name="username" autoComplete="username" autoCapitalize="none" spellCheck="false" value={username} onChange={(event) => setUsername(event.target.value)} disabled={logoutInFlight} required placeholder="Ваша учётная запись" /></label>
          <label className="field-label" htmlFor="password">Пароль<input id="password" name="password" type="password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} disabled={logoutInFlight} required placeholder="Введите пароль" /></label>
          <Button type="submit" variant="primary" icon="arrow" className="login-submit" disabled={logoutInFlight}>Войти</Button>
        </form>
        {demoMode && <div className="demo-login"><SyntheticBadge /><h3>Посмотреть учебный разбор</h3><p>Демонстрационные учётные записи доступны только в этом явно включённом режиме.</p><div className="demo-login-buttons"><Button disabled={logoutInFlight} onClick={() => onLogin({ username: 'editor', password: 'editor-demo' })}>Войти редактором</Button><Button disabled={logoutInFlight} onClick={() => onLogin({ username: 'journalist', password: 'journalist-demo' })}>Войти журналистом</Button></div><details><summary>Данные для ручного входа</summary><p><strong>Редактор:</strong> editor / editor-demo<br /><strong>Журналист:</strong> journalist / journalist-demo</p></details></div>}
        <p className="login-footer"><Icon name="info" size={16} />При уходе со страницы или потере сети просмотр закрывается до повторной проверки.</p>
      </div>
    </section>
  </main>;
}

function Gate({ phase, reason, onResume }) {
  const message = GATE_MESSAGES[reason] || GATE_MESSAGES.background;
  return <div className="gate-page"><header><Brand /></header><main className="gate-card">
    {phase === 'checking' ? <><span className="gate-symbol"><Icon name="lock" size={30} /></span><h1>Проверяем доступ</h1><p>Откроем рабочее пространство после ответа сервера.</p><LoadingState label="Проверка сессии…" /></>
      : <><span className="gate-symbol"><Icon name={message.icon || 'lock'} size={30} /></span><h1>{message.title}</h1><p>{message.text}</p><Button variant="primary" onClick={onResume} icon="refresh">{message.button}</Button></>}
    <small>Исходные материалы и сводки не сохраняются приложением для офлайн-просмотра.</small>
  </main></div>;
}

export default function App() {
  const [config, setConfig] = useState(DEFAULT_CONFIG);
  const [access, setAccess] = useState({ phase: 'checking', session: null, reason: null, error: null });
  const [logoutPending, setLogoutPending] = useState(false);
  const [logoutInFlight, setLogoutInFlight] = useState(false);
  const [legacy, setLegacy] = useState(false);
  const [workspaceDirty, setWorkspaceDirty] = useState(false);
  const configRef = useRef(DEFAULT_CONFIG);
  const configLoaded = useRef(false);
  const logoutInFlightRef = useRef(false);
  const sessionRef = useRef(null);
  const phaseRef = useRef('checking');
  const generation = useRef(0);
  const activeRequests = useRef(new Set());
  const autoResume = useRef(false);
  const manuallyLoggedOut = useRef(false);
  const pendingLogoutToken = useRef(null);
  const resumeTarget = useRef(null);
  const previousIdentity = useRef(null);

  const invalidate = useCallback(() => {
    generation.current += 1;
    for (const controller of activeRequests.current) controller.abort();
    activeRequests.current.clear();
    return generation.current;
  }, []);

  const setPhase = useCallback((next) => {
    phaseRef.current = next.phase;
    setAccess(next);
  }, []);

  const suspend = useCallback((reason = 'network', synchronous = true) => {
    // Hide before the React commit, then unmount the entire private data tree.
    document.documentElement.dataset.privacyLocked = 'true';
    invalidate();
    sessionRef.current = null;
    if (reason === 'withdrawn' || reason === 'forbidden' || reason === 'changed') resumeTarget.current = null;
    autoResume.current = reason === 'background' || reason === 'offline';
    const next = reason === 'unauthorized'
      ? { phase: 'login', session: null, reason: null, error: new ApiError('Сессия завершилась. Войдите снова.', 401) }
      : { phase: 'locked', session: null, reason, error: null };
    if (synchronous) flushSync(() => setPhase(next));
    else setPhase(next);
  }, [invalidate, setPhase]);

  const acceptSession = useCallback((data, epoch) => {
    if (generation.current !== epoch || document.visibilityState === 'hidden' || !navigator.onLine) throw new StaleResponseError();
    const session = validSession(data);
    const identity = `${session.user.role}:${session.user.username}`;
    if (previousIdentity.current && previousIdentity.current !== identity) resumeTarget.current = null;
    previousIdentity.current = identity;
    sessionRef.current = session;
    manuallyLoggedOut.current = false;
    autoResume.current = false;
    document.documentElement.dataset.privacyLocked = 'false';
    setPhase({ phase: 'ready', session, reason: null, error: null });
  }, [setPhase]);

  const restore = useCallback(async () => {
    if (logoutInFlightRef.current) return;
    if (!navigator.onLine) { suspend('offline', false); return; }
    if (document.visibilityState === 'hidden') { suspend('background', false); return; }
    document.documentElement.dataset.privacyLocked = 'true';
    const epoch = invalidate();
    sessionRef.current = null;
    autoResume.current = false;
    setPhase({ phase: 'checking', session: null, error: null, reason: null });
    const controller = new AbortController();
    activeRequests.current.add(controller);
    try {
      // The private tree only mounts after the actual access timings are known.
      if (!configLoaded.current) {
        const parameters = await requestJson('/api/config', { signal: controller.signal });
        if (generation.current !== epoch) throw new StaleResponseError();
        const nextConfig = normaliseConfig(parameters);
        configRef.current = nextConfig;
        configLoaded.current = true;
        setConfig(nextConfig);
      }
      const data = await requestJson('/api/session', { signal: controller.signal, timeoutMs: configRef.current.check_timeout_seconds * 1000 });
      acceptSession(data, epoch);
    } catch (error) {
      if (epoch !== generation.current || isDiscarded(error)) return;
      if (error.status === 401) setPhase({ phase: 'login', session: null, reason: null, error: null });
      else if (error.status === 403) setPhase({ phase: 'login', session: null, reason: null, error });
      else setPhase({ phase: 'locked', session: null, reason: navigator.onLine ? 'network' : 'offline', error });
    } finally { activeRequests.current.delete(controller); }
  }, [acceptSession, invalidate, setPhase, suspend]);

  const login = useCallback(async (credentials) => {
    if (logoutInFlightRef.current) return;
    if (!navigator.onLine) { suspend('offline'); return; }
    const epoch = invalidate();
    manuallyLoggedOut.current = false;
    pendingLogoutToken.current = null;
    setLogoutPending(false);
    resumeTarget.current = null;
    setPhase({ phase: 'checking', session: null, reason: null, error: null });
    const controller = new AbortController();
    activeRequests.current.add(controller);
    try {
      const data = await requestJson('/api/login', { method: 'POST', body: credentials, signal: controller.signal, timeoutMs: configRef.current.check_timeout_seconds * 1000 });
      acceptSession(data, epoch);
    } catch (error) {
      if (generation.current !== epoch || isDiscarded(error)) return;
      setPhase({ phase: 'login', session: null, reason: null, error });
    } finally { activeRequests.current.delete(controller); }
  }, [acceptSession, invalidate, setPhase, suspend]);

  const logout = useCallback(async () => {
    if (logoutInFlightRef.current) return;
    const token = sessionRef.current?.csrf_token || pendingLogoutToken.current;
    pendingLogoutToken.current = token;
    manuallyLoggedOut.current = true;
    autoResume.current = false;
    resumeTarget.current = null;
    document.documentElement.dataset.privacyLocked = 'true';
    const epoch = invalidate();
    sessionRef.current = null;
    logoutInFlightRef.current = Boolean(token);
    setLogoutInFlight(Boolean(token));
    flushSync(() => setPhase({ phase: 'login', session: null, reason: null, error: null }));
    if (!token) return;
    try {
      await requestJson('/api/logout', { method: 'POST', csrf: token, timeoutMs: configRef.current.check_timeout_seconds * 1000 });
      if (epoch !== generation.current) return;
      pendingLogoutToken.current = null;
      setLogoutPending(false);
    } catch (error) {
      if (epoch !== generation.current) return;
      if (error.status === 401) { pendingLogoutToken.current = null; setLogoutPending(false); return; }
      setLogoutPending(true);
      setPhase({ phase: 'login', session: null, reason: null, error: new ApiError('Материалы закрыты, но сервер не подтвердил выход. Повторите выход, когда соединение восстановится.', error.status) });
    } finally {
      logoutInFlightRef.current = false;
      setLogoutInFlight(false);
    }
  }, [invalidate, setPhase]);

  const api = useCallback(async (path, options = {}) => {
    if (!sessionRef.current || phaseRef.current !== 'ready') throw new StaleResponseError();
    const epoch = generation.current;
    const controller = new AbortController();
    const cancel = () => controller.abort();
    options.signal?.addEventListener('abort', cancel, { once: true });
    if (options.signal?.aborted) controller.abort();
    activeRequests.current.add(controller);
    try {
      const result = await requestJson(path, {
        ...options,
        csrf: sessionRef.current.csrf_token,
        signal: controller.signal,
        timeoutMs: configRef.current.check_timeout_seconds * 1000,
      });
      if (epoch !== generation.current || phaseRef.current !== 'ready' || document.visibilityState === 'hidden') throw new StaleResponseError();
      return result;
    } catch (error) {
      if (epoch !== generation.current) throw new StaleResponseError();
      if (error.status === 401) suspend('unauthorized');
      throw error;
    } finally {
      options.signal?.removeEventListener('abort', cancel);
      activeRequests.current.delete(controller);
    }
  }, [suspend]);

  const onAccessProblem = useCallback((error) => {
    if (isDiscarded(error)) return;
    const reason = ({ 401: 'unauthorized', 403: 'forbidden', 409: 'replaced', 410: 'withdrawn' })[error?.status] || (navigator.onLine ? 'network' : 'offline');
    suspend(reason);
  }, [suspend]);

  useEffect(() => {
    restore();
    return () => { invalidate(); };
  }, [restore, invalidate]);

  useEffect(() => {
    const close = (reason) => {
      if (phaseRef.current === 'ready' || phaseRef.current === 'checking') suspend(reason);
    };
    const reopen = () => {
      if (autoResume.current && !manuallyLoggedOut.current && document.visibilityState === 'visible' && navigator.onLine) restore();
    };
    const visibility = () => document.visibilityState === 'hidden' ? close('background') : reopen();
    const pagehide = () => close('background');
    const offline = () => close('offline');
    document.addEventListener('visibilitychange', visibility);
    window.addEventListener('pagehide', pagehide);
    window.addEventListener('pageshow', reopen);
    window.addEventListener('focus', reopen);
    window.addEventListener('offline', offline);
    window.addEventListener('online', reopen);
    return () => {
      document.removeEventListener('visibilitychange', visibility);
      window.removeEventListener('pagehide', pagehide);
      window.removeEventListener('pageshow', reopen);
      window.removeEventListener('focus', reopen);
      window.removeEventListener('offline', offline);
      window.removeEventListener('online', reopen);
    };
  }, [restore, suspend]);

  // Bound the lifetime of lists and editor views as well as individual card leases.
  useEffect(() => {
    if (access.phase !== 'ready') return undefined;
    let alive = true;
    let renewalTimer;
    let expiryTimer;
    const identity = `${access.session.user.role}:${access.session.user.username}`;
    const arm = () => {
      window.clearTimeout(expiryTimer);
      expiryTimer = window.setTimeout(() => { if (alive) suspend('expired'); }, config.lease_seconds * 1000);
      renewalTimer = window.setTimeout(async () => {
        try {
          const data = validSession(await api('/api/session'));
          if (!alive) return;
          if (`${data.user.role}:${data.user.username}` !== identity) { suspend('changed'); return; }
          sessionRef.current = data;
          arm();
        } catch (error) { if (alive && !isDiscarded(error)) onAccessProblem(error); }
      }, Math.min(config.renew_seconds, config.lease_seconds / 2) * 1000);
    };
    arm();
    return () => { alive = false; window.clearTimeout(renewalTimer); window.clearTimeout(expiryTimer); };
  }, [access.phase, access.session?.user?.username, access.session?.user?.role, api, config.lease_seconds, config.renew_seconds, onAccessProblem, suspend]);

  if (access.phase === 'login') return <Login demoMode={config.demo_mode} error={access.error} onLogin={login} logoutPending={logoutPending} logoutInFlight={logoutInFlight} onRetryLogout={logout} />;
  if (access.phase !== 'ready') return <Gate phase={access.phase} reason={access.reason} onResume={restore} />;

  const session = access.session;
  const isEditor = session.user.role === 'editor';
  return <div className="application" data-protected="true">
    <a className="skip-link" href="#workspace-main">Перейти к содержимому</a>
    <header className="app-header"><Brand /><div className="header-context"><span className="header-divider" /><span>{isEditor ? 'Редакторское пространство' : 'Журналистское пространство'}</span></div><div className="header-account">{(config.demo_mode || session.demo_mode) && <SyntheticBadge />}<div className="account-label"><span className="avatar" aria-hidden="true">{isEditor ? 'Р' : 'Ж'}</span><span><strong>{isEditor ? 'Редактор' : 'Журналист'}</strong><small>{session.user.username}</small></span></div><Button icon="logout" onClick={logout} className="logout-button">Выйти</Button></div></header>
    {config.casework_enabled && !legacy ? <InvestigationWorkspace api={api} config={config} role={session.user.role} initialTarget={resumeTarget.current?.role === session.user.role ? resumeTarget.current.workbench : null} onNavigate={(workbench) => { resumeTarget.current = { role: session.user.role, workbench }; }} onAccessProblem={onAccessProblem} onLegacy={() => { resumeTarget.current = null; setLegacy(true); }} onDirtyChange={setWorkspaceDirty} /> : <>
      {config.casework_enabled && <nav className="workbench-navigation" aria-label="Возврат к разборам"><button type="button" disabled={workspaceDirty} onClick={() => { resumeTarget.current = null; setLegacy(false); }}><Icon name="back" size={17} />К разборам и журналистским материалам</button><span className="small muted">Технический набор прежнего этапа</span></nav>}
      {isEditor
        ? <EditorWorkspace api={api} demoMode={config.demo_mode} initialId={resumeTarget.current?.role === 'editor' ? resumeTarget.current.id : null} onNavigate={(id) => { resumeTarget.current = { role: 'editor', id }; }} onDirtyChange={setWorkspaceDirty} />
        : <JournalistWorkspace api={api} config={config} initialId={resumeTarget.current?.role === 'journalist' ? resumeTarget.current.id : null} onNavigate={(id) => { resumeTarget.current = { role: 'journalist', id }; }} onAccessProblem={onAccessProblem} />}
    </>}
    <footer className="app-footer"><span>RuANAL · Разборы и журналистские материалы</span><span><Icon name="lock" size={13} />Доступ проверяется во время работы</span></footer>
  </div>;
}
