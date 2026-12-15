"""Tiny terminal chat client for the local AgentCore agent (python agent.py must be running)."""
import json
import urllib.request

URL = "http://localhost:8080/invocations"

print("Chat with your agent. Ctrl+C or 'exit' to quit.")
while True:
    try:
        prompt = input("\nyou> ").strip()
    except (EOFError, KeyboardInterrupt):
        break
    if prompt in ("exit", "quit"):
        break
    if not prompt:
        continue
    req = urllib.request.Request(
        URL, data=json.dumps({"prompt": prompt}).encode(), headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            body = json.load(r)
        for step in body.get("trace", []):
            print("   ·", step)
        print("agent>", body.get("result", "").strip())
    except Exception as e:
        print("error:", e)
