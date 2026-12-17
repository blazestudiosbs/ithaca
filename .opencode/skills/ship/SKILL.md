---
name: ship
description: Commit the current work in Ithaca's style, after verification passes.
---

1. Run the `verify` skill. Stop and report if anything fails.
2. `git add` only the files this change touched. Never add `.env` or credentials.
3. Commit with a short descriptive sentence matching the style of `git log`
   (no conventional-commit prefix, e.g. "Ithaca's agent is OpenCode on the
   home models; tasks, voice and the tab bar follow it").
4. Push only if the user asked.
5. Remind the user: changes to `bin/`, `config/`, `themes/` go live only after
   bringing the work in (Alt+K → "Bring this agent's work into the project")
   and rebuilding (Alt+K → "Rebuild Ithaca").