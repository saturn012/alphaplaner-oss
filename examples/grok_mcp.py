"""Let Grok work one task from the plan through xAI remote MCP.

xAI's servers connect to the AlphaPlaner MCP server themselves, so
ALPHAPLANER_MCP_PUBLIC_URL must be an HTTPS URL reachable from the internet
(see docs/use-with-grok.md). Grok gets only the tools in ALLOWED_TOOLS: read,
take a task, leave a handoff note and submit with evidence. It has no tool to
accept or close a task, and its ``agent`` token could not do that anyway:
the owner accepts.

    python examples/grok_mcp.py --dry-run          # print the request, no key needed
    python examples/grok_mcp.py                    # send it (needs XAI_API_KEY)
    python examples/grok_mcp.py "Work on OPS-2 only"

Environment: XAI_API_KEY, XAI_MODEL (default grok-4.7), XAI_BASE_URL
(default https://api.x.ai/v1), ALPHAPLANER_MCP_PUBLIC_URL,
ALPHAPLANER_GROK_AGENT_TOKEN.

Status: built from the xAI remote MCP documentation and checked with
--dry-run only. It has not been run against the live xAI API.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

ALLOWED_TOOLS = ['whoami', 'read_plan', 'my_queue', 'show_task', 'take_task', 'handoff', 'submit_task']

PROMPT = """You are a coding agent working from a shared plan through the alphaplaner tools.
1. Call my_queue. Pick the first task that is not blocked and whose "who" is you or "any".
2. Call show_task on it and read its description, comments and the previous handoff note.
3. Call take_task with a plan of 1-3 lines.
4. Do the work you can do in this conversation (research, writing, a draft or a checklist).
5. Call handoff with a short note for the next session: what is done, what is next.
6. Call submit_task with the result. The last line must be "Evidence: <link, file, commit or test command>".
   If there is nothing you can point to, do not submit: leave the handoff note and stop.
You cannot accept or close tasks; the owner reviews your submission.
Finish with two lines: the task id and the evidence you submitted."""


def build_request(prompt=PROMPT, *, model=None, server_url=None, token=None):
    return {
        'model': model or os.environ.get('XAI_MODEL', 'grok-4.7'),
        'input': [{'role': 'user', 'content': prompt}],
        'tools': [{
            'type': 'mcp',
            'server_url': server_url or os.environ.get('ALPHAPLANER_MCP_PUBLIC_URL', ''),
            'server_label': 'alphaplaner',
            'server_description': 'Shared task plan: read the queue, take a task, leave a handoff note, submit with evidence.',
            'allowed_tools': ALLOWED_TOOLS,
            'authorization': token if token is not None else os.environ.get('ALPHAPLANER_GROK_AGENT_TOKEN', ''),
        }],
    }


def redacted(body):
    copy = json.loads(json.dumps(body))
    for tool in copy['tools']:
        if tool.get('authorization'):
            tool['authorization'] = '***'
    return copy


def summarize(response):
    """Tool calls and final text from a Responses API reply."""
    lines = []
    for item in response.get('output') or []:
        if item.get('type') == 'mcp_call':
            lines.append(f"tool: {item.get('name')} {item.get('arguments') or ''}".rstrip())
        for part in item.get('content') or []:
            if part.get('type') == 'output_text' and part.get('text'):
                lines.append(part['text'])
    return '\n'.join(lines)


def send(body):
    base = os.environ.get('XAI_BASE_URL', 'https://api.x.ai/v1').rstrip('/')
    request = urllib.request.Request(
        base + '/responses', data=json.dumps(body).encode(), method='POST',
        headers={'Content-Type': 'application/json', 'Authorization': f"Bearer {os.environ['XAI_API_KEY']}"})
    with urllib.request.urlopen(request, timeout=600) as response:
        return json.loads(response.read())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('prompt', nargs='?', default=PROMPT, help='instead of the default "take a task, report" prompt')
    parser.add_argument('--dry-run', action='store_true', help='print the request (token hidden) and exit')
    args = parser.parse_args(argv)
    body = build_request(args.prompt)
    if args.dry_run:
        print(json.dumps(redacted(body), indent=2))
        return 0
    missing = [name for name in ('XAI_API_KEY', 'ALPHAPLANER_MCP_PUBLIC_URL', 'ALPHAPLANER_GROK_AGENT_TOKEN')
               if not os.environ.get(name)]
    if missing:
        print('missing: ' + ', '.join(missing), file=sys.stderr)
        return 2
    if not body['tools'][0]['server_url'].startswith('https://'):
        print('ALPHAPLANER_MCP_PUBLIC_URL must be an https:// URL', file=sys.stderr)
        return 2
    try:
        print(summarize(send(body)))
    except urllib.error.HTTPError as error:
        print(f'xAI API error {error.code}: {error.read()[:500].decode(errors="replace")}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
