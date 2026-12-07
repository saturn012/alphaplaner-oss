# Use AlphaPlaner with Grok

Grok can join the plan in two roles. Each role has its own actor and token in `actors.json`:

| Actor | Role | Can | Cannot |
| --- | --- | --- | --- |
| `grok` | `planner` | read, comment, propose changes (Plan with Grok, weekly review) | take, submit, accept, close, delete |
| `grok-agent` | `agent` | read, take a task, leave a handoff note, ask the owner, submit with evidence | accept, return, close, delete, create |

The server enforces these limits. A refused call returns 403, whatever tools the client was given. A
submission without an `Evidence:` line is refused. Only the owner accepts work.

The planner flow (Plan with Grok, weekly review, proposals) is described in the README under
[How Grok is used here](../README.md#how-grok-is-used-here). This page covers connecting Grok as an
MCP client.

**Testing status:** Grok was verified as an MCP agent through the Grok Bot app on 2026-12-07, against a
local MCP server with the demo plan: planner and agent flows worked and forbidden calls were refused
([grok-live-run.md](grok-live-run.md)). Option 2 was checked with `--dry-run` only: no request has been
sent to the live xAI API from this repository, and the Grok buttons were not tested against the live API.

## Option 1: Grok on your machine (Grok CLI)

The MCP server stays on `127.0.0.1`. Start it with `python -m alphaplaner mcp` or `docker compose up`.

```bash
# as a planner: reads, comments, proposes
grok mcp add --transport http alphaplaner http://127.0.0.1:8755/mcp \
  --header "Authorization: Bearer ${ALPHAPLANER_GROK_TOKEN}"
```

To let it take and submit tasks, add it a second time with `${ALPHAPLANER_GROK_AGENT_TOKEN}`.

## Option 2: Grok through the xAI API (remote MCP)

With [remote MCP tools](https://docs.x.ai/developers/tools/remote-mcp), xAI's servers connect to your
MCP server and call its tools during a Responses API request. The tool entry looks like this:

```json
{
  "type": "mcp",
  "server_url": "https://plan.example.com/mcp",
  "server_label": "alphaplaner",
  "server_description": "Shared task plan: read the queue, take a task, leave a handoff note, submit with evidence.",
  "allowed_tools": ["whoami", "read_plan", "my_queue", "show_task", "take_task", "handoff", "submit_task"],
  "authorization": "<ALPHAPLANER_GROK_AGENT_TOKEN>"
}
```

Parameters, as documented by xAI:

- `server_url` (required): Streamable HTTP or SSE.
- `server_label` (required): prefixes tool names.
- `allowed_tools`: limits which tools Grok sees. An empty list allows all of them. The native `xai_sdk`
  calls this `allowed_tool_names`.
- `authorization`: the token xAI puts in the `Authorization` header.
- `headers`: extra headers. The native `xai_sdk` calls this `extra_headers`.

`require_approval` and `connector_id` are not supported by xAI.

The xAI docs do not say whether `authorization` is sent with a `Bearer ` prefix. The MCP server
therefore accepts both `Bearer <token>` and the bare token.

**Allowed tools: read, take, report.** The list leaves out `propose_changes`, `comment_task`,
`ask_owner` and `release_task`, and the MCP server has no accept, close or delete tool at all. Even
with every tool allowed, the `agent` token cannot accept or close a task. The owner reviews the
submission in the Review tab and accepts it or returns it.

### 1. Give Grok an agent token

`demo/actors.json` already contains the `grok-agent` actor. If you use your own `actors.json`, add:

```json
{"id": "grok-agent", "name": "Grok (agent)", "kind": "agent", "role": "agent", "token_env": "ALPHAPLANER_GROK_AGENT_TOKEN"}
```

Then set the token in `.env`, using a different value from every other token:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"   # -> ALPHAPLANER_GROK_AGENT_TOKEN
```

### 2. Make the MCP endpoint reachable from xAI

xAI connects from its own servers, so `http://127.0.0.1:8755/mcp` will not work. You need an `https://`
URL that reaches the MCP server, for example a reverse proxy with TLS or a tunnel.

- Expose only the MCP path (`/mcp`, port 8755). Keep the web UI and API (port 8741) on `127.0.0.1`. The
  MCP server reaches the API locally.
- Add the public host to the allowed Host headers, for example
  `ALPHAPLANER_MCP_HOSTS=plan.example.com,127.0.0.1:8755,localhost:8755`. Requests with any other Host
  header are refused as DNS rebinding protection.
- Anyone who has this URL and a valid token can use the tools of that token's role. Give xAI only the
  `grok-agent` token. Never give it the owner token.
- Rotate the token if it leaks: change it in `.env` and restart.

### 3. Run the example

`examples/grok_mcp.py` sends one Responses API request with the tool entry above and a default prompt:
"take a task, do it, leave a handoff, report with evidence". It prints the tool calls Grok made and its
final answer. It uses only the Python standard library.

```bash
export XAI_API_KEY=...                        # from console.x.ai
export ALPHAPLANER_MCP_PUBLIC_URL=https://plan.example.com/mcp
export ALPHAPLANER_GROK_AGENT_TOKEN=...       # same value as in the server's .env
python examples/grok_mcp.py --dry-run         # shows the request with the token hidden
python examples/grok_mcp.py                   # default prompt
python examples/grok_mcp.py "Take OPS-2 only. Report with evidence."
```

`XAI_MODEL` defaults to `grok-4.7`, and `XAI_BASE_URL` defaults to `https://api.x.ai/v1`.

### The prompt

The default prompt in `examples/grok_mcp.py`:

```text
You are a coding agent working from a shared plan through the alphaplaner tools.
1. Call my_queue. Pick the first task that is not blocked and whose "who" is you or "any".
2. Call show_task on it and read its description, comments and the previous handoff note.
3. Call take_task with a plan of 1-3 lines.
4. Do the work you can do in this conversation (research, writing, a draft or a checklist).
5. Call handoff with a short note for the next session: what is done, what is next.
6. Call submit_task with the result. The last line must be "Evidence: <link, file, commit or test command>".
   If there is nothing you can point to, do not submit: leave the handoff note and stop.
You cannot accept or close tasks; the owner reviews your submission.
Finish with two lines: the task id and the evidence you submitted.
```

### 4. Review

The task moves to **Review**. The owner reads the result and evidence, then clicks **Accept & close** or
**Return** with a comment. The task shows `grok-agent` as the assignee and the author of the handoff and
submission, and shows the owner as the person who accepted it.

## Trail

Every MCP call runs with the caller's token, so the activity log and the task record the real actor
(`grok` or `grok-agent`), never the owner. Commits in this repository are attributed to Grok only when
Grok wrote them.
