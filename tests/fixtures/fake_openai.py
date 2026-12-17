#!/usr/bin/env python3
"""A scripted OpenAI-compatible model for tests: each new conversation asks for one tool call, then says "done".

  fake_openai.py PORT SCRIPT LOG
SCRIPT is a JSON file: {"tool": "bash", "args": {...}} (the tool is matched by name to the tools the agent offers,
so "bash" also finds "shell"). Every request body is appended to LOG, so a test can see the tool's result.
"""
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT, SCRIPT, LOG = int(sys.argv[1]), sys.argv[2], sys.argv[3]


def chunk(delta, finish=None):
    return {"id": "x", "object": "chat.completion.chunk", "created": int(time.time()), "model": "fake",
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        body = json.dumps({"object": "list", "data": [{"id": "fake", "object": "model"}]}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
        with open(LOG, "a") as fh:
            fh.write(json.dumps({**req, "_auth": self.headers.get("Authorization", "")}) + "\n")
        messages = req.get("messages") or []
        script = json.load(open(SCRIPT))
        tools = [t.get("function", {}).get("name", "") for t in req.get("tools") or []]
        wanted = script["tool"]
        name = next((t for t in tools if t == wanted), None) or next(
            (t for t in tools if wanted in ("bash", "shell") and t in ("bash", "shell")), None)
        already = any(m.get("role") == "tool" for m in messages)
        if name and not already and req.get("tools"):
            events = [chunk({"role": "assistant", "content": None, "tool_calls": [
                {"index": 0, "id": "call_1", "type": "function",
                 "function": {"name": name, "arguments": json.dumps(script["args"])}}]}), chunk({}, "tool_calls")]
        else:
            events = [chunk({"role": "assistant", "content": "done"}), chunk({}, "stop")]
        if not req.get("stream"):
            msg = events[0]["choices"][0]["delta"]
            body = json.dumps({"id": "x", "object": "chat.completion", "model": "fake", "choices": [
                {"index": 0, "message": {**msg, "role": "assistant"}, "finish_reason": events[-1]["choices"][0]["finish_reason"]}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        for e in events:
            self.wfile.write(f"data: {json.dumps(e)}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")


ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
