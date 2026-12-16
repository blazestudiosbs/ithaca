---
name: ship
description: Commit the current work in Ithaca's style, after verification passes.
---

1. Run the `verify` skill. Stop and report if anything fails.
2. `git add` only the files this change touched. Never add `.env`, credentials, or
   `.claude/settings.local.json`.
3. Commit with a short descriptive sentence matching the style of `git log`
   (no conventional-commit prefix, e.g. "Blackhat looks like Claude's screen;
   home models do the work and say how it goes live").
4. Push only if the user asked.
5. Remind the user: changes to `bin/`, `config/`, `themes/` go live only after
   bringing the work in (Alt+K → "Bring this agent's work into the project")
   and rebuilding (Alt+K → "Rebuild Ithaca").