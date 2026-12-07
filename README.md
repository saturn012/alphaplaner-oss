# AlphaPlaner

**One plan for a person and their AI agents.** An agent takes a task, leaves a handoff note for the next
session, submits the result with evidence, and the human accepts it. Grok drafts plans and weekly reviews;
nothing enters the plan until the human accepts it line by line.

- Self-hosted, a single JSON file holds the state. Writes are atomic and checked against a revision, and backups are kept.
- One queue for everyone: web UI for the human, CLI and MCP for agents.
- Every action is tied to a token and a role (`owner`, `agent`, `planner`). Each task shows who proposed it,
  who accepted it, who worked on it and who closed it.

![Plan view](docs/screenshots/plan-1440.png)

| Review a submission | Weekly review by Grok | Phone |
| --- | --- | --- |
| ![Task in review](docs/screenshots/review-task-1440.png) | ![Weekly review](docs/screenshots/weekly-review-1440.png) | ![Phone](docs/screenshots/plan-390.png) |

Screenshots show the made-up demo plan (Acme Tea Co.). The weekly review in the screenshot is demo data,
not output from a model.

## Quick start (5 minutes)

Requires Python 3.10+.

```bash
git clone https://github.com/saturn012/alphaplaner-oss alphaplaner && cd alphaplaner
python -m venv .venv && . .venv/bin/activate
pip install -e .                   # installs the `alphaplan` command
cp .env.example .env
# put four random tokens into .env (GROK_AGENT lets Grok take tasks, see docs/use-with-grok.md):
for name in OWNER AGENT GROK GROK_AGENT; do
  sed -i.bak "s|^ALPHAPLANER_${name}_TOKEN=.*|ALPHAPLANER_${name}_TOKEN=$(python -c 'import secrets;print(secrets.token_urlsafe(32))')|" .env
done; rm -f .env.bak
python -m alphaplaner serve        # creates a demo plan on first start
```

Open http://127.0.0.1:8741 and sign in with `ALPHAPLANER_OWNER_TOKEN` from `.env`.
To try the Grok buttons without an xAI key, set `XAI_MOCK=1` in `.env`.

With Docker: fill `.env` as above, then `docker compose up --build`. The web UI is on 127.0.0.1:8741 and
MCP on 127.0.0.1:8755.

### Security defaults

- The API requires `Authorization: Bearer <token>` on every call except `/api/health`. The server
  will not start if no token is set.
- The server listens on `127.0.0.1`. Docker publishes its ports on 127.0.0.1 only.
- `ALPHAPLANER_INSECURE_NO_AUTH=1` turns off auth for a throwaway demo and is refused unless the host is 127.0.0.1.
- **The web UI keeps your token in the browser's `localStorage`.** Any script that runs on the page
  could read it. That is acceptable on your own machine. Do not expose this UI to the internet as is:
  put it behind a TLS reverse proxy with its own login, or build proper sessions first.
- The UI escapes all task text before rendering, and a strict Content-Security-Policy blocks inline scripts.
  Tests check this: `tests/web/core.test.js` and the WebKit test `tests/e2e/test_browser.py`.

## How it works

```
todo --take(plan)--> doing --submit(Evidence: ...)--> review --accept--> done
                      |  ^                              |
                    ask  answer                       return (with notes) --> doing
                      v  |
                    waiting
```

| Role | Who | Can |
| --- | --- | --- |
| `owner` | a human | everything: create, edit, delete, answer, accept, return, decide on proposals, run Grok |
| `agent` | coding agents | read, comment, propose, take a task open to them, handoff, ask, submit, release |
| `planner` | Grok | read, comment, propose. **Cannot** take, close, accept, return, edit or delete (HTTP 403) |

- A task is open to agents only when the owner sets **who** (`any` or an agent id). Its dependencies
  must be done. Each agent may hold at most `ALPHAPLANER_WIP_LIMIT` tasks at once.
- **Handoff notes**: the agent overwrites the note whenever it stops, so the next session (or another
  agent) knows what is done and what is next.
- **Evidence** is required. A submission without a line like `Evidence: tests/test_x.py passes; commit abc123`
  is rejected. Optionally, `ALPHAPLANER_AUTO_ACCEPT_RISKS=L0` auto-closes trivial tasks that come with evidence.
- Actors live in `actors.json` (see `demo/actors.json`). The file holds only the *name* of the env variable
  with each actor's token, never the token itself.

### CLI

```bash
export ALPHAPLANER_TOKEN=<agent token>
alphaplan queue                       # or: python -m alphaplaner queue
alphaplan take OPS-1 "Compare prices and delivery times, write docs/shipping.md"
alphaplan handoff OPS-1 "Two providers compared; next: check returns policy"
alphaplan submit OPS-1 $'Table in docs/shipping.md\nEvidence: docs/shipping.md, commit 1a2b3c4'
```

Run `alphaplan --help` for all commands (`list`, `show`, `ask`, `answer`, `accept`, `return`, `add`,
`propose`, `proposals`, `decide`, `plan-with-grok`, `weekly-review`, `init`, `serve`, `mcp`).

### MCP (for Grok and other agents)

`python -m alphaplaner mcp` starts a Streamable HTTP MCP server on `http://127.0.0.1:8755/mcp`. Each client
connects with its **own** token, and the MCP server passes that token to the API, so the API applies the
caller's role. The tools are `whoami`, `read_plan`, `my_queue`, `show_task`, `comment_task`,
`propose_changes`, `take_task`, `handoff`, `ask_owner`, `submit_task` and `release_task`.

To connect Grok, locally through the Grok CLI or through the xAI API with remote MCP (take a task,
report with evidence, never close), see [docs/use-with-grok.md](docs/use-with-grok.md). Other MCP
clients use the same URL with the header `Authorization: Bearer <token>`. If the client runs on another
host, list the allowed Host headers in `ALPHAPLANER_MCP_HOSTS` and put TLS in front.

## How Grok is used here

Grok is the **planning partner**. It plans and covers the business side; other agents write the code.

1. **Plan with Grok** (button, or `alphaplan plan-with-grok "<goal>"`). The server sends the goal and a compact
   snapshot of the plan (open tasks, deadlines, dependencies, recent activity, the list of agents) to the
   xAI API. Grok replies with a structured draft: tasks, deadlines, dependencies, risks and questions for the owner.
2. **Weekly review** (button, or `alphaplan weekly-review`). Grok reviews what moved, what is overdue and
   what is blocked, and suggests reschedules, comments and follow-ups. For a weekly run from cron, add
   `--no-review` and decide later in the UI:
   `0 9 * * MON  ALPHAPLANER_TOKEN=... alphaplan weekly-review --no-review`
3. **The human decides line by line.** The draft is saved as a *proposal*. The owner unchecks lines,
   edits titles, deadlines or assignees, and applies the rest. Unchecked lines are rejected. Nothing
   changes in the plan before this step.
4. **Grok as a queue participant.** Through MCP, with its own `planner` token, Grok can read the plan,
   comment and propose changes at any time. The server refuses it any close, accept or delete.
   As a separate `grok-agent` actor with the `agent` role, Grok can also take a task and submit it with
   evidence through xAI remote MCP. The owner still accepts. See [docs/use-with-grok.md](docs/use-with-grok.md).
5. **Honest trail.** A task created from a proposal keeps `created_by` (the agent that proposed it),
   `accepted_by` (the human who let it in), `proposal`, `via` and `model`. The UI shows
   "proposed by Grok · accepted by Owner". Proposals record their author, model and requester, and say
   whether they came from the mock.

**API details.** The xAI Responses API (`POST https://api.x.ai/v1/responses`) with structured outputs
(`text.format` with a strict JSON schema), as described at https://docs.x.ai. The key is read from `XAI_API_KEY`.
The model is set by `XAI_MODEL` (default `grok-4.7`, the model shown in the xAI docs at the time of writing)
and the base URL by `XAI_BASE_URL`. Without a key, the Grok buttons are disabled and everything else works.

**Testing status.** Grok was verified as a queue participant through the Grok Bot app on 2026-12-07:
it proposed a plan as `grok`, took, handed off and submitted a task as `grok-agent`, and the server refused
its close, accept and evidence-less submit calls ([docs/grok-live-run.md](docs/grok-live-run.md)). The Grok
buttons (Plan with Grok, weekly review) have been tested against a mock only: the tests replace the HTTP
call, and `XAI_MOCK=1` produces a fixed local draft. They have not been tested against the live xAI API.
If you run them with a real key, please report the result in an issue.

Commits made by Grok appear under the author name `Grok`; the first is the live-run fix above.
See the issues labelled `good first agent task`.

## Development

```bash
pip install -r requirements-dev.txt
python -m pytest -q                         # Python tests (API, roles, proposals, Grok mock, MCP, store)
node --test tests/web/*.test.js             # web rendering incl. XSS regression
python -m playwright install webkit
ALPHAPLANER_E2E=1 python -m pytest -q tests/e2e   # WebKit browser test
python scripts/screenshots.py               # regenerate docs/screenshots (390 and 1440 px)
```

Layout: `alphaplaner/plan.py` holds the rules (roles, lifecycle, proposals). `server.py` is the HTTP API
and UI, `grok.py` the xAI client and mock, `mcp_server.py` the MCP server, `cli.py` the CLI and
`store.py` the atomic JSON state file. The UI is in `web/`, and `web/core.js` renders HTML with escaping.

See [CONTRIBUTING.md](CONTRIBUTING.md). License: [MIT](LICENSE).
