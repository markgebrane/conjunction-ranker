import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(__file__))
import should_fetch as s

def w(d, gen):
    p = os.path.join(d, "p.json")
    json.dump({"generated_utc": gen}, open(p, "w"))
    return p

with tempfile.TemporaryDirectory() as d:
    p = w(d, "2026-12-24T10:00:00Z")
    assert s.main([p, "--now", "2026-12-24T10:30:00Z"]) == 10; print("ok 30 min old: skip")
    assert s.main([p, "--now", "2026-12-24T11:59:00Z"]) == 10; print("ok 119 min old: skip")
    assert s.main([p, "--now", "2026-12-24T12:01:00Z"]) == 0; print("ok 121 min old: fetch")
    assert s.main([p, "--now", "2026-12-24T13:00:00Z"]) == 0; print("ok 3 h old: fetch")
    assert s.main([os.path.join(d, "none.json")]) == 0; print("ok missing file: fetch")
    open(os.path.join(d, "bad.json"), "w").write("{")
    assert s.main([os.path.join(d, "bad.json")]) == 0; print("ok unreadable file: fetch")
    q = w(d, "2026-12-24T14:00:00Z")
    assert s.main([q, "--now", "2026-12-24T13:00:00Z"]) == 10; print("ok clock skew (future stamp): skip")
print("ALL OK")
