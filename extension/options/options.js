// The only place Kitsune asks for its optional history/bookmarks permissions (#140). The browser
// shows its permission prompt only for a request made during a user gesture, so
// permissions.request runs directly in the click handler; agents can never trigger it.
const backgroundOnly = browser.runtime?.id === 'background@kitsune.local';
if (backgroundOnly) {
  document.getElementById('history-settings').hidden = true;
  const workspace = document.getElementById('workspace-routing');
  document.getElementById('workspace-settings').hidden = false;
  document.getElementById('workspace-url').textContent = browser.runtime.getURL('kitsune-workspace.html');
  browser.storage.local.get('workspaceRouting').then(values => {
    workspace.checked = values.workspaceRouting === true;
    workspace.disabled = false;
  });
  workspace.addEventListener('change', async () => {
    workspace.disabled = true;
    try {
      await browser.storage.local.set({ workspaceRouting: workspace.checked });
    } catch {
      workspace.checked = !workspace.checked;
      document.getElementById('workspace-error').textContent = 'Could not save routing.';
    } finally {
      workspace.disabled = false;
    }
  });
  document.querySelector('h2 + p').textContent =
    'Background tabs only. Check a tool to require approval in the Kitsune toolbar popup.';
}
const HISTORY_PERMISSIONS = { permissions: ['history', 'bookmarks'] };
const grantButton = document.getElementById('grant');
const revokeButton = document.getElementById('revoke');
const errorLine = document.getElementById('error');

async function showPermissions() {
  if (backgroundOnly) return;
  const granted = {};
  for (const permission of HISTORY_PERMISSIONS.permissions) {
    granted[permission] = await browser.permissions.contains({ permissions: [permission] });
    document.getElementById(`${permission}-status`).textContent = granted[permission] ? 'allowed' : 'not allowed';
  }
  grantButton.disabled = Object.values(granted).every(Boolean);
  revokeButton.disabled = !Object.values(granted).some(Boolean);
}

function showError(e) {
  errorLine.hidden = false;
  errorLine.textContent = `Could not change the permission: ${e.message}`;
}

grantButton.addEventListener('click', () => {
  errorLine.hidden = true;
  browser.permissions.request(HISTORY_PERMISSIONS).then(showPermissions, showError);
});

revokeButton.addEventListener('click', () => {
  errorLine.hidden = true;
  browser.permissions.remove(HISTORY_PERMISSIONS).then(showPermissions, showError);
});

// Per-tool approvals (#525): the checked tools wait for the user; background.js sends the list to the
// bridge whenever it changes. Tool names and groups come from tool-approvals.js.
const approvalRoot = document.getElementById('approval-tools');
const savedLine = document.getElementById('approval-saved');

async function saveApprovals(tools) {
  await browser.storage.local.set({ [APPROVAL_TOOLS_KEY]: tools });
  savedLine.textContent = 'Saved.';
  await showApprovals();
}

async function showApprovals() {
  const selected = new Set(await approvalTools());
  approvalRoot.replaceChildren();
  const groups = backgroundOnly ? { background: [
    'browser_tabs', 'browser_navigate', 'browser_snapshot', 'browser_page_text',
    'browser_click', 'browser_type', 'browser_scroll', 'browser_close',
    'browser_wait_for', 'browser_press_key', 'browser_select_option', 'browser_take_screenshot',
  ] } : KITSUNE_TOOL_GROUPS;
  for (const [group, names] of Object.entries(groups)) {
    const fieldset = document.createElement('fieldset');
    const legend = document.createElement('legend');
    legend.textContent = group;
    fieldset.append(legend);
    for (const name of names) {
      const label = document.createElement('label');
      const box = document.createElement('input');
      box.type = 'checkbox';
      box.checked = selected.has(name);
      box.addEventListener('change', async () => {
        const tools = new Set(await approvalTools());
        if (box.checked) tools.add(name); else tools.delete(name);
        await saveApprovals([...tools].sort());
      });
      label.append(box, ` ${name}`);
      fieldset.append(label);
    }
    approvalRoot.append(fieldset);
  }
}

document.getElementById('approval-defaults').addEventListener('click', () => saveApprovals([...DEFAULT_APPROVAL_TOOLS]));
document.getElementById('approval-none').addEventListener('click', () => saveApprovals([]));
showApprovals();

// Also reflect changes made in about:addons → Kitsune → Permissions.
browser.permissions.onAdded.addListener(showPermissions);
browser.permissions.onRemoved.addListener(showPermissions);
showPermissions();

// Denied domains (#763): the sites agent tabs never load. background.js reads DENIED_DOMAINS_KEY
// when it starts and when it changes, enforces the list and sends it to the bridge. Entries follow
// the bridge's rules for KITSUNE_DENIED_DOMAINS (_history_domains in src/kitsune/bridge.py).
const DENIED_DOMAINS_KEY = 'deniedDomains';
const DOMAIN_PATTERN = /^[a-z0-9-]+(?:\.[a-z0-9-]+)*$/;
const deniedBox = document.getElementById('denied-domains');
const deniedSaved = document.getElementById('denied-domains-saved');
const bridgeDomains = document.getElementById('bridge-domains');

function parseDomains(text) {
  const domains = [], invalid = [];
  for (const entry of text.split(/[\n,]/).map(entry => entry.trim())) {
    const domain = entry.toLowerCase().replace(/^\*\./, '').replace(/^\.+|\.+$/g, '');
    if (!domain) continue;
    if (!DOMAIN_PATTERN.test(domain)) invalid.push(entry);
    else if (!domains.includes(domain)) domains.push(domain);
  }
  return { domains, invalid };
}

async function showDeniedDomains() {
  const stored = await browser.storage.local.get(DENIED_DOMAINS_KEY).catch(() => ({}));
  deniedBox.value = (Array.isArray(stored[DENIED_DOMAINS_KEY]) ? stored[DENIED_DOMAINS_KEY] : []).join('\n');
  // The bridge's lists cannot be changed here; they are shown so every limit in force is visible.
  const bridge = await browser.runtime?.sendMessage?.({ action: 'bridgeNavigationDomains' }).catch(() => null);
  const environment = 'the MCP client\'s environment (KITSUNE_ALLOWED_DOMAINS, KITSUNE_DENIED_DOMAINS)';
  bridgeDomains.textContent = !bridge
    ? `Limits from ${environment} show here once a Kitsune bridge has connected.`
    : !bridge.allowedDomains.length && !bridge.deniedDomains.length ? `No other limit is set in ${environment}.`
      : `Also in force, from ${environment} or tightened by an agent, and not changed here. ` +
        `Allowed: ${bridge.allowedDomains.join(', ') || 'all sites'}. Denied: ${bridge.deniedDomains.join(', ') || 'none'}.`;
}

document.getElementById('denied-domains-save').addEventListener('click', async () => {
  const { domains, invalid } = parseDomains(deniedBox.value);
  if (invalid.length) {
    deniedSaved.textContent = `Not saved: ${invalid.join(', ')} ${invalid.length > 1 ? 'are not domains' : 'is not a domain'} ` +
      '(write example.com; subdomains match too).';
    return;
  }
  await browser.storage.local.set({ [DENIED_DOMAINS_KEY]: domains });
  deniedSaved.textContent = 'Saved.';
  await showDeniedDomains();
});
showDeniedDomains();

// Agent tab groups (#742): background.js reads GROUP_AGENT_TABS_KEY (absent: on) when a tab
// becomes the agent's. Zen and browsers without tab groups never group, so the box is off there.
const GROUP_AGENT_TABS_KEY = 'groupAgentTabs';
const groupBox = document.getElementById('group-agent-tabs');
const groupHint = document.getElementById('group-agent-tabs-hint');

async function showGrouping() {
  const info = await browser.runtime?.getBrowserInfo?.().catch(() => null);
  const unavailable = info?.zen
    ? 'Off in Zen: collapsing a group there hides no tab, and a tab added to a group in another space cannot be selected.'
    : typeof browser.tabs?.group !== 'function' ? 'This browser has no tab groups.' : null;
  const stored = await browser.storage.local.get(GROUP_AGENT_TABS_KEY).catch(() => ({}));
  groupBox.checked = !unavailable && stored[GROUP_AGENT_TABS_KEY] !== false;
  groupBox.disabled = !!unavailable;
  groupHint.hidden = !unavailable;
  groupHint.textContent = unavailable || '';
}

groupBox.addEventListener('change', () => {
  browser.storage.local.set({ [GROUP_AGENT_TABS_KEY]: groupBox.checked }).catch(() => {});
});
showGrouping();
