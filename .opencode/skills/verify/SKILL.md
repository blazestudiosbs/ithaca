---
name: verify
description: Run Ithaca's full verification battery. Use before declaring any change done.
---

Run each step in the repo root and report pass/fail with actual output:

1. `python3 -m unittest discover -s tests` — all tests must pass.
2. For every changed file (`git status --short`):
   - Python files (shebang python, or `.py`): `python3 -m py_compile <file>`
   - Bash files (shebang `#!/bin/bash` or `#!/bin/sh`): `bash -n <file>`
3. `git diff` — read it yourself and check for:
   - stray debug prints, commented-out blocks, placeholders
   - unrelated refactors or renames that slipped in
   - secrets (`.env` contents, tokens, keys)
4. State the verdict: VERIFIED (list what ran) or NOT VERIFIED (list what failed or
   could not run). Never claim "done" on an unverified change.