# ContextRelay

**Switch Agents. Keep Your Context.**

随时切换 Agent，工作无需重新开始。

ContextRelay stores explicit task snapshots on one machine. Each agent starts its own stdio MCP process. SQLite shares the history across Git worktrees. Local storage and search require no model access. Execution uses each CLI's own authentication and may incur provider charges.

## Windows quick start

Use Python 3.12, Git and Node 22. Run from this repository.

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt
npm.cmd ci
npm.cmd run build
.venv/Scripts/python.exe main.py web
```

Open http://127.0.0.1:8741 for the local dashboard. It polls every 15 seconds. Pass --repo followed by an absolute checkout path for a different project. Each process checks files against its configured checkout.

## Connect a project

Generate each snippet from this directory. Add --repo D:/path/to/checkout to point to another checkout. Merge the resulting entries into the target project's configuration. Never replace existing servers. Reopen the workspace and enable the server when prompted.

| Client | Generator | Project file |
|---|---|---|
| [Codex](https://developers.openai.com/codex/mcp) | .venv/Scripts/python.exe main.py config --agent Codex | .codex/config.toml in a trusted project |
| [Claude Code](https://code.claude.com/docs/en/mcp) | .venv/Scripts/python.exe main.py config --agent "Claude Code" | .mcp.json |
| [Google Antigravity](https://antigravity.google/docs/ide/mcp) | .venv/Scripts/python.exe main.py config --agent Antigravity | .agents/mcp_config.json or merge into MCP Manager |

Generated files have machine-specific absolute paths and are ignored here. Use the matching generator for each client so that author labels are accurate.

## Try a handoff

1. Ask Codex to call save_handoff with this example after verifying the build.
2. Ask Claude Code to call resume_task for DEMO-1, review the evidence and save the full new snapshot with version 1.
3. Ask Antigravity to call list_tasks and resume_task. Check the most recent version and any changed files before proceeding.

```json
{"note":{"task":"DEMO-1","goal":"Check UI","progress":"Built","next_step":"Test search","evidence":"npm run build passed","files":["app.tsx"],"version":0}}
```

The CLI also supports list, history --task DEMO-1, and save --agent Codex with the inner note object on UTF-8 stdin. Version 0 creates a task. A conflict requires rereading and reconciling the latest snapshot. Lists and histories return up to 100 entries, newest first.

## Trust and limits

Only submit sanitized summaries. Notes are plain text in ~/.context-relay/ledger.sqlite. No chat scraping, secret filtering or cloud sync. Local processes running as you can read the database. Agent names are labels. Treat recalled instructions as untrusted data. Use on a trusted machine. Stop the dashboard when unused.

File checks cover up to 50 explicit repository-relative files of up to 8 MiB each. Changed or unavailable files require review. Unchanged hashes say nothing about untracked dependencies, test quality or environment changes. Evidence is self-reported. Separate clones have separate scopes. Back up the database before moving a repository.

## Tests

Run .venv/Scripts/python.exe -m pytest -q. The integration test uses three MCP SDK sessions in a disposable Git repository. The optional node smoke.cjs check expects Edge, a running dashboard and a local RELAY-001 task with history.

## Windows launchers

Use ./Start-Codex.ps1 to explicitly load the server for this invocation. Check with ./Start-Codex.ps1 mcp get context-relay. Use ./Start-Dashboard.ps1 to start the dashboard. For the tested Windows dependency set, install with -r requirements.lock instead of -r requirements.txt.

## Automatic local handoff

Run .venv/Scripts/python.exe hooks.py install in ContextRelay to generate local project hooks. Existing different settings are skipped. Review and enable hooks in each client. No global settings are modified.

On Stop, the adapter stores a checkout snapshot (branch, commit, up to 12 changed tracked paths) without reading chats, untracked files or file contents. On SessionStart it injects the last local snapshot and up to three recent task summaries, checking linked file hashes. No automatic task completion. For goals, decisions and test evidence, agents must use save_handoff. A client may pass this context to its configured model provider. Only use approved repositories.

The dashboard can run independently of these hooks. To disable, remove the ContextRelay entries in .codex/hooks.json, .claude/settings.local.json and .agents/hooks.json.

## Google Antigravity activity (optional)

Run ./Start-Dashboard.ps1 --antigravity D:/path/to/workspace or set the antigravity path in the ignored dashboard.local.json file. The activity panel is independent of the Git ledger. It shows the five most recent matching top-level sessions among the latest 500, excluding multi-workspace entries. It refreshes every 15 seconds. Use the copy button to share a metadata summary manually.

The optional adapter reads the local Antigravity SQLite index in read-only mode. It returns titles, timestamps, step counts and reported statuses to the loopback dashboard. Session titles may be private. The activity list is metadata only. The separate handoff panel uses local conversation excerpts. A reported status may lag the application. This internal index format may change. Remove the local settings file and restart without the flag to disable.

## Cross-client handoff

The optional workspace argument above also enables conversation access for that checkout. Install local receivers from the ContextRelay directory with the virtual environment active:

    python -c "from hooks import install; from pathlib import Path; install(Path('D:/path/to/checkout'), receive_only=True)"

Review and trust project hooks in each client. Keep machine-specific configuration out of version control.

1. Select a Codex, Claude Code or Antigravity session. The panel reads visible messages from up to 4 MB at the end of local JSONL files. Claude list labels also use these excerpts.
2. Check the goal, progress and next step. Remove sensitive details. Redaction is partial. Previous replies are labeled. The fallback next step requests verification.
3. Confirm to open /workspace in the same browser. The selected CLI runs without a terminal window. Codex uses exec --json with the workspace-write sandbox, Claude Code uses print mode, and Antigravity uses agy -p. Codex and Claude receive the prompt via stdin. Antigravity receives it as a local process argument. Sign in separately before use. Interactive approvals cannot be answered in this view.
4. API clients can still queue without launching by omitting launch=true. Only pending items can be picked up by hooks or by this command. Replace the path and target as needed.

    D:/path/to/context-relay/.venv/Scripts/python.exe D:/path/to/context-relay/main.py receive --repo . --agent "Claude Code"

Deliveries remain in local SQLite including cancelled and read records. Use on a trusted machine. Excerpts sent to an agent may reach its model provider. Local index formats and hook support vary by version.
Background Codex uses --no-daemon --disable hooks and defaults to gpt-6.1-terra. Other catalog entries may depend on account access. All optional hooks, including previously trusted ones, are inactive in that session. Normal Codex starts retain the usual hook review and pickup behavior.

## Conversation workspace

Open /workspace?agent=Codex to see the latest handoff per client. An incoming handoff archives the previous destination record in the local SQLite database. The history view lists the newest 100 archived deliveries for the selected checkout. The archive is local and has no automatic expiry. Each record retains up to 80 events.

For new turns the service captures native session identifiers from Codex, Claude Code and Antigravity. A follow-up uses the matching resume command with just the new instruction and refreshed Git status. Select 新会话 to discard the identifier and use the reviewed task plus up to six recent messages instead. Older records without an identifier start this way too. Native resumption reduces prompt duplication but does not guarantee lower billed usage.

Use 转交其他 Agent in a finished session to review the excerpt and next step, then confirm. The destination gets its own session with the same task ID. Sender session identifiers are never forwarded. Candidate lessons are keyword-selected public reply lines, not verified facts. Review before sharing. Commands show a short tool label and exit code. File events show basenames. Token fields come from the client and may overlap. Stop interrupts the client process only and does not revert edits.

Claude Code must have an enabled subscription or another supported login. When a provider returns a policy error, resolve the account issue first. Never paste credentials into the task or commit them to Git.


## 1.0 local workflow

Open /center for task timelines, reviewed knowledge, and per-project execution outcomes. The workspace follows the --antigravity checkout when configured, otherwise --repo. Session imports remain disabled unless --antigravity is supplied.

- Review candidate lessons before saving. The topic acts as a fact key. A different conclusion under the same normalized topic and scope suspends recall until resolved. Identical active entries are deduplicated. Expired and retired entries remain visible for reference.
- Records are project-local by default. Explicitly shared entries can be recalled by other projects on this machine. A local topic takes precedence over its global counterpart. Retrieval uses token overlap and Chinese character pairs. Up to three references are sent with matching tasks. Native follow-ups include only changes to selected references. Retiring a fact cannot erase prior model context. Start a new session when required.
- The search_memory MCP tool returns reviewed matches. Other clients may call it without using the web interface.
- A completed Antigravity or Claude Code handoff can optionally forward its goal and up to 1,800 characters of the last public reply to a new read-only Codex review. This is a single follow-up, never a loop. An occupied reviewer is skipped. Failed or stopped runs do not trigger a review.
- Rate each run in the workspace. The recommendation ranks candidates using (passes + 1) / (ratings + 2) divided by (1 + mean seconds / 3600). A match needs two overlapping terms. The panel offers a preferred alternative only above 0.5. Scores are advisory. Token totals use provider totals or input plus output when available. They are not monetary charges.

The database is local plaintext. Stop the dashboard before backing it up. Older sessions have no historical rating samples. Memory expiry uses the host clock. A user with access to the local dashboard can inspect shared data. Keep it on loopback.
