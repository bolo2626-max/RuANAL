/**
 * DOM regressions for the real App, transport and journalist components.
 *
 * Every HTTP response is a fictional fixture. jsdom does not verify browser
 * caches, bfcache, screenshots, device behavior or visual layout. These tests
 * exercise observable component behavior when access or navigation changes.
 */
import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import App from '../src/App.jsx';


const TITLE = 'Вымышленное событие для DOM-проверки';
const DETAIL = (revision) => `DOM_FIXTURE_DETAIL_REVISION_${revision}`;

function deferred() {
  let resolve;
  const promise = new Promise((accept) => { resolve = accept; });
  return { promise, resolve };
}

function response(data, status = 200) {
  // Capture the serialized body at response creation, just as a received HTTP
  // response would; later fixture edits cannot mutate an earlier response.
  const body = JSON.stringify(data);
  return { status, ok: status >= 200 && status < 300, text: async () => body };
}

function cardFixture(revision = 7) {
  return {
    id: 'E1',
    revision,
    title: TITLE,
    summary: 'Синтетическая редакционная сводка; это не реальное событие.',
    location: 'Вымышленный павильон Ф-1',
    event_at: '2026-12-07T08:00:00Z',
    approved_at: '2026-12-07T09:00:00Z',
    approved_by: 'Учебный редактор',
    published_at: '2026-12-07T09:01:00Z',
    delivery_class: 'PERSONAL_SUMMARY',
    synthetic: true,
    publication_count: 2,
    chain_count: 1,
    items: [{
      id: 'closed-entrances',
      question: 'Что сообщили о закрытых входах?',
      relation: 'agrees',
      verification: 'unverified',
      evidence_note: '',
      ru: [{ text: DETAIL(revision), source_name: 'Учебный источник Р', published_at: '2026-12-07T08:05:00Z', chain_id: 'fixture-origin' }],
      ua: [{ text: `Синтетичний переклад версії ${revision}`, source_name: 'Навчальний перекладач', published_at: '2026-12-07T08:07:00Z', chain_id: 'fixture-origin' }],
    }],
  };
}

function cardResponse(card) {
  return response({
    card,
    lease: {
      revision: card.revision,
      server_time: new Date().toISOString(),
      expires_at: new Date(Date.now() + 60_000).toISOString(),
      expires_in: 60,
      renew_after: 20,
    },
  });
}

function fixtureServer() {
  const server = {
    authenticated: true,
    card: cardFixture(),
    cards: [cardFixture()],
    pendingCard: null,
    pendingLogout: null,
    requests: [],
    ordering: [],
    unexpected: [],
    sessionNumber: 1,
  };
  const session = () => ({
    user: { username: 'journalist', role: 'journalist' },
    demo_mode: true,
    csrf_token: `synthetic-csrf-${server.sessionNumber}`,
  });

  server.fetch = vi.fn(async (url, options = {}) => {
    const path = new URL(String(url), 'http://fixture.local').pathname;
    const method = options.method || 'GET';
    server.requests.push({ method, path, signal: options.signal });
    if (path === '/api/config' && method === 'GET') {
      return response({ demo_mode: true, lease_seconds: 60, renew_seconds: 20, check_timeout_seconds: 5 });
    }
    if (path === '/api/session' && method === 'GET') {
      return server.authenticated ? response(session()) : response({ detail: 'Требуется вход' }, 401);
    }
    if (path === '/api/journalist/cards' && method === 'GET') {
      return response({ items: server.cards, synthetic: true });
    }
    if (path === '/api/journalist/cards/E1' && method === 'GET') {
      // Intentionally ignore abort for a delayed fixture response. The app must
      // discard it through view/session validity even if transport finishes.
      return server.pendingCard ? server.pendingCard.promise : cardResponse(server.card);
    }
    if (path === '/api/journalist/cards/E1/lease' && method === 'POST') {
      const { revision } = JSON.parse(options.body);
      if (revision !== server.card.revision) return response({ detail: { message: 'Новая версия' } }, 409);
      return response({ lease: {
        revision,
        server_time: new Date().toISOString(),
        expires_at: new Date(Date.now() + 60_000).toISOString(),
        expires_in: 60,
        renew_after: 20,
      } });
    }
    if (path === '/api/logout' && method === 'POST') {
      server.ordering.push('logout-started');
      if (server.pendingLogout) await server.pendingLogout.promise;
      server.authenticated = false;
      server.ordering.push('logout-finished');
      return response({ status: 'signed_out' });
    }
    if (path === '/api/login' && method === 'POST') {
      server.ordering.push('login-started');
      server.authenticated = true;
      server.sessionNumber += 1;
      return response(session());
    }
    server.unexpected.push(`${method} ${path}`);
    throw new Error('Unexpected mocked route');
  });
  return server;
}

let host;
let root;
let server;
let online;
let visibility;
let restoreProperties;

function defineTestProperty(object, name, descriptor) {
  const previous = Object.getOwnPropertyDescriptor(object, name);
  Object.defineProperty(object, name, { configurable: true, ...descriptor });
  restoreProperties.push(() => {
    if (previous) Object.defineProperty(object, name, previous);
    else delete object[name];
  });
}

function button(text) {
  const found = [...host.querySelectorAll('button')].find((entry) => entry.textContent.includes(text));
  expect(found, `Expected a visible DOM button containing: ${text}`).toBeTruthy();
  return found;
}

function article() {
  return host.querySelector('article[aria-label="Утверждённая карточка"]');
}

async function settle() {
  await act(async () => { await Promise.resolve(); });
}

async function click(element) {
  await act(async () => { element.click(); });
  await settle();
}

async function mount() {
  await act(async () => { root.render(<App />); });
  await settle();
  expect(host.querySelector('[data-protected="true"]')).not.toBeNull();
  expect(button(TITLE)).toBeTruthy();
}

async function openCard() {
  await mount();
  await click(button(TITLE));
  expect(article()).not.toBeNull();
  expect(article().textContent).toContain(DETAIL(7));
}

function expectClosed() {
  expect(article()).toBeNull();
  expect(host.textContent).not.toContain(DETAIL(7));
  expect(host.querySelector('[data-protected="true"]')).toBeNull();
  expect(document.documentElement.dataset.privacyLocked).toBe('true');
}

beforeEach(() => {
  online = true;
  visibility = 'visible';
  restoreProperties = [];
  defineTestProperty(window.navigator, 'onLine', { get: () => online });
  defineTestProperty(document, 'visibilityState', { get: () => visibility });
  // Focus movement is irrelevant to these lifecycle assertions. jsdom does not
  // render frames or reproduce scrolling on a physical screen.
  defineTestProperty(window, 'requestAnimationFrame', { value: (callback) => { callback(performance.now()); return 0; } });
  defineTestProperty(window, 'innerWidth', { value: 1200 });
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  document.documentElement.removeAttribute('data-privacy-locked');
  host = document.createElement('div');
  document.body.replaceChildren(host);
  root = createRoot(host);
  server = fixtureServer();
  vi.stubGlobal('fetch', server.fetch);
});

afterEach(async () => {
  await act(async () => { root.unmount(); });
  host.remove();
  for (const restore of restoreProperties.reverse()) restore();
  vi.unstubAllGlobals();
  document.documentElement.removeAttribute('data-privacy-locked');
  expect(server.unexpected).toEqual([]);
});

describe('journalist privacy lifecycle in the DOM', () => {
  it.each([
    ['offline', 'Нет соединения'],
    ['pagehide', 'Просмотр приостановлен'],
  ])('%s removes the opened card and the protected data tree', async (eventName, gateTitle) => {
    await openCard();
    await act(async () => {
      if (eventName === 'offline') online = false;
      window.dispatchEvent(new Event(eventName));
    });
    expectClosed();
    expect(host.querySelector('h1')?.textContent).toBe(gateTitle);
  });

  it('does not restore content when an ignored-abort response arrives after pagehide', async () => {
    server.pendingCard = deferred();
    await mount();
    await click(button(TITLE));
    expect(article()).toBeNull();
    const pendingRequest = server.requests.find((entry) => entry.path === '/api/journalist/cards/E1');
    expect(pendingRequest).toBeTruthy();

    await act(async () => { window.dispatchEvent(new Event('pagehide')); });
    expectClosed();
    expect(pendingRequest.signal.aborted).toBe(true);
    await act(async () => { server.pendingCard.resolve(cardResponse(cardFixture())); });
    await settle();
    expectClosed();
    expect(host.querySelector('h1')?.textContent).toBe('Просмотр приостановлен');
  });

  it('closes the selected body when a successful refreshed list no longer contains it', async () => {
    await openCard();
    server.cards = [];
    await click(button('Обновить список'));
    expect(server.requests.filter((entry) => entry.path === '/api/journalist/cards')).toHaveLength(2);
    expectClosed();
    expect(host.querySelector('h1')?.textContent).toBe('Материал больше недоступен');
  });

  it('does not restore a pending card response after a refreshed list withdraws it', async () => {
    server.pendingCard = deferred();
    await mount();
    await click(button(TITLE));
    expect(article()).toBeNull();
    const pendingRequest = server.requests.find((entry) => entry.path === '/api/journalist/cards/E1');
    expect(pendingRequest).toBeTruthy();

    // The card body has never arrived, so checking only the currently rendered
    // card would miss this withdrawal of the user's pending selection.
    server.cards = [];
    await click(button('Обновить список'));
    expectClosed();
    expect(host.querySelector('h1')?.textContent).toBe('Материал больше недоступен');
    expect(pendingRequest.signal.aborted).toBe(true);

    // A completed old response must not defeat the newer list decision, even
    // when the mocked transport deliberately ignores AbortSignal.
    await act(async () => { server.pendingCard.resolve(cardResponse(cardFixture())); });
    await settle();
    expectClosed();
    expect(host.querySelector('h1')?.textContent).toBe('Материал больше недоступен');
    expect(server.requests.filter((entry) => entry.path === '/api/journalist/cards/E1')).toHaveLength(1);
  });

  it('gates a changed revision and loads it only after the user revalidates access', async () => {
    await openCard();
    server.card = cardFixture(13);
    server.cards = [server.card];
    await click(button('Обновить список'));
    expectClosed();
    expect(host.textContent).not.toContain(DETAIL(13));
    expect(host.querySelector('h1')?.textContent).toBe('Опубликована новая версия');
    expect(server.requests.filter((entry) => entry.path === '/api/journalist/cards/E1')).toHaveLength(1);

    await click(button('Открыть актуальную версию'));
    expect(article()).not.toBeNull();
    expect(article().textContent).toContain(DETAIL(13));
    expect(host.textContent).not.toContain(DETAIL(7));
    expect(server.requests.filter((entry) => entry.path === '/api/journalist/cards/E1')).toHaveLength(2);
  });

  it('serializes logout and a later login so an old logout cannot clear the new session', async () => {
    await openCard();
    server.pendingLogout = deferred();
    await click(button('Выйти'));
    expectClosed();
    expect(server.ordering).toEqual(['logout-started']);
    const pendingLoginButton = button('Войти журналистом');
    expect(pendingLoginButton.disabled).toBe(true);
    await click(pendingLoginButton);
    expect(server.requests.filter((entry) => entry.path === '/api/login')).toHaveLength(0);

    await act(async () => { server.pendingLogout.resolve(); });
    await settle();
    expect(button('Войти журналистом').disabled).toBe(false);
    await click(button('Войти журналистом'));
    expect(server.ordering).toEqual(['logout-started', 'logout-finished', 'login-started']);
    expect(host.querySelector('[data-protected="true"]')).not.toBeNull();
    await click(button(TITLE));
    expect(article()?.textContent).toContain(DETAIL(7));
    expect(host.textContent).not.toContain('сервер не подтвердил выход');
  });
});
