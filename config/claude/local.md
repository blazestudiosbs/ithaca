---
description: Hand a small, mechanical job to the free local model, then review its work
argument-hint: <a small job, e.g. "write pytest tests for list_characters">
allowed-tools: Bash(ith-local:*), Bash(git apply:*), Bash(git diff:*), Bash(cat:*)
---

Hand this job to the free local model instead of doing it yourself, to save usage: $ARGUMENTS

1. Run `ith-local "<the job, made specific: which files, what to do, what done looks like>"`. It can take a few
   minutes. It works in a separate copy from your last commit, so commit first if the job depends on
   uncommitted changes.
2. Read the patch it reports. Check it's correct, complete and limited to the job.
3. If it's good, apply it with `git apply <patch>` and run the relevant tests. If it's partly right, apply it and
   fix the rest. If it's wrong, don't apply it: do the job yourself and say briefly why the local model's
   attempt was rejected.
4. Finish with one line saying what the local model did and what you changed.

If ith-local says the local models aren't reachable, do the job yourself.
