<!-- devloop: 0.242.0 508737215 -->
# Environment

## Running it locally

Needs Python 3.14, Node with npm (Biome only), uv and, on the Mac, Swift. The
tool itself has no third-party packages at runtime.

### Once after cloning

    uv sync
    npm ci
    uv run playwright install chromium

`uv sync` puts the development tools into `.venv`, `npm ci` puts Biome into
`node_modules`.

### With a stand-in for Reminders (for development and trying)

    mkdir -p /tmp/haushalt-trial
    python3 -m haushalt serve --stand-in /tmp/haushalt-trial --port 8799

One process, which keeps its terminal window; Ctrl-C ends it. The page is at
`http://127.0.0.1:8799/`. Data, copy (`icloud/`) and the stand-in
(`reminders.json`) all lie in the folder given. A reminder is ticked "on the
iPhone" by setting `"completed": true` and `"completed_on": "YYYY-MM-DD"` on it
in `reminders.json`; `"access": "denied"` there plays missing access. The run
takes that over within 5 minutes, or at once after any change on the page.

### For real

`python3 -m haushalt install` compiles `helper/reminders.swift` into
`~/Library/Application Support/Haushalt/`, asks for access to Reminders, writes
`~/Library/LaunchAgents/de.haushalt-tool.daemon.plist`, loads it and puts
`Haushalt.webloc` on the Desktop. It touches the user's real data and Reminders,
so no agent run does this. One process under launchd, port 8737, log in
`~/Library/Logs/Haushalt.log`. With the port taken it goes on reminding and
tries the port again. A file `lock` beside the data keeps a second process from
running over the same data (the stand-in folder has its own), and
`last-copy.sha256` notes which iCloud copy the program wrote itself. `python3 -m haushalt uninstall` ends it and keeps
the data.

After a pull run the install command again: it rebuilds the helper and restarts
the process.

### Tests

    uv run pytest tests/unit
    uv run pytest tests/integration
    uv run pytest tests/e2e -x

The end-to-end tests start their own server on a free port with the stand-in.
`tests/integration/test_helper.py` compiles the helper on a Mac; its test against
real Apple Reminders runs only with `HAUSHALT_REAL_REMINDERS=1` and only when the
user asks for it. No run costs money.

## Installed outside the project

- `uv run playwright install chromium` — the test browser, in `~/Library/Caches/ms-playwright`

## Language

language: German
language-recorded: 2026-12-28
