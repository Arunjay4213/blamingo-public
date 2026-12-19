"""Drives one task through the live server's /connector API: start, answer every question with no answer, seal,
judge the good head, and prints each open result. Usage: drive.py TOKEN_FILE BASE GOOD OUT_JSONL"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

SERVER = os.environ["BLAMINGO_SERVER"]
REPO = "Arunjay4213/blamingo"
token_file, base, good, out = sys.argv[1:5]
token = open(token_file).read().strip()
ticket = open("/var/tmp/blamingo-orch/proof-fixture/ticket.txt").read()
log = open(out, "a")


def call(method, path, body=None):
    request = urllib.request.Request(SERVER + path, method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as answer:
            status, payload = answer.status, json.loads(answer.read())
    except urllib.error.HTTPError as error:
        status, payload = error.code, json.loads(error.read() or b"{}")
    log.write(json.dumps({"at": time.strftime("%H:%M:%S"), "call": f"{method} {path}", "status": status,
                          "answer": payload}) + "\n")
    log.flush()
    return status, payload


def wait_until(task, stages, limit_s=2400):
    deadline = time.time() + limit_s
    while time.time() < deadline:
        _, answer = call("GET", f"/connector/tasks/{task}")
        if answer.get("stage") in stages:
            return answer
        time.sleep(15)
    raise SystemExit(f"{task} did not reach {stages} in {limit_s} s")


status, made = call("POST", "/connector/tasks", {"ticket": ticket, "repo": REPO, "base": base})
assert status == 202, made
task = made["task"]
print("task", task, flush=True)
read = wait_until(task, {"WaitingForAnswers", "Ended"})
print("after start:", read["stage"], json.dumps(read.get("result"))[:1500], flush=True)
if read["stage"] == "Ended":
    raise SystemExit(0)
questions = read["result"].get("questions", [])
answers = {"answers": [{"question": q["id"], "no_answer": True} for q in questions]}
status, posted = call("POST", f"/connector/tasks/{task}/answers", {"answers": answers})
print("answers posted", status, flush=True)
sealed = wait_until(task, {"Sealed", "Ended"})
print("after seal:", sealed["stage"], json.dumps(sealed.get("result"))[:2500], flush=True)
if sealed["stage"] == "Ended":
    raise SystemExit(0)
status, judging = call("POST", f"/connector/tasks/{task}/changes", {"head": good, "agent": "orchestrator", "model": "none"})
print("change posted", status, flush=True)
judged = wait_until(task, {"Judged", "Ended"})
result = judged.get("result") or {}
print("after judge:", judged["stage"], json.dumps({k: result.get(k) for k in
      ("state", "verdict", "failed_behaviours", "proofs", "proofs_state", "proofs_spend_usd", "spend_usd", "attempts_used")}), flush=True)
