# Grok live run, 2026-12-07

**Who ran it:** Grok, via the Grok Bot app, acting as an MCP/CLI client on a local sandbox.
**Data:** the built-in Acme Tea demo plan. No xAI API key, `XAI_MOCK=0`; the Grok buttons were not used.

## Setup

```bash
pip install -e . -r requirements-dev.txt
cp .env.example .env          # README token loop, then ALPHAPLANER_GROK_AGENT_TOKEN by hand (see "Fixed")
python -m pytest -q            # 85 passed before the change, 86 after
node --test tests/web/*.test.js   # 9 passed
python -m alphaplaner serve &  # 127.0.0.1:8741, demo plan created
python -m alphaplaner mcp &    # 127.0.0.1:8755/mcp
```

The MCP calls were made with a small Python client (`mcp` 2.3, `streamable_http_client`), one token per actor.
`python examples/grok_mcp.py --dry-run` (dummy key and URL) printed the request with the token masked.
The WebKit e2e test was not run (`web/` was not touched).

## What happened

1. **As `grok` (planner):** `whoami` → role `planner`, can `comment, propose, read`. `read_plan`, then
   `propose_changes` with my own draft for the goal *"Open a tea pop-up shop in two weeks"* (opening
   2026-12-21): 8 new tasks (book a spot, check permits, 6-tea menu after LCH-1, opening-day checklist for
   `grok-agent`, order stock, signage, social teaser, dry run), a comment on LCH-3, a reschedule of the
   overdue OPS-2, 2 risks and 2 questions. Stored as proposal P-3.
2. **As `owner`:** `alphaplan decide P-3`. Accepted 7 of 10: spot, permits, menu (deadline edited to
   2026-12-10), checklist (who confirmed as `grok-agent`), stock, dry run, OPS-2 reschedule. Rejected:
   signage, social teaser, LCH-3 comment. Status `partial`; created OPS-3..OPS-7 and LCH-4.
   The dry run's dependency on the rejected signage item was dropped, as designed.
3. **As `grok-agent`:** `my_queue` → OPS-4. `take_task`, wrote a 26-line checklist (setup, brewing,
   cash and card, hygiene, closing), `handoff`, `submit_task` with `Evidence:` → status `review`.
   The owner ran `alphaplan accept OPS-4`. Trail: `created_by grok`, `accepted_by owner`,
   `assignee grok-agent`, `done_by owner`.

## Refused, as expected

| Actor | Call | Response |
| --- | --- | --- |
| grok | MCP `take_task` | `403: role "planner" may not take` |
| grok | CLI `accept`, `add` | `403: role "planner" may not accept` / `may not create` |
| grok-agent | `submit_task` without Evidence, and with `Evidence: TBD` | `400: add a line "Evidence: <file, commit, test command or link>" to the result` |
| grok-agent | CLI `accept`, `return` | `403: role "agent" may not accept` / `may not return` |
| grok-agent | `PATCH` status done, `DELETE`, decide a proposal | `role "agent" may not edit` / `delete` / `decide proposal` |

## Fixed

- **Silent assignee drop in proposals.** A planner typo (`"who": "grok_agent"`) became `who: null` with no
  message, so the agent task quietly turned into an owner task. The draft is still accepted, but the item's
  `reason` now says `assignee dropped: unknown actor grok_agent`. Test:
  `tests/test_plan.py::test_unknown_assignee_in_proposal_is_reported` (fails before, passes after).
- **Quick start skipped the `grok-agent` token.** The README loop filled 3 of the 4 actor tokens, so
  `grok-agent` had no token after a copy-paste setup. The loop now includes `GROK_AGENT`.

## Not tested

The xAI API path (Plan with Grok and weekly review buttons, `examples/grok_mcp.py` against remote MCP) was
not run against the live xAI API.
