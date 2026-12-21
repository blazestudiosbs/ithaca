"""Ithaca's boundary: which agent actions run by themselves and which ask you first (OpenCode permission rules).

OpenCode checks every shell command (each part of `a && b`, `a | b` and `$( … )` separately) against these rules;
the last rule that matches decides. They are built in four layers:

  1. everything asks
  2. commands on the list run: programs that only read, git's reading commands plus add/commit, the project's
     tests and builds, and plain file changes (mkdir, touch, cp, mv, rm)
  3. any redirection (> or <) asks again; `<listed command> … 2>&1` and `… 2>/dev/null` are let back in (they
     write no file), and a second redirection asks again
  4. anything risky in the arguments asks, whatever the command: an absolute or home path or `..` (so the
     project is the only place commands reach; use paths relative to it), $ and backticks, options that make
     a listed program run or write something (find -exec, rg --pre, fd -x, sort -o, sed -i, git --output,
     git commit --amend …), secret-looking files, and files that steer git or the agent (.git/, .opencode/)

So programs are allowed by their arguments, not just their names: `git diff` runs, `git -c core.pager=… diff`
asks; `find . -name x` runs, `find . -exec …` asks. Nothing here is ever denied outright except tools that
would leave your machines (web search, OpenCode's own image generation) and OpenCode's JavaScript runner: an ask is answered
by you, on screen or by voice. Pictures come from your own image machine instead (home-image, ith-mcp-image),
which runs by itself: it only writes a new file inside a project.
"""
from __future__ import annotations

READERS = ["ls", "cat", "head", "tail", "wc", "grep", "egrep", "fgrep", "rg", "fd", "fdfind", "find", "tree", "sort",
           "uniq", "diff", "cmp", "comm", "cut", "tr", "nl", "column", "stat", "file", "du", "df", "which", "echo",
           "printf", "date", "basename", "dirname", "realpath", "readlink", "jq", "test", "pwd", "true", "false",
           "sed -n", "cd"]
GIT = ["git status", "git diff", "git log", "git show", "git rev-parse", "git ls-files", "git blame", "git grep",
       "git describe", "git shortlog", "git merge-base", "git cat-file", "git add", "git commit -m"]
GIT_EXACT = ["git branch", "git branch -a", "git branch -r", "git branch -v", "git branch -vv", "git branch --list",
             "git branch --show-current", "git stash list", "git worktree list", "git remote -v", "git tag", "git tag -l",
             "git tag --list"]
PROJECT = ["python3 -m pytest", "python -m pytest", "pytest", "python3 -m unittest", "python -m unittest", "npm test",
           "npm run test", "npm run build", "npm run lint", "node --test", "go test", "go build", "go vet",
           "cargo test", "cargo build", "cargo check", "python3 tools/tunnel.py", "python tools/tunnel.py",
           "tools/tunnel.py", "ith-merge update"]
CHANGERS = ["mkdir", "touch", "cp", "mv", "rm"]

# Layer 4: asks whatever the command.
PATHS = ["* /*", "*=/*", "* ~*", "*=~*", "* ..*", "*=..*", "*/..*", "*>/*", "*</*", "*> ~*", "*>~*",
         "* \"/*", "* '/*", "* \"~*", "* '~*", "* \"..*", "* '..*"]
EXPANSION = ["*$*", "*`*", "*<<*"]
RISKY = ["find *-exec*", "find *-ok*", "find *-delete*", "find *-fprint*", "find *-fls*",
         "rg *--pre*", "fd *-x *", "fd *-x", "fd *-X*", "fd *--exec*", "fdfind *-x *", "fdfind *-x", "fdfind *-X*",
         "fdfind *--exec*", "sort *-o*", "sort *--compress*", "tree *-o *",
         "sed *-i*", "sed *--in-place*", "sed *-f *", "sed *--file*", "sed *w *", "sed *W *", "sed *e *",
         "git *--output*", "git *--ext-diff*", "git *--textconv*", "git *--upload-pack*", "git *--receive-pack*",
         "git *--exec*", "git commit *--amend*", "git commit *--no-verify*", "git commit *-F*", "git commit *--file*",
         "git commit *-t *", "git commit *--template*", "git diff *--no-index*", "git grep *-O*",
         "git grep *--open-files-in-pager*", "rm *-r*", "rm *-R*", "rm *--recursive*", "rm *--no-preserve-root*",
         "cp *-t *", "cp *--target-directory*", "mv *-t *", "mv *--target-directory*", "cp *-S *", "mv *-S *"]
SECRETS = ["*.env*", "*id_rsa*", "*id_dsa*", "*id_ecdsa*", "*id_ed25519*", "*.pem*", "*.p12*", "*.pfx*", "*.key *",
           "*.key", "*.keystore*", "*secret*", "*token*", "*credential*", "*password*", "*passwd*", "*shadow*",
           "*.netrc*", "*.npmrc*", "*.pypirc*", "*.git-credentials*", "*authorized_keys*", "*known_hosts*",
           "*model_key*", "*service.json*", "*.ssh*", "*/etc/ithaca*"]
STEERING = ["*.git/*", "*.git", "*.opencode*", "*opencode.json*", "*.claude*", "*.mcp.json*", "*.envrc*",
            "*.gitattributes*", "*.gitmodules*", "*.vscode*", "*.idea*"]
FILE_SECRETS = ["*.env", "*.env.*", "*/.env*", "*id_rsa*", "*id_dsa*", "*id_ecdsa*", "*id_ed25519*", "*.pem", "*.p12",
                "*.pfx", "*.key", "*.keystore", "*secret*", "*token*", "*credential*", "*password*", "*passwd*",
                "*shadow", "*.netrc", "*.npmrc", "*.pypirc", "*.git-credentials", "*authorized_keys*", "*known_hosts*",
                "*model_key*", "*service.json", "*/.ssh/*", "*/etc/ithaca/*"]
FILE_STEERING = ["*/.git/*", "*/.git", ".git/*", "*/.opencode/*", ".opencode/*", "*opencode.json", "*opencode.jsonc",
                 "*/.claude/*", ".claude/*", "*.mcp.json", "*.envrc", "*.gitattributes", "*.gitmodules"]


def rule(action: str, resource: str, effect: str) -> dict:
    return {"action": action, "resource": resource, "effect": effect}


def shell_rules() -> list[dict]:
    listed = READERS + GIT + PROJECT + CHANGERS
    out = [rule("shell", "*", "ask")]
    out += [rule("shell", f"{p} *", "allow") for p in listed]
    out += [rule("shell", p, "allow") for p in GIT_EXACT]
    out += [rule("shell", p, "ask") for p in ("*>*", "*<*")]
    out += [rule("shell", f"{p} * 2>&1", "allow") for p in listed]
    out += [rule("shell", f"{p} 2>&1", "allow") for p in listed + GIT_EXACT]
    out += [rule("shell", p, "ask") for p in PATHS + EXPANSION + RISKY + SECRETS]
    out += [rule("shell", f"{c} {p}", "ask") for c in CHANGERS for p in STEERING]
    # Layer 5: `<listed command> … 2>/dev/null` runs (errors thrown away, no file written), then everything above
    # that it could undo asks again. A second redirection anywhere asks: `echo x > .git/hooks/… 2>&1` writes a file.
    out += [rule("shell", f"{p} * 2>/dev/null", "allow") for p in listed]
    out += [rule("shell", f"{p} 2>/dev/null", "allow") for p in listed + GIT_EXACT]
    out += [rule("shell", p, "ask") for p in ["*>*>*", "*<*"] + [x for x in PATHS if x != "*>/*"] + EXPANSION + RISKY
            + SECRETS]
    out += [rule("shell", f"{c} {p}", "ask") for c in CHANGERS for p in STEERING]
    out += [rule("shell", f"*>*{p}", "ask") for p in STEERING]
    return out


def rules() -> list[dict]:
    out = shell_rules()
    out += [rule("read", "*", "allow")] + [rule("read", p, "ask") for p in FILE_SECRETS]
    out += [rule("edit", "*", "allow")] + [rule("edit", p, "ask") for p in FILE_SECRETS + FILE_STEERING]
    out += [rule("external_directory", "*", "ask")]
    out += [rule("webfetch", "*", "ask")]
    out += [rule(a, "*", "deny") for a in ("websearch", "generate_image", "execute")]
    out += [rule(a, "*", "allow") for a in ("glob", "grep", "question", "subagent", "skill", "home-status_*",
                                     "home-image_*")]
    return out
