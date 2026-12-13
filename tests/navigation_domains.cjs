// #745: the bridge sends the user's navigation domains; the background page cancels a top-level
// http(s) load outside them in an agent tab and reports it to the next command on that tab.
// #763: the options page's denied domains apply on top of them, from storage.local.
// Run with: node tests/navigation_domains.cjs (no browser or npm dependencies).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { harness } = require('./shared_browser.cjs');

const DOMAINS = { type: 'navigationDomains', allowedDomains: ['example.com'], deniedDomains: ['bank.example.com'],
  viewPage: 'http://127.0.0.1:47651/view' };

// A harness whose browser has blocking webRequest; the bridge message arrives over the WebSocket.
// stored: the browser's storage.local, where the options page keeps its denied domains (#763).
function limited(domains = DOMAINS, stored = undefined) {
  const changed = new Set();
  const storage = stored && {
    local: { get: async key => (key in stored ? { [key]: stored[key] } : {}) },
    onChanged: { addListener: fn => changed.add(fn) },
  };
  const h = harness({ userTabsWritable: false, storage });
  // The options page saves its list.
  h.userSaves = async deniedDomains => {
    stored.deniedDomains = deniedDomains;
    changed.forEach(fn => fn({ deniedDomains: {} }, 'local'));
    await h.tick(0);
  };
  h.toBridge = [];
  vm.runInContext('ws', h.context).send = message => h.toBridge.push(JSON.parse(message));
  vm.runInContext(fs.readFileSync('extension/background/history.js', 'utf8'), h.context);
  vm.runInContext(fs.readFileSync('extension/background/tool-approvals.js', 'utf8'), h.context);
  const listeners = new Map();
  h.browser.webRequest = { onBeforeRequest: {
    addListener: (fn, filter, extra) => listeners.set(fn, { filter, extra }),
    removeListener: fn => listeners.delete(fn),
    hasListener: fn => listeners.has(fn),
  } };
  h.listeners = listeners;
  h.bridgeSends = message => {
    h.context.testMessage = JSON.stringify(message);
    return vm.runInContext('ws.onmessage({ data: testMessage })', h.context);
  };
  // What the browser's blocking listener answers for a main-frame request in tabId.
  h.request = (tabId, url) => JSON.parse(JSON.stringify(
    [...listeners.keys()].map(fn => fn({ tabId, url, type: 'main_frame' }))[0]));
  return (domains ? h.bridgeSends(domains) : h.tick(0)).then(() => h);
}

async function testTheListenerFollowsTheLists() {
  const h = await limited();
  assert.equal(h.listeners.size, 1);
  const [{ filter, extra }] = h.listeners.values();
  assert.deepEqual([JSON.parse(JSON.stringify(filter)), [...extra]],
    [{ urls: ['<all_urls>'], types: ['main_frame'] }, ['blocking']]);
  await h.bridgeSends({ ...DOMAINS, allowedDomains: ['docs.example.com'] });
  assert.equal(h.listeners.size, 1, 'one listener');
  // No lists: no blocking listener on any load.
  await h.bridgeSends({ type: 'navigationDomains', allowedDomains: [], deniedDomains: [] });
  assert.equal(h.listeners.size, 0);
  // Without blocking webRequest (the Chrome build) nothing throws.
  delete h.browser.webRequest;
  await h.bridgeSends(DOMAINS);
}

async function testOnlyAgentTabsHttpLoadsOutsideTheListsAreCancelled() {
  const h = await limited();
  const agent = (await h.send({ action: 'newTab', url: 'https://example.com/' })).tabId;
  for (const [url, cancel] of [
    ['https://example.com/a', false], ['http://docs.EXAMPLE.com:8080/', false], ['https://example.com./', false],
    ['https://other.test/', true], ['https://notexample.com/', true], ['https://bank.example.com/', true],
    ['https://login.bank.example.com./', true], ['about:blank', false], ['data:text/html,x', false],
    ['moz-extension://kitsune-test/page.html', false],
    // The bridge's page for a bare image URL goes by the image's URL.
    ['http://127.0.0.1:47651/view?src=https%3A%2F%2Fexample.com%2Fcat.png', false],
    ['http://127.0.0.1:47651/view?src=https%3A%2F%2Fother.test%2Fcat.png', true],
    ['http://127.0.0.1:47651/api/status', true],
  ]) {
    assert.deepEqual(h.request(agent, url), cancel ? { cancel: true } : {}, url);
  }
  // The user's tab and requests outside tabs load freely.
  assert.deepEqual(h.request(1, 'https://other.test/'), {});
  assert.deepEqual(h.request(-1, 'https://other.test/'), {});
}

async function testACancelledLoadIsReportedOnceByTheNextCommand() {
  // During the command (a click on a link): the command's error.
  const h = await limited();
  const agent = (await h.send({ action: 'newTab', url: 'https://example.com/' })).tabId;
  const clicked = [];
  h.browser.tabs.sendMessage = (original => async (id, msg) => {
    if (msg.action === 'click') { clicked.push(id); h.request(id, 'https://other.test/?token=ghp_abcdefghijklmnopqrstuvwxyz0123456789'); }
    return original(id, msg);
  })(h.browser.tabs.sendMessage);
  const result = await h.send({ action: 'click', tabId: agent, selector: 'a' });
  assert.deepEqual(clicked, [agent]);
  assert.equal(result.code, 'domain_not_allowed');
  assert.equal(result.retryable, false);
  assert.match(result.error, /^The tab's navigation to https:\/\/other\.test\/\?token=\[redacted\] was blocked/);
  assert.deepEqual(result.state, { tabId: agent, url: 'https://other.test/?token=[redacted]',
    allowedDomains: ['example.com'], deniedDomains: ['bank.example.com'] });
  assert.match(result.hint, /KITSUNE_ALLOWED_DOMAINS, KITSUNE_DENIED_DOMAINS/);
  assert.equal((await h.send({ action: 'getPageInfo', tabId: agent })).code, undefined, 'reported once');

  // After the command (a page's own redirect later): a warning on the next command's result.
  h.request(agent, 'https://bank.example.com/');
  await h.tick(10);
  // The bridge's own commands leave it for the agent's.
  await h.send({ action: 'keepAlive', tabId: agent });
  const next = await h.send({ action: 'getPageInfo', tabId: agent });
  assert.equal(next.error, undefined);
  assert.equal(next.warning.code, 'domain_not_allowed');
  assert.equal(next.warning.state.url, 'https://bank.example.com/');
  assert.equal((await h.send({ action: 'getPageInfo', tabId: agent })).warning, undefined, 'reported once');
}

async function testExplicitUrlsAreRefusedBeforeTheirTabExists() {
  const h = await limited();
  // The browser's URL parser decides: this one goes to other.test.
  for (const [action, url] of [['newTab', 'https://other.test/'], ['newTab', 'http://other.test\\@example.com/'],
    ['createWindow', ['https://example.com/', 'https://bank.example.com/']]]) {
    const result = await h.send({ action, url });
    assert.equal(result.code, 'domain_not_allowed', JSON.stringify(url));
    assert.equal(result.state.tabId, undefined);
  }
  assert.deepEqual(h.calls.filter(([name]) => ['tabs.create', 'windows.create'].includes(name)), [], 'nothing opened');
  // A navigation, also of the user's tab a writable client may navigate (blockNavigation skips user tabs).
  for (const tabId of [(await h.send({ action: 'newTab', url: 'https://docs.example.com/' })).tabId, 1]) {
    const result = await h.send({ action: 'navigate', tabId, url: 'http://other.test\\@example.com/', userTabsWritable: true });
    assert.equal(result.code, 'domain_not_allowed', `navigate tab ${tabId}`);
  }
  assert.deepEqual(h.calls.filter(([name, , props]) => name === 'tabs.update' && props?.url), [], 'nothing navigated');
  // A duplicate of a tab on an excluded site, the user's too: the copy would load before it is the agent's.
  h.tabs[1].url = 'https://bank.example.com/account';
  const duplicate = await h.send({ action: 'duplicateTab', tabId: 1 });
  assert.equal(duplicate.code, 'domain_not_allowed');
  assert.equal(duplicate.state.url, 'https://bank.example.com/account');
  assert.deepEqual(h.calls.filter(([name]) => name === 'tabs.duplicate'), [], 'nothing duplicated');
}

async function testAHistoryStepToAnExcludedPageIsUndone() {
  // A step the page cache serves sends no request, so blockNavigation never sees it. tabs.goBack
  // resolves before the tab shows the entry, as in Firefox: the tab changes 300 ms later.
  const h = await limited();
  const agent = (await h.send({ action: 'newTab', url: 'https://example.com/' })).tabId;
  const steps = [];
  const step = (name, url) => async id => {
    steps.push(name);
    h.context.setTimeout(() => { h.tabs[id].url = url; }, 300);
  };
  const go = async command => { const pending = h.send(command); await h.tick(3000); return pending; };
  h.browser.tabs.goBack = step('back', 'https://other.test/cached');
  h.browser.tabs.goForward = step('forward', 'https://example.com/');
  const result = await go({ action: 'goBack', tabId: agent });
  assert.equal(result.code, 'domain_not_allowed');
  assert.equal(result.state.url, 'https://other.test/cached');
  assert.deepEqual(steps, ['back', 'forward']);
  assert.equal(h.tabs[agent].url, 'https://example.com/');
  assert.equal((await h.send({ action: 'getPageInfo', tabId: agent })).warning, undefined, 'reported once');
  // An allowed step stays.
  h.browser.tabs.goBack = step('back', 'https://docs.example.com/');
  assert.equal((await go({ action: 'goBack', tabId: agent })).ok, true);
  assert.deepEqual(steps, ['back', 'forward', 'back']);
  assert.equal(h.tabs[agent].url, 'https://docs.example.com/');
}

async function testWithoutListsAHistoryStepDoesNotWait() {
  // No lists: a step that leaves the URL as it was (no entry to go to) returns without the 2 s wait.
  const h = await limited({ ...DOMAINS, allowedDomains: [], deniedDomains: [] });
  const agent = (await h.send({ action: 'newTab', url: 'https://example.com/' })).tabId;
  let steps = 0;
  h.browser.tabs.goBack = async () => { steps += 1; };
  const pending = h.send({ action: 'goBack', tabId: agent });
  let settled = false;
  pending.then(() => { settled = true; });
  await h.tick(100);
  assert.equal(settled, true, 'answered before the history-step wait');
  assert.equal((await pending).ok, true);
  assert.equal(steps, 1);
}

async function testAReadKeepsItsResultWhenALoadIsCancelledMeanwhile() {
  const h = await limited();
  const agent = (await h.send({ action: 'newTab', url: 'https://example.com/' })).tabId;
  h.browser.tabs.sendMessage = (original => async (id, msg) => {
    if (msg.action === 'getSnapshot') h.request(id, 'https://other.test/bounce');
    return msg.action === 'getSnapshot' ? { snapshot: '- heading "Shop"' } : original(id, msg);
  })(h.browser.tabs.sendMessage);
  const result = await h.send({ action: 'getSnapshot', tabId: agent });
  assert.equal(result.error, undefined);
  assert.equal(result.snapshot, '- heading "Shop"');
  assert.equal(result.warning.code, 'domain_not_allowed');
  assert.equal(result.warning.state.url, 'https://other.test/bounce');
}

async function testAHandedOverTabIsLimitedUntilTheUserTakesItBack() {
  const h = await limited();
  const who = { ownerId: 'owner', sessionId: 'session', clientName: 'Client' };
  await h.send({ action: 'openHandoffSession', ...who });
  const pending = h.send({ action: 'requestTab', ...who, tabId: 1, reason: 'Compare prices' });
  await h.tick(0);
  const [prompt] = (await h.popup({ action: 'handoffs' })).requests;
  await h.popup({ action: 'handoffDecision', id: prompt.id, decision: 'approve' });
  assert.equal((await pending).ok, true);
  assert.deepEqual(h.request(1, 'https://other.test/'), { cancel: true });
  await h.popup({ action: 'takeBackHandoff', tabId: 1 });
  assert.deepEqual(h.request(1, 'https://other.test/'), {}, 'the user\'s again');
}

async function testTheOptionsDeniedDomainsApplyWithoutABridge() {
  // Read from storage when the background page starts: no bridge has sent anything.
  const h = await limited(null, { deniedDomains: ['bank.example.com', 5] });
  assert.equal(h.listeners.size, 1, 'the blocking listener is on before a bridge connects');
  const agent = (await h.send({ action: 'newTab', url: 'https://example.com/' })).tabId;
  assert.deepEqual(h.request(agent, 'https://login.bank.example.com/'), { cancel: true });
  assert.deepEqual(h.request(agent, 'https://other.test/'), {});
  assert.deepEqual(h.request(1, 'https://bank.example.com/'), {}, 'the user\'s tab loads freely');
  const refused = await h.send({ action: 'newTab', url: 'https://bank.example.com/' });
  assert.equal(refused.code, 'domain_not_allowed');
  assert.deepEqual(refused.state.deniedDomains, ['bank.example.com']);
  assert.match(refused.hint, /Kitsune's options, or KITSUNE_ALLOWED_DOMAINS, KITSUNE_DENIED_DOMAINS/);
  const options = { id: h.browser.runtime.id, url: h.browser.runtime.getURL('options/options.html') };
  assert.equal(await h.popup({ action: 'bridgeNavigationDomains' }, options), null, 'no bridge has sent its lists');

  // The bridge gets the list when it connects, and its own lists apply besides it.
  h.browser.runtime.getManifest = () => ({ version: '0.0.0' });
  h.toBridge.length = 0;  // the harness's socket counts as open from the start
  await vm.runInContext('ws.onopen()', h.context);
  assert.deepEqual(h.toBridge.filter(m => m.type === 'deniedDomains'), [{ type: 'deniedDomains', domains: ['bank.example.com'] }]);
  await h.bridgeSends({ ...DOMAINS, deniedDomains: ['mail.example.com'] });
  assert.deepEqual(h.request(agent, 'https://bank.example.com/'), { cancel: true }, 'inside the allowed list, denied by the options');
  assert.deepEqual(h.request(agent, 'https://mail.example.com/'), { cancel: true });
  assert.deepEqual(h.request(agent, 'https://other.test/'), { cancel: true }, 'the bridge\'s allowed list stays');
  const blocked = await h.send({ action: 'newTab', url: 'https://bank.example.com/' });
  assert.deepEqual(blocked.state, { url: 'https://bank.example.com/', allowedDomains: ['example.com'],
    deniedDomains: ['mail.example.com', 'bank.example.com'] });
  // The options page shows the bridge's lists, apart from its own; no other page or tab reads them.
  assert.deepEqual(await h.popup({ action: 'bridgeNavigationDomains' }, options),
    { allowedDomains: ['example.com'], deniedDomains: ['mail.example.com'] });
  assert.equal(await h.popup({ action: 'bridgeNavigationDomains' }), undefined);
  assert.equal(await h.popup({ action: 'bridgeNavigationDomains' }, { ...options, id: 'other-extension' }), undefined);

  // The user's change applies at once and reaches the bridge; a removed entry is lifted.
  await h.userSaves(['shop.example.com']);
  assert.deepEqual(h.toBridge.at(-1), { type: 'deniedDomains', domains: ['shop.example.com'] });
  assert.deepEqual(h.request(agent, 'https://bank.example.com/'), {}, 'lifted without a bridge message');
  assert.deepEqual(h.request(agent, 'https://shop.example.com/'), { cancel: true });
  assert.deepEqual(h.request(agent, 'https://mail.example.com/'), { cancel: true }, 'the bridge\'s entry stays');
  // The bridge's lists changing keeps the options' entry; with no list left, no listener.
  await h.bridgeSends({ type: 'navigationDomains', allowedDomains: [], deniedDomains: [] });
  assert.deepEqual(h.request(agent, 'https://shop.example.com/'), { cancel: true });
  assert.deepEqual(h.request(agent, 'https://mail.example.com/'), {});
  await h.userSaves([]);
  assert.deepEqual(h.toBridge.at(-1), { type: 'deniedDomains', domains: [] });
  assert.equal(h.listeners.size, 0);
}

// The options page (extension/options/options.js) with the stored list and the lists the background page answers.
function optionsPage(stored, bridge) {
  const elements = {};
  const element = id => (elements[id] ??= { id, textContent: '', value: '', children: [], listeners: {},
    addEventListener(type, fn) { this.listeners[type] = fn; }, replaceChildren() {}, append() {} });
  const event = () => ({ addListener() {} });
  const browser = {
    // Arrays the page made belong to its realm: copy them for deepEqual.
    storage: { local: { get: async () => ({ ...stored }),
      set: async value => { Object.assign(stored, JSON.parse(JSON.stringify(value))); } } },
    permissions: { contains: async () => false, onAdded: event(), onRemoved: event() },
    runtime: { sendMessage: async message => (message.action === 'bridgeNavigationDomains' ? bridge : undefined) },
  };
  const context = vm.createContext({ browser, document: { getElementById: element,
    createElement: () => ({ append() {}, addEventListener() {} }) } });
  vm.runInContext(fs.readFileSync('extension/background/tool-approvals.js', 'utf8'), context);
  vm.runInContext(fs.readFileSync('extension/options/options.js', 'utf8'), context);
  return elements;
}

async function testTheOptionsPageSavesOnlyValidDomains() {
  const flush = () => new Promise(resolve => setImmediate(resolve));
  const stored = { deniedDomains: ['bank.example'] };
  const page = optionsPage(stored, { allowedDomains: ['shop.example'], deniedDomains: [] });
  await flush();
  const box = page['denied-domains'], status = page['denied-domains-saved'];
  assert.equal(box.value, 'bank.example');
  assert.match(page['bridge-domains'].textContent,
    /KITSUNE_ALLOWED_DOMAINS, KITSUNE_DENIED_DOMAINS.*not changed here\. Allowed: shop\.example\. Denied: none\.$/);
  // The bridge's rules for the environment lists: case, a leading *., dots and repeats go; commas separate too.
  box.value = ' Bank.Example \n*.mail.example.,10.0.0.1\n\nbank.example';
  await page['denied-domains-save'].listeners.click();
  assert.deepEqual(stored.deniedDomains, ['bank.example', 'mail.example', '10.0.0.1']);
  assert.equal(box.value, 'bank.example\nmail.example\n10.0.0.1');
  assert.equal(status.textContent, 'Saved.');
  // Invalid entries are named and nothing is saved.
  box.value = 'ok.example\nhttps://x.test/\nfoo bar';
  await page['denied-domains-save'].listeners.click();
  assert.deepEqual(stored.deniedDomains, ['bank.example', 'mail.example', '10.0.0.1']);
  assert.equal(status.textContent, 'Not saved: https://x.test/, foo bar are not domains (write example.com; subdomains match too).');
  assert.equal(box.value, 'ok.example\nhttps://x.test/\nfoo bar', 'the text stays for the user to correct');
  box.value = 'bücher.example';
  await page['denied-domains-save'].listeners.click();
  assert.match(status.textContent, /^Not saved: bücher\.example is not a domain /);
  box.value = '';
  await page['denied-domains-save'].listeners.click();
  assert.deepEqual(stored.deniedDomains, []);

  const unconnected = optionsPage({}, null);
  const unlimited = optionsPage({}, { allowedDomains: [], deniedDomains: [] });
  await flush();
  assert.equal(unconnected['denied-domains'].value, '');
  assert.match(unconnected['bridge-domains'].textContent, /once a Kitsune bridge has connected/);
  assert.match(unlimited['bridge-domains'].textContent, /^No other limit is set in the MCP client's environment/);
}

(async () => {
  await testTheOptionsDeniedDomainsApplyWithoutABridge();
  await testTheOptionsPageSavesOnlyValidDomains();
  await testTheListenerFollowsTheLists();
  await testAHandedOverTabIsLimitedUntilTheUserTakesItBack();
  await testExplicitUrlsAreRefusedBeforeTheirTabExists();
  await testAHistoryStepToAnExcludedPageIsUndone();
  await testWithoutListsAHistoryStepDoesNotWait();
  await testAReadKeepsItsResultWhenALoadIsCancelledMeanwhile();
  await testOnlyAgentTabsHttpLoadsOutsideTheListsAreCancelled();
  await testACancelledLoadIsReportedOnceByTheNextCommand();
  console.log('navigation_domains: ok');
})().catch(error => { console.error(error); process.exit(1); });
