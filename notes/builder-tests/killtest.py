import sys, json, subprocess, time
sys.argv = [sys.argv[0], sys.argv[1]]
import test_spec as t
t.reset()
out = []
for i in range(40):
    out.append(t.call("POST", "/releases", {"package": "k", "version": f"1.0.{i}", "day": i}, token="F", key=f"K{i}"))
t.call("POST", "/deployments/d1/scans", {"day": 40, "packages": [{"package": "k", "version": "1.0.3"}]}, token="S", key="S1")
t.call("POST", "/advisories", {"advisory_id": "A", "package": "k", "ranges": [{"introduced": None, "fixed": "1.0.9"}], "severity": 95, "likelihood": 5, "day": 40}, token="F", key="A1")
plan = t.call("POST", "/plans", {"day": 42, "slots": 3}, token="O", key="P1")
summ = t.call("GET", "/summary", token="O")
subprocess.run(["docker", "kill", "-s", "KILL", "bx-s1"], check=True, capture_output=True)
subprocess.run(["docker", "start", "bx-s1"], check=True, capture_output=True)
for _ in range(100):
    try:
        if t.call("GET", "/health")[0] == 200: break
    except Exception: time.sleep(0.1)
ok = all(t.call("POST", "/releases", {"package": "k", "version": f"1.0.{i}", "day": i}, token="F", key=f"K{i}") == out[i] for i in range(40))
print("replays", ok)
print("plan replay", t.call("POST", "/plans", {"day": 42, "slots": 3}, token="O", key="P1") == plan, plan)
print("summary", t.call("GET", "/summary", token="O") == summ, summ)
print("stale", t.call("POST", "/releases", {"package": "k", "version": "9.0.0", "day": 41}, token="F")[0])
