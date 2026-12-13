// #762: the toolbar popup's Pause switch. While it is on the background page refuses every agent
// command with paused_by_user; the popup's own requests, pending approvals and the bridge's
// housekeeping go on; only the popup changes the state, which storage.local keeps across a reload.
// Run with: node tests/pause.cjs (no browser or npm dependencies).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { harness, run } = require('./shared_browser.cjs');

const flush = async () => { for (let i = 0; i < 10; i++) await new Promise(resolve => setImmediate(resolve)); };
const REFUSAL = { error: 'Kitsune is paused by the user; nothing was done', code: 'paused_by_user', retryable: false,
  state: { paused: true } };
const refused = result => {
  const { hint, ...rest } = result;
  assert.deepEqual(rest, REFUSAL);
  assert.match(hint, /paused Kitsune in the browser's toolbar popup, and only they can resume it/);
  assert.match(hint, /Tell the user and wait; do not retry, open other tabs or work around it/);
};

// The shared harness with what the switch touches: storage.local, the toolbar button and the bridge socket.
function paused() {
  const h = harness({ userTabsWritable: false });
  const store = {}, button = {}, sent = [];
  h.browser.storage = { local: { get: async key => ({ [key]: store[key] }), set: async values => { Object.assign(store, values); } } };
  h.browser.browserAction = { setBadgeText: ({ text }) => { button.badge = text; },
    setTitle: ({ title }) => { button.title = title; }, setBadgeBackgroundColor: ({ color }) => { button.color = color; } };
  h.context.testSent = sent;
  vm.runInContext('ws = { readyState: WebSocket.OPEN, send: data => testSent.push(data) }', h.context);
  return Object.assign(h, { store, button, bridge: () => sent.map(data => JSON.parse(data)), pause: on => h.popup({ action: 'setPaused', paused: on }) });
}

async function testEveryAgentCommandIsRefusedUntilThePopupResumes() {
  const h = paused();
  const own = { ownerId: 'agent' };
  const { tabId } = await h.send({ action: 'newTab', url: 'https://agent.example/a', ...own });
  assert.deepEqual(await h.popup({ action: 'paused' }), { paused: false });
  assert.deepEqual(await h.pause(true), { paused: true });
  assert.deepEqual(h.store, { paused: true });
  assert.deepEqual(h.bridge(), [{ type: 'paused', paused: true }]);
  assert.deepEqual(h.button, { title: 'Kitsune (paused)', color: '#b45309', badge: '||' });
  const calls = h.calls.length, messages = h.sent.length;
  for (const command of [
    { action: 'getSnapshot', tabId }, { action: 'getPageText', tabId: 1 }, { action: 'getTabs' },
    { action: 'screenshot', tabId }, { action: 'query', tabId, selector: 'a' }, { action: 'waitForUrl', tabId, pattern: 'x' },
    { action: 'click', tabId, selector: '#go' }, { action: 'type', tabId, selector: '#q', text: 'x' },
    { action: 'navigate', tabId, url: 'https://agent.example/b' }, { action: 'newTab', url: 'https://agent.example/c' },
    { action: 'closeTab', tabId }, { action: 'executeJS', tabId, code: '1' }, { action: 'cookies', op: 'get' },
    { action: 'createWindow', url: 'https://agent.example/w' }, { action: 'reloadExtension' },
    // What the bridge sends for an agent's call: OS input, ask-before-act, a terminal sign-in.
    { action: 'screenPoint', tabId, selector: '#go', click: true }, { action: 'agentInput', tabId, ms: 100 },
    { action: 'focusState', tabId, selector: '#go' }, { action: 'checkTabWrite', tabId, writeAction: 'click' },
    { action: 'checkUserActivity', tabId }, { action: 'describeTarget', tabId, selector: '#go' },
    { action: 'credentialFields', tabId }, { action: 'fillCredentials', tabId, values: { password: 'x' } },
    { action: 'not an action' },
  ]) refused(await h.send({ ...own, ...command }));
  assert.equal(h.calls.length, calls, 'no browser API was called');
  assert.equal(h.sent.length, messages, 'nothing reached a page');
  assert.ok(h.tabs[tabId], 'the agent tab stays open');

  // Only the popup reads or sets it: a page's content script gets no answer and changes nothing.
  const page = { id: h.browser.runtime.id, tab: { id: 1 }, url: 'https://user.example/one' };
  assert.equal(await h.popup({ action: 'setPaused', paused: false }, page), undefined);
  assert.equal(await h.popup({ action: 'paused' }, page), undefined);
  // Nor does a command, whatever it is called or carries.
  for (const command of [{ action: 'setPaused', paused: false }, { action: 'paused', paused: false },
    { action: 'getTabs', paused: false }]) refused(await h.send(command));
  assert.deepEqual(await h.popup({ action: 'paused' }), { paused: true });

  // Resuming lets the next call through; nothing was queued while paused.
  assert.deepEqual(await h.pause(false), { paused: false });
  assert.deepEqual(h.store, { paused: false });
  assert.deepEqual(h.bridge().at(-1), { type: 'paused', paused: false });
  assert.deepEqual(h.button, { title: null, color: null, badge: '' });
  assert.equal((await h.send({ action: 'click', tabId, selector: '#go', ...own })).ok, true);
  assert.deepEqual(h.sent.slice(messages).filter(([action]) => action === 'click'), [['click', tabId]]);
  assert.equal((await h.send({ action: 'getTabs', ...own })).tabs.length, 3);
  // Anything but true from the popup is off.
  assert.deepEqual(await h.pause('yes'), { paused: false });
}

async function testHousekeepingAndThePopupGoOnWhilePaused() {
  const h = paused();
  const own = { ownerId: 'agent', userTabsWritable: true };
  const { tabId } = await h.send({ action: 'newTab', url: 'https://agent.example/a', ...own });
  // An OS click shows the agent's tab; the user pauses before the bridge gives their tab back.
  const point = await run(h, { action: 'screenPoint', tabId, selector: '#go', click: true, ...own }, 200);
  assert.deepEqual([point.tabId, point.previousTabId], [tabId, 1]);
  assert.deepEqual(h.shown(), [tabId]);
  await h.pause(true);
  assert.deepEqual(await h.send({ action: 'restoreActiveTab', tabId: 1, from: tabId, ...own }), { ok: true, restored: true });
  assert.deepEqual(h.shown(), [1], 'the user sees their tab again');
  // The bridge's keep-alive ping and the MCP server's session lifecycle are not an agent's commands.
  assert.deepEqual(await h.send({ action: 'keepAlive', tabId, ...own }), { ok: true });
  assert.deepEqual(h.sent.at(-1), ['keepAlive', tabId]);
  const session = { ownerId: 'agent', sessionId: 'session-a', clientName: 'Client A' };
  assert.deepEqual(await h.send({ action: 'openHandoffSession', ...session }), { ok: true });
  assert.deepEqual(await h.send({ action: 'endHandoffSession', ...session }), { ok: true });
  // The popup's own requests: status, the tab count and Close agent tabs.
  assert.equal((await h.popup({ action: 'popupStatus' })).connected, true);
  assert.deepEqual(await h.popup({ action: 'agentTabCount' }), { count: 1 });
  assert.deepEqual(await h.popup({ action: 'closeAgentTabs' }), { closed: 1 });
  assert.equal(h.tabs[tabId], undefined);
}

async function testPendingRequestsStayAndNewOnesAreRefused() {
  const h = paused();
  const session = { ownerId: 'agent', sessionId: 'session-a', clientName: 'Client A' };
  await h.send({ action: 'openHandoffSession', ...session });
  const approval = extra => h.send({ action: 'toolApproval', tool: 'browser_cookies', clientId: 'c1', ...extra });
  const handoff = extra => h.send({ action: 'requestTab', ...session, tabId: 2, reason: 'Work here', ...extra });
  // Asked before the pause: one the popup answers, one the MCP server holds a token for, one handoff.
  const waiting = approval();
  const token = (await approval({ together: true })).state.confirmToken;
  const requested = handoff();
  await h.tick(0);
  await h.pause(true);
  assert.equal(h.button.badge, '2', 'the badge keeps the pending count');
  assert.equal(h.button.title, 'Kitsune (paused)');
  // New requests ask nothing.
  refused(await approval());
  refused(await approval({ together: true }));
  refused(await h.send({ action: 'requestTab', ...session, tabId: 1, reason: 'Work here' }));
  assert.equal((await h.popup({ action: 'toolApprovals' })).length, 1);
  assert.equal((await h.popup({ action: 'handoffs' })).requests.length, 1);
  // The answers to the pending ones arrive: in the popup, and for the token the server waits with.
  const [card] = await h.popup({ action: 'toolApprovals' });
  await h.popup({ action: 'toolApprovalDecision', id: card.id, decision: 'once' });
  assert.deepEqual(await waiting, { ok: true, tool: 'browser_cookies', scope: 'once' });
  const held = approval({ confirmToken: token, wait: true });
  await h.tick(0);
  await h.popup({ action: 'toolApprovalDecision', id: token, decision: 'session' });
  assert.deepEqual(await held, { ok: true, tool: 'browser_cookies', scope: 'session' });
  const [request] = (await h.popup({ action: 'handoffs' })).requests;
  await h.popup({ action: 'handoffDecision', id: request.id, decision: 'approve' });
  assert.deepEqual(await requested, { ok: true, tabId: 2, owned: true });
  assert.equal(h.button.badge, '||', 'nothing pending: the pause mark');
  // What the user allowed while paused is refused like any other command until they resume.
  refused(await h.send({ action: 'cookies', op: 'get', ...session }));
  refused(await h.send({ action: 'click', tabId: 2, selector: '#go', ...session }));
  await h.pause(false);
  assert.equal((await h.send({ action: 'click', tabId: 2, selector: '#go', ...session })).ok, true);
}

// The whole background page as a browser start loads it, with the profile's storage.local.
function start(store) {
  const clock = { now: 1_000_000 };
  const tabs = new Map(), removed = [], sockets = [], button = {};
  const event = () => {
    const listeners = new Set();
    return { addListener: fn => listeners.add(fn), removeListener: fn => listeners.delete(fn),
      emit: (...args) => [...listeners].map(fn => fn(...args)) };
  };
  const onMessage = event(), onAlarm = event();
  class WebSocket {
    static OPEN = 1;
    constructor() { Object.assign(this, { readyState: WebSocket.OPEN, messages: [] }); sockets.push(this); }
    send(message) { this.messages.push(JSON.parse(message)); }
    close() { this.readyState = 3; }
  }
  const browser = {
    tabs: {
      onCreated: event(), onUpdated: event(), onRemoved: event(), onActivated: event(),
      get: async id => { if (!tabs.has(id)) throw new Error(`Invalid tab ID: ${id}`); return { ...tabs.get(id) }; },
      query: async () => [...tabs.values()].map(tab => ({ ...tab })),
      remove: async id => { tabs.delete(id); removed.push(id); },
      sendMessage: async () => null,
      executeScript: async () => {},
    },
    alarms: { create() {}, onAlarm },
    windows: { onCreated: event(), onRemoved: event(), getLastFocused: async () => ({ id: 1, focused: true }),
      getAll: async () => [{ id: 1 }] },
    permissions: { onAdded: event(), onRemoved: event(), contains: async () => true },
    storage: { local: { get: async key => ({ [key]: store[key] }), set: async values => { Object.assign(store, values); } } },
    browserAction: { setBadgeText: ({ text }) => { button.badge = text; }, setTitle: ({ title }) => { button.title = title; },
      setBadgeBackgroundColor: ({ color }) => { button.color = color; } },
    runtime: { id: 'kitsune', onMessage, onStartup: event(), onInstalled: event(),
      getManifest: () => ({ version: '0.0.0' }), getURL: path => `moz-extension://kitsune/${path}` },
  };
  const context = vm.createContext({ browser, URL, WebSocket, crypto, console: { log() {}, error() {} },
    setTimeout: () => 0, clearTimeout() {}, setInterval: () => 0, clearInterval() {} });
  vm.runInContext('Date', context).now = () => clock.now;
  vm.runInContext(fs.readFileSync('extension/background/background.js', 'utf8'), context);
  const popup = message => Promise.resolve(onMessage.emit(message,
    { id: 'kitsune', url: 'moz-extension://kitsune/popup/popup.html' }).find(reply => reply !== undefined))
    .then(reply => JSON.parse(JSON.stringify(reply)));
  return { context, clock, tabs, removed, button, popup, onAlarm, socket: () => sockets.at(-1),
    send: command => context.handleCommand(command).then(result => JSON.parse(JSON.stringify(result))) };
}

// The token alone approves a handoff, and an agent whose client has no prompt holds it.
async function testAHandoffTokenDoesNotApproveWhilePaused() {
  const h = paused();
  const session = { ownerId: 'agent', sessionId: 'session-a', clientName: 'Client A' };
  await h.send({ action: 'openHandoffSession', ...session });
  const handoff = extra => h.send({ action: 'requestTab', ...session, tabId: 2, reason: 'Work here', ...extra });
  const token = (await handoff({ together: true })).state.confirmToken;
  await h.pause(true);
  refused(await handoff({ confirmToken: token }));
  refused(await h.send({ action: 'click', tabId: 2, selector: '#go', ...session }));
  await h.pause(false);
  assert.deepEqual(await handoff({ confirmToken: token }), { ok: true, tabId: 2, owned: true },
    'the request stayed: the same token approves once the user resumed');
}

async function testTheStateSurvivesAReloadAndABrowserRestart() {
  const profile = {};
  const first = start(profile);
  first.socket().onopen();
  await flush();
  assert.deepEqual(first.socket().messages.filter(m => m.type === 'paused'), [], 'a new profile is not paused');
  assert.deepEqual(first.button, { badge: '' }, 'no pause mark, title or colour');
  assert.deepEqual(await first.popup({ action: 'setPaused', paused: true }), { paused: true });
  assert.deepEqual(first.socket().messages.at(-1), { type: 'paused', paused: true });
  assert.deepEqual(profile, { paused: true });

  // The background page starts again on the same profile: an extension reload, or a browser restart.
  const second = start(profile);
  refused(await second.send({ action: 'getTabs' }));  // also the first command, before anything else ran
  assert.deepEqual(await second.popup({ action: 'paused' }), { paused: true });
  assert.deepEqual(second.button, { title: 'Kitsune (paused)', color: '#b45309', badge: '||' });
  // The bridge is told when the extension connects, after its hello.
  second.socket().onopen();
  await flush();
  const types = second.socket().messages.map(m => m.type);
  assert.ok(types.includes('hello') && types.indexOf('hello') < types.indexOf('paused'), types.join());
  assert.deepEqual(second.socket().messages.find(m => m.type === 'paused'), { type: 'paused', paused: true });

  // Idle auto-close is the extension's own housekeeping, not an agent command: it goes on.
  second.tabs.set(7, { id: 7, windowId: 1, active: false, pinned: false, audible: false, url: 'https://agent.example/' });
  second.context.markAgentTab(7);
  second.clock.now += 6 * 60000;
  second.onAlarm.emit({ name: 'kitsune.agentTabIdleSweep' });
  await flush();
  assert.deepEqual(second.removed, [7]);

  // Resumed in the popup, it stays resumed after the next start.
  assert.deepEqual(await second.popup({ action: 'setPaused', paused: false }), { paused: false });
  const third = start(profile);
  assert.deepEqual(await third.popup({ action: 'paused' }), { paused: false });
  assert.deepEqual((await third.send({ action: 'getTabs' })).tabs, []);
}

// The popup page's switch, against the background's two messages.
async function testThePopupSwitch() {
  class Element {
    constructor() { Object.assign(this, { children: [], listeners: {}, textContent: '', className: '', hidden: false }); }
    append(child) { this.children.push(child); }
    replaceChildren() { this.children = []; }
    addEventListener(name, fn) { this.listeners[name] = fn; }
  }
  const elements = new Map(), messages = [];
  const get = id => elements.get(id) ?? elements.set(id, new Element()).get(id);
  const state = { paused: true, fail: false };
  get('pause-switch').disabled = true;  // as popup.html ships it, until the state is known
  const context = vm.createContext({
    document: { getElementById: get, createElement: () => new Element() },
    browser: {
      storage: { local: { get: async () => ({}), set: async () => {} } },
      runtime: { sendMessage: async message => {
        messages.push(JSON.parse(JSON.stringify(message)));
        if (message.action === 'paused') return { paused: state.paused };
        if (message.action === 'setPaused') {
          if (state.fail) throw new Error('unavailable');
          return { paused: state.paused = message.paused };
        }
        if (message.action === 'handoffs') return { requests: [], tabs: [] };
        return message.action === 'popupStatus' ? { connected: true, calls: 0, lastActivity: null }
          : message.action === 'agentTabCount' ? { count: 0 } : [];
      } },
    },
    Date, setInterval() {},
  });
  vm.runInContext(fs.readFileSync('extension/popup/popup.js', 'utf8'), context);
  await flush();
  const toggle = get('pause-switch'), note = get('pause-note'), section = get('pause');
  assert.deepEqual([toggle.checked, toggle.disabled, section.className], [true, false, 'pause paused']);
  assert.match(note.textContent, /^Paused: every agent command is refused/);
  // Turning it off resumes.
  toggle.checked = false;
  await toggle.listeners.change();
  assert.deepEqual(messages.find(m => m.action === 'setPaused'), { action: 'setPaused', paused: false });
  assert.deepEqual([toggle.checked, toggle.disabled, section.className], [false, false, 'pause']);
  assert.match(note.textContent, /^Refuses every agent command/);
  // A change the background did not take shows the state it has, and says so.
  state.fail = true;
  toggle.checked = true;
  await toggle.listeners.change();
  assert.deepEqual([toggle.checked, toggle.disabled, section.className], [false, false, 'pause']);
  assert.equal(note.textContent, 'Could not save Pause. Try again.');
  // The page has the switch the script drives, off the keyboard path of the other controls.
  const html = fs.readFileSync('extension/popup/popup.html', 'utf8');
  assert.match(html, /<input id="pause-switch" type="checkbox" role="switch" aria-describedby="pause-note" disabled>/);
  assert.match(html, /<section id="pause" class="pause"/);
}

(async () => {
  await testEveryAgentCommandIsRefusedUntilThePopupResumes();
  await testHousekeepingAndThePopupGoOnWhilePaused();
  await testPendingRequestsStayAndNewOnesAreRefused();
  await testAHandoffTokenDoesNotApproveWhilePaused();
  await testTheStateSurvivesAReloadAndABrowserRestart();
  await testThePopupSwitch();
  console.log('pause: ok');
})().catch(error => { console.error(error); process.exit(1); });
