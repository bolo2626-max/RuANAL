import React, { useCallback, useEffect, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { ApiError, isDiscarded, requestJson, StaleResponseError } from './api.js';
import { Badge, Brand, Button, Icon, LoadingState, Notice, SyntheticBadge } from './ui.jsx';
import EditorWorkspace from './EditorWorkspace.jsx';
import JournalistWorkspace from './JournalistWorkspace.jsx';
import InvestigationWorkspace from './InvestigationWorkspace.jsx';

const DEFAULT_CONFIG = { demo_mode: false, casework_enabled: false, lease_seconds: 60, renew_seconds: 20, check_timeout_seconds: 5 };
const GATE_MESSAGES = {
  background: { title: 'Перегляд призупинено', text: 'Перевіримо доступ і відкриємо актуальну версію.', button: 'Перевірити доступ' },
  offline: { title: 'Немає з’єднання', text: 'Вміст приховано. Підключіться до мережі й перевірте доступ.', button: 'Спробувати ще раз', icon: 'offline' },
  expired: { title: 'Потрібно перевірити доступ', text: 'Час перегляду минув. Вміст закрито до перевірки доступу.', button: 'Перевірити доступ' },
  network: { title: 'Доступ не підтверджено', text: 'Сервер не відповів вчасно. Перевірте доступ ще раз.', button: 'Спробувати ще раз' },
  replaced: { title: 'Опубліковано нову версію', text: 'Стаття або її підстави змінилися. Відкриємо актуальну версію після перевірки доступу.', button: 'Відкрити актуальну версію', icon: 'refresh' },
  withdrawn: { title: 'Статтю відкликано', text: 'Редакція закрила доступ до перевірки або її підстав. Поверніться до списку доступних статей.', button: 'До списку' },
  forbidden: { title: 'Стаття більше недоступна', text: 'Умови доступу змінилися. Поверніться до списку доступних статей.', button: 'До списку' },
  changed: { title: 'Сесію змінено', text: 'Оновіть сторінку, щоб продовжити з поточними правами.', button: 'Перевірити доступ' },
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
    throw new ApiError('Сервер не підтвердив права редактора.', 403);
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
      <div className="login-story-body"><span className="eyebrow">Робочий простір редакції</span><h1>Від допису —<br /><em>до перевіреної статті.</em></h1><p>Оберіть допис RU або UA, перевірте твердження та підготуйте статтю.</p></div>
      <ol className="login-steps"><li><span>01</span><div><strong>Обрати допис</strong><p>Знайти пов’язані повідомлення</p></div></li><li><span>02</span><div><strong>Перевірити твердження</strong><p>Зіставити з доказами й визначити межі висновку</p></div></li><li><span>03</span><div><strong>Створити статтю</strong><p>Написати текст і передати редактору</p></div></li></ol>
      <div className="login-story-footer"><Icon name="lock" size={16} /><span>Оригінали доступні лише редакції.</span></div>
    </section>
    <section className="login-form-area">
      <div className="login-card">
        <Badge icon="lock">Вхід для редакції</Badge>
        <h2>Увійти до RuANAL</h2><p className="login-lead">Використайте свій обліковий запис редакції.</p>
        {error && <Notice kind="error">{error.message || error}{logoutPending && <Button onClick={onRetryLogout} className="notice-action">Повторити вихід</Button>}</Notice>}
        {logoutInFlight && <Notice>Завершуємо сесію. Дочекайтеся відповіді сервера.</Notice>}
        <form onSubmit={submit} className="login-form">
          <label className="field-label" htmlFor="username">Ім’я користувача<input id="username" name="username" autoComplete="username" autoCapitalize="none" spellCheck="false" value={username} onChange={(event) => setUsername(event.target.value)} disabled={logoutInFlight} required placeholder="Ваш обліковий запис" /></label>
          <label className="field-label" htmlFor="password">Пароль<input id="password" name="password" type="password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} disabled={logoutInFlight} required placeholder="Введіть пароль" /></label>
          <Button type="submit" variant="primary" icon="arrow" className="login-submit" disabled={logoutInFlight}>Увійти</Button>
        </form>
        {demoMode && <div className="demo-login"><SyntheticBadge /><h3>Переглянути навчальний приклад</h3><p>Навчальні облікові записи доступні лише в цьому режимі.</p><div className="demo-login-buttons"><Button disabled={logoutInFlight} onClick={() => onLogin({ username: 'editor', password: 'editor-demo' })}>Увійти як редактор</Button><Button disabled={logoutInFlight} onClick={() => onLogin({ username: 'journalist', password: 'journalist-demo' })}>Увійти як журналіст</Button></div><details><summary>Дані для входу вручну</summary><p><strong>Редактор:</strong> editor / editor-demo<br /><strong>Журналіст:</strong> journalist / journalist-demo</p></details></div>}
        <p className="login-footer"><Icon name="info" size={16} />Після виходу зі сторінки чи втрати мережі доступ перевіряється знову.</p>
      </div>
    </section>
  </main>;
}

function Gate({ phase, reason, onResume }) {
  const message = GATE_MESSAGES[reason] || GATE_MESSAGES.background;
  return <div className="gate-page"><header><Brand /></header><main className="gate-card">
    {phase === 'checking' ? <><span className="gate-symbol"><Icon name="lock" size={30} /></span><h1>Перевіряємо доступ</h1><p>Відкриємо сторінку після відповіді сервера.</p><LoadingState label="Перевіряємо сесію…" /></>
      : <><span className="gate-symbol"><Icon name={message.icon || 'lock'} size={30} /></span><h1>{message.title}</h1><p>{message.text}</p><Button variant="primary" onClick={onResume} icon="refresh">{message.button}</Button></>}
    <small>Застосунок не зберігає матеріали для перегляду без мережі.</small>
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
      ? { phase: 'login', session: null, reason: null, error: new ApiError('Сесію завершено. Увійдіть знову.', 401) }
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
      setPhase({ phase: 'login', session: null, reason: null, error: new ApiError('Вміст приховано, але сервер не підтвердив вихід. Повторіть вихід після відновлення з’єднання.', error.status) });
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
    <a className="skip-link" href="#workspace-main">Перейти до вмісту</a>
    <header className="app-header"><Brand /><div className="header-context"><span className="header-divider" /><span>{isEditor ? 'Простір редактора' : 'Простір журналіста'}</span></div><div className="header-account">{(config.demo_mode || session.demo_mode) && <SyntheticBadge />}<div className="account-label"><span className="avatar" aria-hidden="true">{isEditor ? 'Р' : 'Ж'}</span><span><strong>{isEditor ? 'Редактор' : 'Журналіст'}</strong><small>{session.user.username}</small></span></div><Button icon="logout" onClick={logout} className="logout-button">Вийти</Button></div></header>
    {config.casework_enabled && !legacy ? <InvestigationWorkspace api={api} config={config} role={session.user.role} initialTarget={resumeTarget.current?.role === session.user.role ? resumeTarget.current.workbench : null} onNavigate={(workbench) => { resumeTarget.current = { role: session.user.role, workbench }; }} onAccessProblem={onAccessProblem} onLegacy={() => { resumeTarget.current = null; setLegacy(true); }} onDirtyChange={setWorkspaceDirty} /> : <>
      {config.casework_enabled && <nav className="workbench-navigation" aria-label="Повернення до перевірок"><button type="button" disabled={workspaceDirty} onClick={() => { resumeTarget.current = null; setLegacy(false); }}><Icon name="back" size={17} />До перевірок і статей</button><span className="small muted">Попередній навчальний сценарій</span></nav>}
      {isEditor
        ? <EditorWorkspace api={api} demoMode={config.demo_mode} initialId={resumeTarget.current?.role === 'editor' ? resumeTarget.current.id : null} onNavigate={(id) => { resumeTarget.current = { role: 'editor', id }; }} onDirtyChange={setWorkspaceDirty} />
        : <JournalistWorkspace api={api} config={config} initialId={resumeTarget.current?.role === 'journalist' ? resumeTarget.current.id : null} onNavigate={(id) => { resumeTarget.current = { role: 'journalist', id }; }} onAccessProblem={onAccessProblem} />}
    </>}
    <footer className="app-footer"><span>RuANAL · Перевірки та статті</span><span><Icon name="lock" size={13} />Доступ перевіряється під час роботи</span></footer>
  </div>;
}
