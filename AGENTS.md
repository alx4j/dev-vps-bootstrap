## Pull request descriptions

Write in plain English for a reviewer who has no prior context. Use only these two sections, in this order.

- `## Why` — Explain the problem and who it affects in one or two short sentences.
- `## What` — Describe what changes for them. Use short bullets for separate changes.

Skip jargon, filler and file lists. Do not repeat the title. Report tests and skipped checks in chat unless the user asks to include them in the PR.

If the PR comes from a ticket, end `What` with one Markdown link labeled `ticket` pointing to the source ticket’s full URL.

## Verification scope

- For prose-only changes to documentation, PR templates or agent instructions, review the diff, formatting and affected links. By default, skip test suites, CI status checks, job monitoring and logs.
- For changes that affect behavior, run focused checks after a coherent change. Avoid repeating checks after each edit.
- Check CI only when the user asks, a failure needs investigation or a required check gates the requested action. Respect mandatory project checks.
- When waiting is necessary, let a command wait and return a short summary. On failure, inspect only the relevant step and a small, redacted error excerpt.
