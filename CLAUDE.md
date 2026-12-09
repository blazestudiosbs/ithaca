# Ithaca — working rules for Claude Code

Ithaca is the owner's agent workspace: tmux session, status bar, local Ollama models,
and coding agents (Claude Code, OpenCode) in tabs. This repo is Ithaca itself.

## Before you change anything
- Run `ith-merge update` so you build on the latest Ithaca.
- Read the files you will edit; keep diffs minimal; no unrelated refactors.

## Layout
- `bin/` — the commands. Most are Python (`ith-answer`, `ith-ask`, `ith-handoff`,
  `ith-host`, `ith-mcp-status`, `ith-model-pick`, `ith-router`, `ith-setup-local`,
  `ith-usage`, `ith-voice`, `ith_prompt.py`); the rest are bash (`ith-bar`, `ith-go`,
  `ith-lib`, `ith-hook`, `ith-keys`, …). Blackhat is `bin/ith-ask --blackhat`.
- `config/` — `tmux.conf`, `claude/` (incl. `local-first.md`), `opencode/QWEN.md`, `ollama/`.
- `tests/` — Python unittest suite.
- `rootfs/`, `host-runner/`, `Dockerfile`, `compose.yaml` — container build. `bin/`,
  `config/`, `themes/` are COPYed at image build time: a change is live only after
  rebuild + container restart.

## Verify (always, before saying done)
```
python3 -m unittest discover -s tests   # all must pass
python3 -m py_compile <changed python files>
bash -n <changed bash scripts>          # only files whose shebang is bash/sh
```
Never claim ready/live/working unless you ran it and saw it work. Say exactly what you checked.

## Going live
A change to Ithaca is live only after the person brings it in
(Alt+K → "Bring this agent's work into the project") and rebuilds
(Alt+K → "Rebuild Ithaca"). Say that.

## Commits
Short descriptive sentence, no conventional-commit prefix (e.g.
"Blackhat looks like Claude's screen; home models do the work"). Commit only when asked.
Never commit secrets (`.env`, tokens).

## Local-first
The home model does the work. If `hand_to_claude` is available and the job exceeds it,
hand over with what you tried and the errors you saw. 3-strike rule: same failure 3 times
→ stop retrying, summarize what failed and what to do next.