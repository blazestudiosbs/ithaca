"""Small checks shared by ith-answer and ith-voice: a tmux pane id, and control characters to strip from text."""
import re

PANE = re.compile(r"^%[0-9]{1,6}$")
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
