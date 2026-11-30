"""Manual end-to-end demo of renewal through the real HTTP API.

Drives supervisor.py exactly like the container does (Docker is unavailable in
this sandbox), and walks the renewal story: create, renew, verify the sample
page shows the new deadline, pause the manager, renew across the old deadline,
resume, and confirm reclaim at the new deadline.
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness  # noqa: E402


def line(t):
    print(f"\n=== {t} ===", flush=True)


p = harness.Platform()
try:
    p.start()
    line("create a short-lived preview (ttl=8s)")
    pv = p.create(ttl=8, label="demo/renew")
    pid, url = pv["pid"], pv["url"]
    print("preview:", json.dumps(
        {k: pv[k] for k in ("id", "port", "pid", "state", "expires_text",
                            "remaining_text", "url")}, ensure_ascii=False))

    line("renew +15s while running")
    st, body = p.extend(pv["id"], 15)
    print("HTTP", st, "new expires:", body["preview"]["expires_text"],
          "remaining:", body["preview"]["remaining_text"])
    assert st == 200 and body["preview"]["pid"] == pid

    line("sample page /api/state reflects the new deadline")
    p.wait_until(lambda: harness.http("GET", url + "api/state")[1][
        "expires_at"] >= pv["expires_at"] + 14, what="sample adopts deadline")
    print(harness.http("GET", url + "api/state")[1])

    line("bad inputs are rejected with 400")
    for bad in (0, -3, 2.0, "xx"):
        st, body = p.extend(pv["id"], bad)
        print(f"seconds={bad!r} -> HTTP {st}: {body.get('error')}")
        assert st == 400

    line("pause the manager, then renew across the original deadline")
    print(p.stop_manager()[1])
    p.wait_until(lambda: p.state()["manager"]["alive"] is False,
                 what="manager offline")
    old_exp = p.preview(pv["id"])["expires_at"]
    st, body = p.extend(pv["id"], 12)
    print("renew while manager down -> HTTP", st,
          body["preview"]["expires_text"])
    assert st == 200
    new_exp = body["preview"]["expires_at"]

    line("sleep past the ORIGINAL deadline; preview must still serve")
    time.sleep(max(0.3, old_exp - time.time()) + 1.0)
    st, sample = harness.http("GET", url + "api/state")
    print("after old deadline -> HTTP", st, "pid", sample["pid"],
          "remaining", round(sample["remaining_seconds"], 1), "s")
    assert st == 200 and sample["pid"] == pid

    line("resume the manager; it reclaims at the NEW deadline only")
    print(p.start_manager()[1])
    p.wait_until(lambda: p.state()["manager"]["alive"], what="manager online")
    done = p.preview_until(pv["id"], lambda x: x["state"] == "exited",
                           timeout=40, what="reclaim at new deadline")
    print("final:", json.dumps({k: done[k] for k in (
        "state", "reason", "expires_text", "claimed")}, ensure_ascii=False))
    assert done["reason"] == "expired"
    assert abs(done["expires_at"] - new_exp) < 1.5
    assert harness.wait_free(done["port"])
    print("\nMANUAL DEMO OK")
finally:
    p.shutdown()
