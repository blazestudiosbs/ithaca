"""Reading what Claude Code is asking for, straight from its tmux pane (shared by ith-voice and ith-answer).

A Claude Code dialog (a permission prompt, or a question with choices) ends the screen with numbered
options, one of them marked with the selection pointer:

    Bash command
      git push origin main
    Do you want to proceed?
    ❯ 1. Yes
      2. Yes, and don't ask again for git push commands
      3. No, and tell Claude what to do differently (esc)

parse() returns that dialog, or None when the screen isn't showing one. fingerprint() identifies it, so an
answer sent later can be checked against what is on screen right now.
"""
import hashlib
import json
import os
import re
import subprocess

BOX = "│┃╭╮╰╯┌┐└┘╎╏ \t"
OPTION = re.compile(r"^(?P<pointer>[❯›>▶]\s*)?(?P<key>[1-9])[.)]\s+(?P<label>\S.*?)\s*$")
RULE = re.compile(r"^[─━═]{6,}$")            # the solid line that starts a dialog
DASHED = re.compile(r"^[╌┄┈-]{6,}$")         # separators inside it (around the command)
# The only lines a live dialog may have below its options: key hints such as "Esc to cancel · Tab to amend".
FOOTER = re.compile(r"\b(esc|tab|enter|cancel|ctrl|navigate|select)\b|[↑↓·]", re.IGNORECASE)
PANE = re.compile(r"^%[0-9]{1,6}$")
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
STATE_DIR = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "ithaca")
# Options that change Claude's standing permissions are never chosen by voice.
STANDING = re.compile(r"don.?t ask again|always allow|for this session|for all", re.IGNORECASE)


def clean(line: str) -> str:
    return CONTROL.sub("", line).strip(BOX)


def capture(pane: str, lines: int = 80) -> str:
    out = subprocess.run(["tmux", "capture-pane", "-p", "-J", "-t", pane, "-S", f"-{lines}"],
                         capture_output=True, text=True, timeout=5)
    return out.stdout if out.returncode == 0 else ""


def parse(text: str):
    lines = [clean(line) for line in text.splitlines()]
    while lines and not lines[-1]:
        lines.pop()
    groups, current = [], None
    for index, line in enumerate(lines):
        match = OPTION.match(line)
        if match and match["key"] == "1":
            current = {"start": index, "end": index, "options": [], "pointer": False}
            groups.append(current)
        if current is None:
            continue
        if match and int(match["key"]) == len(current["options"]) + 1:
            current["options"].append({"key": match["key"], "label": match["label"]})
            current["pointer"] = current["pointer"] or bool(match["pointer"])
            current["end"] = index
        elif line and index - current["end"] > 3:
            current = None   # too far from the options: no longer part of this dialog
    for group in reversed(groups):
        trailing = [line for line in lines[group["end"] + 1:] if line and not RULE.match(line) and not DASHED.match(line)]
        # The dialog is the last thing on screen (a footer line or two at most) and has the pointer on it;
        # a numbered list in Claude's own text has no pointer.
        if len(group["options"]) >= 2 and group["pointer"] and len(trailing) <= 3 and all(FOOTER.search(t) for t in trailing):
            break
    else:
        return None
    question_at = next((i for i in range(group["start"] - 1, max(-1, group["start"] - 6), -1) if lines[i]), None)
    question = lines[question_at] if question_at is not None else ""
    detail = []
    if question_at is not None:
        for line in reversed(lines[max(0, question_at - 14):question_at]):
            if RULE.match(line):
                break
            if line and not DASHED.match(line):
                detail.insert(0, line)
    return {"question": question, "detail": detail[-10:], "options": group["options"]}


def fingerprint(dialog) -> str:
    parts = [dialog.get("question", ""), *dialog.get("detail", []), *(o["label"] for o in dialog.get("options", []))]
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()[:24]


def marker_path(pane: str) -> str:
    return os.path.join(STATE_DIR, f"voice-{pane.lstrip('%')}.json")


def read_marker(pane: str):
    try:
        with open(marker_path(pane), encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def write_marker(pane: str, data) -> None:
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = marker_path(pane) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(data, handle)
    os.replace(tmp, marker_path(pane))


def pane_window(pane: str):
    """(group, project) of the window a pane belongs to, or None."""
    if not PANE.match(pane or ""):
        return None
    out = subprocess.run(["tmux", "display", "-p", "-t", pane, "#{@ith_group}|#{@ith_proj}"],
                         capture_output=True, text=True, timeout=5)
    if out.returncode != 0 or "|" not in out.stdout:
        return None
    group, project = out.stdout.strip().split("|", 1)
    return group, project


def agent_state(project: str) -> str:
    name = project.replace("/", "_").replace(":", "_")
    try:
        with open(os.path.join(STATE_DIR, f"claude__{name}.state"), encoding="utf-8") as handle:
            return handle.read().strip() or "idle"
    except OSError:
        return "idle"
