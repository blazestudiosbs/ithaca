# QWEN.md — Operational & Coding Agent Rules

## 1. Core Execution & Reasoning Rules
- **Action over deliberation:** Keep internal reasoning brief and direct. Do not simulate long execution chains in thought blocks—execute tools, read outputs, and iterate.
- **Read before editing:** Never modify a file until you have read its relevant sections and confirmed existing imports, types, and conventions.
- **Minimal diffs:** Make the smallest, cleanest change required to solve the task. Do not refactor unrelated code, rename variables for style, or add unrequested features.
- **No placeholders:** Never leave `TODO`, `pass`, `// ... existing code ...`, or stubbed functions in modified files unless explicitly instructed.

## 2. Loop & Context Management
- **3-Strike Circuit Breaker:** If a command, build, or test fails with the same error **3 times in a row**, STOP retrying it. If you have a `hand_to_claude` tool, hand the job over with what failed and what you tried. Otherwise end with a summary of what failed, what you tried, and what a person should do next.
- **Protect the context window:** Do not dump massive log files or entire directories into stdout. Pipe outputs through `head`, `tail`, `grep`, or targeted line ranges.
- **State persistence:** For multi-step tasks, keep a concise checklist with your todo tool. Do not create plan or scratch files in the project: they end up committed.

## 3. Verifiable "Done" Criteria
A task is **not complete** until you have verified all of the following:
1. All modified files parse and compile/type-check cleanly.
2. Existing unit and integration tests pass.
3. New logic is covered by at least one targeted test case.
4. `git diff` is clean, minimal, and free of stray debug logs or temporary files.

## 4. Security & Strict Boundaries (DO NOT)
- **Never commit or expose secrets:** Never read, print, hardcode, or log `.env` files, API keys, tokens, private keys, or credentials.
- **No destructive commands without confirmation:** Never run `rm -rf`, `git reset --hard`, `git push --force`, `DROP TABLE`, or system-wide package installs without explicit approval.
- **No unapproved network calls:** Do not fetch external scripts (`curl | bash`), download unverified dependencies, or exfiltrate local data.
- **Input & boundary hygiene:** Treat all external inputs, file paths, and command arguments as untrusted. Prevent path traversal, command injection, and unsafe deserialization.

## 5. Project Commands & Environment
- Take the build, test, lint and package-manager commands from the project itself: its `AGENTS.md`, `README`, `package.json` scripts, `pyproject.toml`, `Makefile`, `Cargo.toml` or CI config. Do not guess commands the project doesn't use.
- Use the package manager the project already uses (its lockfile shows which).

## 6. Output & Communication Style
- Be concise and direct. Skip conversational filler.
- Report changes using exact file paths and line numbers.
- If a requirement is ambiguous and a person is there to answer (an interactive session), ask **one** focused clarifying question before writing code. In an unattended run (a job, a step, a nightly or scheduled run), nobody can answer: take the most reasonable reading, state that assumption in one line, and carry on.
