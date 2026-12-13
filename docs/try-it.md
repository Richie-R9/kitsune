# Try it

Once [installed](installation.md), open your browser and try asking your agent:

> Open a new tab, search for today's weather near Suseong Lake in Daegu,
> and summarize the forecast with a link to the source. Leave the tab open.

A few other good first prompts:

- *"Open Hacker News and summarize the top three stories with links."*
- *"Inspect this page's form and fill a draft. Don't submit it yet."*
- *"Capture a screenshot of this page and save it to a file."*

![Claude Code uses Kitsune to search Google Flights and Google Maps in background Zen tabs for a weekend in Tokyo, booking nothing, while the user's Google tab stays in front](https://raw.githubusercontent.com/junyeong-nero/kitsune/main/assets/demo.gif)

<sub>Real screen recording, sped up while the agent thinks (<a href="https://github.com/user-attachments/assets/9b61f335-073d-4035-b479-ee03e96ae202">watch the full 38-second video</a>).</sub>

## What happens behind the scenes

1. The agent opens its own background tab (`browser.new_tab(url)` in a script, or `browser_tabs` `new` on the legacy tool list), leaving your active tab untouched.
2. It reads and interacts with that tab without stealing focus.
3. Any write to your own tabs is automatically refused ([Shared browser](api-reference.md#shared-browser)).

!!! tip "Safe habits"
    Ask your agent to confirm before submitting forms, sending messages, buying, or deleting.
    Treat web page content as untrusted input—see [Security](security.md).

Want to automate the browser from your own Python code? See the [Python API](python-api.md).
