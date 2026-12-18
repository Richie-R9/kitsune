// Loaded only by the reduced-permission build. Keep the restriction in the browser
// even if a different bridge connects. The normal extension never loads this file.
'use strict';

const PRIVATE_TAB_COMMANDS = new Set([
  'closeTab', 'navigate', 'getSnapshot', 'getPageText', 'click', 'fill', 'scroll',
  'checkTabWrite', 'describeTarget', 'screenshot', 'waitForText', 'waitForElement',
  'selectOption', 'keypress',
]);
function privateWebUrl(value) {
  try {
    const url = new URL(value);
    return ['http:', 'https:'].includes(url.protocol) && !url.username && !url.password;
  } catch {
    return false;
  }
}

async function privateCommand(command) {
  const denied = { error: 'Requires an inactive tab from this session', code: 'tab_unavailable' };
  const { action, tabId, ownerId } = command;
  if (!validOwnerId(ownerId) || command.userTabsWritable || command.sessionId || command.force) return denied;
  if (action === 'getTabs') {
    const result = await handleCommand(command);
    if (!result.tabs) return result;
    return { ownershipByClient: true, tabs: result.tabs
      .filter(t => t.owned && !t.active && privateWebUrl(t.url))
      .map(({ id, owned, active, title, url }) => ({ id, owned, active, title, url })) };
  }
  if (action === 'toolApproval') return handleCommand(command);
  if (action === 'newTab' || action === 'navigate') {
    if (!privateWebUrl(command.url)) return denied;
    if (action === 'newTab' && tabId == null) {
      return await workspaceEnabled() ? openInWorkspace(command) : handleCommand(command);
    }
  }
  if (!PRIVATE_TAB_COMMANDS.has(action) || !Number.isSafeInteger(tabId) || tabId <= 0) return denied;
  const tab = await browser.tabs.get(tabId).catch(() => null);
  if (!tab || tab.active || !privateWebUrl(tab.url) || !ownsTab(tabId, ownerId)) return denied;
  return handleCommand(command);
}

// Zen omits other workspaces from tabs.query(). Only recover ids already
// tracked as agent-created. Never search for personal tabs by id or URL.
async function privateTabs(ownerId, sessionId, cleanup = false) {
  const tabs = await browser.tabs.query({});
  const seen = new Set(tabs.map(t => t.id));
  const mine = id => cleanup ? agentTabs.has(id) && !handoffs.has(id) : ownsTab(id, ownerId, sessionId);
  const ids = [...agentTabs].filter(id => !seen.has(id) && mine(id));
  const extra = await Promise.all(ids.map(id => browser.tabs.get(id).catch(() => null)));
  return tabs.concat(extra.filter(t => t && !t.active && mine(t.id)));
}

const WORKSPACE_PATH = 'kitsune-workspace.html';
async function workspaceEnabled() {
  return (await browser.storage.local.get('workspaceRouting')).workspaceRouting === true;
}

async function openInWorkspace(command) {
  // Zen applies the user's exact routing rule to a fixed local extension page.
  // Load the requested URL only once, after ownership and activity checks.
  const refused = refusedNavigation([command.url]);
  if (refused) return refused;
  const url = browser.runtime.getURL(WORKSPACE_PATH);
  const created = await handleCommand({ action: 'newTab', ownerId: command.ownerId, url,
    wait: true, timeout: 5000, includeSnapshot: false });
  if (!created.tabId || created.error) return created;
  const tabId = created.tabId;
  const tab = await browser.tabs.get(tabId).catch(() => null);
  if (!tab || tab.active || tab.url !== url || !ownsTab(tabId, command.ownerId)) {
    return { error: 'Workspace launcher unavailable. Check Zen routing.', code: 'workspace_unavailable' };
  }
  const result = await handleCommand({ ...command, action: 'navigate', tabId });
  return { ...result, tabId };
}

browser.storage.onChanged.addListener((changes, area) => {
  if (area === 'local' && changes.workspaceRouting && ws?.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify({ type: 'workspaceRouting', enabled: changes.workspaceRouting.newValue === true }));
  }
});
