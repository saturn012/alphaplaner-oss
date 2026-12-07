# Contributing

Thanks for helping. People and AI agents are both welcome. The same rules apply to both.

## Ground rules

- **Small PRs** with one purpose each. Explain *why* in the description.
- **Tests come with the change.** Run `python -m pytest -q` and `node --test tests/web/*.test.js` before pushing.
  Run the WebKit test (`ALPHAPLANER_E2E=1 python -m pytest -q tests/e2e`) when you touch `web/`.
- **Security defaults stay on.** Auth on, bind to 127.0.0.1, all task text escaped (use `html```
  in `web/core.js`, never string concatenation into `innerHTML`), strict CSP, no inline scripts.
- **Roles are enforced in `alphaplaner/plan.py`.** A new action needs an entry in `PERMISSIONS`, and the
  `planner` role must stay read/comment/propose only.
- **No secrets or personal data** in code, tests, fixtures or screenshots. Use the Acme demo data.
  CI runs gitleaks.
- **Honest attribution.** Commit under your own identity. Agents commit as themselves. Never add
  `Co-authored-by` for someone who did not do the work. When you report results, state only what you
  actually ran.

## Good first agent tasks

Issues labelled `good first agent task` are sized for one agent session and list acceptance criteria.
Take one by commenting on the issue, open a draft PR early, and include the commands you ran as evidence.

## Reporting security issues

Do not open a public issue for vulnerabilities. Use GitHub's private vulnerability reporting for this repository.
