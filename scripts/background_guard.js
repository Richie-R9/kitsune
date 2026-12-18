// Loaded only by the reduced-permission build. Keep the restriction in the browser
// even if a different bridge connects. The normal extension never loads this file.
'use strict';

const PRIVATE_TAB_COMMANDS = new Set([
  'closeTab', 'navigate', 'getSnapshot', 'getPageText', 'click', 'fill', 'scroll',
  'checkTabWrite', 'describeTarget',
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
    if (action === 'newTab' && tabId == null) return handleCommand(command);
  }
  if (!PRIVATE_TAB_COMMANDS.has(action) || !Number.isSafeInteger(tabId) || tabId <= 0) return denied;
  const tab = await browser.tabs.get(tabId).catch(() => null);
  if (!tab || tab.active || !privateWebUrl(tab.url) || !ownsTab(tabId, ownerId)) return denied;
  return handleCommand(command);
}
