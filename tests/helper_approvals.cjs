// #764: site helper approvals in the background page. A helper file is approved for its exact content
// (a SHA-256 the MCP server sends); the decisions are kept in storage.local, and the popup lists the
// files that wait for one.
// Run with: node tests/helper_approvals.cjs (no browser or npm dependencies).
const assert = require('node:assert/strict');
const vm = require('node:vm');
const { harness } = require('./shared_browser.cjs');

const PATH = '/home/ada/.kitsune/helpers/shop.example.py';
const ONE = 'a'.repeat(64), TWO = 'b'.repeat(64);
const copy = value => JSON.parse(JSON.stringify(value));

// stored: what storage.local holds, shared by the background pages of one browser profile.
function extension(stored = {}) {
  const h = harness({ storage: { local: {
    get: async key => copy(key in stored ? { [key]: stored[key] } : {}),
    set: async values => { Object.assign(stored, copy(values)); },
  } } });
  h.badge = null;
  h.browser.browserAction = { setBadgeText: ({ text }) => { h.badge = text; } };
  h.ask = (sha256, extra = {}) => h.send({ action: 'helperApproval', domain: 'shop.example', path: PATH, sha256,
    size: 120, modified: 1780000000000, ...extra });
  h.pending = () => h.popup({ action: 'helperApprovals' });
  h.decide = (sha256, decision, path = PATH) => h.popup({ action: 'helperDecision', path, sha256, decision });
  // The bridge connection, and what the extension sent over it.
  h.reported = [];
  h.context.report = message => {
    const sent = JSON.parse(message);
    if (sent.type === 'helperDecision') h.reported.push(sent);  // other settings report themselves too
  };
  h.connect = () => vm.runInContext('ws = { readyState: WebSocket.OPEN, send: report, close() {} }', h.context);
  h.stored = stored;
  return h;
}

async function testANewOrChangedFileWaitsForTheUsersDecision() {
  const h = extension();
  h.connect();
  assert.deepEqual(await h.ask(ONE), { ok: true, decision: 'pending' });
  assert.deepEqual(await h.pending(), [{ domain: 'shop.example', path: PATH, sha256: ONE, size: 120, notes: null,
    modified: 1780000000000 }]);
  assert.equal(h.badge, '1');
  assert.deepEqual(await h.ask(ONE), { ok: true, decision: 'pending' }, 'asking again approves nothing');
  assert.equal((await h.pending()).length, 1);
  // A decision is about the content the popup showed.
  assert.deepEqual(await h.decide(TWO, 'approve'), { ok: false });
  assert.deepEqual(await h.decide(ONE, 'yes'), { ok: false });
  assert.deepEqual(await h.decide(ONE, 'approve'), { ok: true });
  assert.deepEqual(await h.ask(ONE), { ok: true, decision: 'approved' });
  assert.deepEqual(await h.pending(), []);
  assert.equal(h.badge, '');
  assert.deepEqual(await h.decide(ONE, 'decline'), { ok: false }, 'a decided file is not decided again');
  // Other content at the same path, here with a notes file of no bytes: the approval was not for it.
  assert.deepEqual(await h.ask(TWO, { size: 121, notes: 0 }), { ok: true, decision: 'pending' });
  assert.deepEqual((await h.pending()).map(record => [record.sha256, record.size, record.notes]), [[TWO, 121, 0]]);
  assert.deepEqual(await h.ask(ONE), { ok: true, decision: 'pending' }, 'the earlier content waits again too');
  // Declined: not listed again until the file changes.
  assert.deepEqual(await h.decide(ONE, 'decline'), { ok: true });
  assert.deepEqual(await h.ask(ONE), { ok: true, decision: 'declined' });
  assert.deepEqual(await h.pending(), []);
  assert.equal(h.badge, '');
  assert.deepEqual(await h.ask(TWO), { ok: true, decision: 'pending' });
  assert.equal((await h.pending()).length, 1);
  // The bridge is told each decision, for its audit log.
  assert.deepEqual(h.reported, [
    { type: 'helperDecision', domain: 'shop.example', path: PATH, sha256: ONE, decision: 'approved' },
    { type: 'helperDecision', domain: 'shop.example', path: PATH, sha256: ONE, decision: 'declined' }]);
  assert.equal((await h.ask(undefined)).code, 'invalid_argument');
  assert.equal((await h.send({ action: 'helperApproval', domain: 'shop.example', sha256: ONE })).code, 'invalid_argument');
}

async function testDecisionsAreKeptInStorageLocal() {
  const first = extension();
  await first.ask(ONE);
  await first.ask(TWO, { path: '/home/ada/.kitsune/helpers/docs.example.py', domain: 'docs.example' });
  await first.decide(ONE, 'approve');
  assert.deepEqual(Object.keys(first.stored), ['helperApprovals']);
  // The browser restarts: the approval holds, and the other file still waits.
  const second = extension(first.stored);
  await second.tick(0);
  assert.equal(second.badge, '1', 'the badge counts waiting helpers when the browser starts');
  assert.deepEqual(await second.ask(ONE), { ok: true, decision: 'approved' });
  assert.deepEqual((await second.pending()).map(record => record.domain), ['docs.example']);
  // A profile that never approved it: pending.
  assert.deepEqual(await extension().ask(ONE), { ok: true, decision: 'pending' });
}

async function testADecisionMadeWithoutTheBridgeIsReportedWhenItConnects() {
  const h = extension();
  vm.runInContext('ws = null', h.context);
  await h.ask(ONE);
  assert.deepEqual(await h.decide(ONE, 'approve'), { ok: true });
  assert.equal(h.stored.helperApprovals[0].reported, false);
  assert.deepEqual(await h.ask(ONE), { ok: true, decision: 'approved' });
  h.connect();
  await vm.runInContext('reportHelperDecisions()', h.context);
  assert.deepEqual(h.reported, [
    { type: 'helperDecision', domain: 'shop.example', path: PATH, sha256: ONE, decision: 'approved' }]);
  await vm.runInContext('reportHelperDecisions()', h.context);
  assert.equal(h.reported.length, 1, 'once');
  assert.ok(!('reported' in h.stored.helperApprovals[0]));
}

async function testOnlyThePopupDecides() {
  const h = extension();
  await h.ask(ONE);
  // A content script, or another extension, sends the popup's message.
  for (const sender of [{ id: 'kitsune-test', tab: { id: 1 }, url: 'https://shop.example/' },
    { id: 'other-extension', url: 'moz-extension://kitsune-test/popup/popup.html' }]) {
    await h.popup({ action: 'helperDecision', path: PATH, sha256: ONE, decision: 'approve' }, sender);
  }
  assert.deepEqual(await h.ask(ONE), { ok: true, decision: 'pending' });
}

async function testTheRecordsAreBounded() {
  const h = extension();
  for (let index = 0; index <= 200; index += 1) await h.ask(ONE, { path: `/helpers/site${index}.example.py` });
  assert.equal(h.stored.helperApprovals.length, 200);
  assert.equal(h.stored.helperApprovals[0].path, '/helpers/site1.example.py', 'the oldest record went');
}

(async () => {
  await testANewOrChangedFileWaitsForTheUsersDecision();
  await testDecisionsAreKeptInStorageLocal();
  await testADecisionMadeWithoutTheBridgeIsReportedWhenItConnects();
  await testOnlyThePopupDecides();
  await testTheRecordsAreBounded();
  console.log('helper_approvals: ok');
})().catch(error => {
  console.error(error);
  process.exit(1);
});
