# Supported browsers

Kitsune pairs a Firefox add-on with a local MCP server, so it runs on any desktop browser built on
**Gecko 142 or later** across macOS, Linux, and [Windows](windows.md). Chromium and WebKit
browsers cannot run it.

!!! tip "Check your browser's Gecko version"
    Open `about:support` and look for `rv:` inside **User Agent** (e.g., `rv:159.0`).
    If it is **142 or higher**, the [signed `.xpi`](installation.md) will install.

*Gecko versions listed below are as of November 2026.*

## Tested

These browsers run the automated real-browser test suite.

| Browser | Notes |
| --- | --- |
| **Firefox 142+** | Release channel. Full feature support, including agent tab groups. |
| **[Zen](https://zen-browser.app/) 1.23+** | `1.24b` is based on Firefox 159. Agent tabs are not [grouped](your-tabs.md#agent-tab-groups): Zen's collapsed groups don't hide tabs, and grouping a tab in another space prevents selecting it ([zen-browser/desktop#16518](https://github.com/zen-browser/desktop/issues/16518)). |
| **[LibreWolf](https://librewolf.net/)** | Tracks Firefox releases. Resist Fingerprinting is enabled by default. |

## Should work (untested)

These use Gecko 142+, though they are not part of the automated test suite. Please
[open an issue](https://github.com/junyeong-nero/kitsune/issues) if you hit a problem.

| Browser | Gecko base | Notes |
| --- | --- | --- |
| Firefox Beta, Developer Edition, Nightly | Newer than release | |
| Firefox ESR 153 | 153 | ESR 140 is too old |
| [Floorp](https://floorp.app/) | Firefox 159 (12.21+) | |
| [Waterfox](https://www.waterfox.net/) 6.7+ | ESR 153 | |
| [Mullvad Browser](https://mullvad.net/browser) 16.0+ | ESR 153 | Every window is private—enable **Run in Private Windows** for Kitsune in `about:addons` |

## Not supported

| Browser | Reason |
| --- | --- |
| **Tor Browser** | Routes `localhost` through Tor, blocking access to the local bridge; extra add-ons also weaken anonymity. |
| **Firefox ESR 140** and older forks (e.g., Tor Browser 15, Mullvad Browser 15) | Gecko is older than 142. |
| **Chromium browsers** (Chrome, Edge, Brave, Vivaldi, Opera, Arc, Dia, Comet, ChatGPT Atlas, etc.) | Kitsune is a Firefox add-on. See [Does it work with Chrome?](faq.md#does-it-work-with-chrome). |
| **Safari** and WebKit browsers | Not a Firefox add-on host. |
| **WebKit browsers with Firefox add-on layers** ([Orion](https://kagi.com/orion/), [Aster](https://aster.aryan.am/)) | Untested. Kitsune relies on Gecko-specific APIs: `tabs.captureTab` for background screenshots and Xray wrappers (`wrappedJSObject`, `exportFunction`) in content scripts. |
| **Pale Moon, Basilisk** | Goanna/UXP engine; lacks modern WebExtensions support. |
| **Mobile browsers** (Firefox for Android / iOS) | The MCP server and bridge run on a desktop OS. |
