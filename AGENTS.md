# Ithaca — working rules for the agent

Ithaca is the owner's agent workspace: tmux session, status bar, local Ollama models,
and the coding agent (OpenCode, on the owner's home models only) in tabs. This repo is Ithaca itself.

## Before you change anything
- Run `ith-merge update` so you build on the latest Ithaca.
- Read the files you will edit; keep diffs minimal; no unrelated refactors.

## Layout
- `bin/` — the commands. Most are Python (`ith-answer`, `ith-agent`, `ith-agent-config`,
  `ith-agent-watch`, `ith-ask`, `ith-host`, `ith-mcp-status`, `ith-setup-local`, `ith-voice`,
  `ith_agent.py`, `ith_boundary.py`); the rest are bash (`ith-bar`, `ith-go`, `ith-lib`,
  `ith-keys`, `ith-run`, …). Blackhat is `bin/ith-ask --blackhat`.
- `config/` — `tmux.conf`, `agent/ithaca.md` (the agent's standing rules), `opencode/QWEN.md`, `ollama/`.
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
"Ithaca's agent is OpenCode on the home models"). Commit only when asked.
Never commit secrets (`.env`, tokens).

## Home models only
Ithaca has nothing to do with Claude or Anthropic: no Claude Code, hooks, Anthropic API formats
or hand-overs. The agent is OpenCode on the owner's machines (`bin/ith-agent-config`); OpenCode's
hosted models and session sharing stay off. Its boundary is `bin/ith_boundary.py` (allow by
argument, not just by program; anything else asks). Text that leaves Ithaca (voice events,
Slack) goes through `ith-voice`'s scrubber. 3-strike rule: same failure 3 times → stop retrying,
summarize what failed and what to do next.