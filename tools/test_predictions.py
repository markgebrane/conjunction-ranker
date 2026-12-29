#!/usr/bin/env python3
"""Tests for tools/archive_predictions.py and tools/evaluate_predictions.py.
Run:  python tools/test_predictions.py   (needs numpy, scipy, sgp4, pyarrow; also needs build_passes.py,
append_elsets.py and test_passes.py from the same folder)"""
import copy, json, os, shutil, sys, tempfile
from datetime import datetime, timezone, timedelta

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_passes as B
import append_elsets as AE
import archive_predictions as AR
import evaluate_predictions as EV
import test_passes as TP

T0 = TP.T0
H = 3600


def utc(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def tmpdir():
    return tempfile.mkdtemp(prefix="predtest_")


def make_doc(n=300, seed=3):
    rng = np.random.default_rng(seed)
    objs = [TP.make_obj(k, rng.uniform(530, 560), rng.choice([53.0, 70.0, 97.6, 43.0]), rng.uniform(0, 360), rng.uniform(0, 360))
            for k in range(n)]
    for k, o in enumerate(objs):
        o["cls"] = "starlink" if k % 2 else "active"
    return {"generated_utc": T0.strftime("%Y-%m-%dT%H:%M:%SZ"), "objects": objs}


def test_archive_basics():
    doc = make_doc()
    out = B.build(doc, hours=3.0, step=20.0, t0=T0, max_miss=25.0, top_k=10 ** 6, log=lambda *_: None)
    rows, problems = AR.build_rows(out, doc)
    assert not problems, problems
    assert len(rows) == out["pairs"], (len(rows), out["pairs"])          # a pair is counted once, not once per object
    assert all(r["a"] < r["b"] for r in rows)
    assert all(r["epoch_a"] > 0 and r["epoch_b"] > 0 for r in rows)
    assert not any(r["trunc"] for r in rows)
    # a full per-object list marks its pairs as possibly truncated
    out6 = B.build(doc, hours=3.0, step=20.0, t0=T0, max_miss=25.0, top_k=1, log=lambda *_: None)
    rows6, _ = AR.build_rows(out6, doc)
    assert any(r["trunc"] for r in rows6) and len(rows6) <= len(rows)
    # refuses passes that were computed from different element sets
    bad = copy.deepcopy(doc); bad["generated_utc"] = "2020-01-01T00:00:00Z"
    _, problems = AR.build_rows(out, bad)
    assert problems and "sats" in problems[0]
    d = tmpdir()
    p = AR.write(rows, out, doc, d)
    assert os.path.basename(p) == "pred-20261223T060000Z.parquet", p
    P, meta = EV.load_predictions(d)
    assert len(P["a"]) == len(rows) and meta["t0_utc"] == out["t0_utc"] and meta["source"].startswith("CelesTrak")
    assert abs(P["miss"] - np.array([r["miss_kms"] if False else r["miss_km"] for r in rows])).max() < 1e-4
    P2, _ = EV.load_predictions(d)                                        # same run archived twice counts once
    AR.write(rows, out, doc, d)
    P3, _ = EV.load_predictions(d)
    assert len(P3["a"]) == len(P2["a"])
    shutil.rmtree(d)
    print(f"ok archive: {len(rows)} passes, one row per pair, refuses mismatched inputs, a rerun does not double")


def test_clusters_and_bins():
    a = np.array([1, 1, 1, 2, 1]); b = np.array([2, 2, 2, 3, 2]); t = np.array([1000, 1500, 9000, 1000, 1200])
    ev = EV.cluster_events(a, b, t, tol_s=900)
    assert ev[0] == ev[1] == ev[4] and ev[2] != ev[0] and ev[3] != ev[0], ev
    assert EV.lead_bin(np.array([0.0, 2.99, 3.0, 23.9, 24.0, 24.5])).tolist() == [0, 0, 1, 7, 7, 7]
    print("ok events are clustered by pair and time, lead bins")


def survival_scenario():
    """60 events at 9.5 h after the first run. Runs every 3 h. 40 are listed by every run, 20 stop after the second."""
    base = int(T0.timestamp())
    objs = [{"NORAD_CAT_ID": 1000 + k, "EPOCH": utc(base - 7200).replace("Z", ""), "cls": "starlink" if k % 2 else "active"} for k in range(260)]
    d = tmpdir()
    for run, hh in enumerate([0, 3, 6, 9]):
        t0 = base + hh * H
        sats = {"generated_utc": utc(t0), "objects": objs}
        p = {}
        for e in range(60):
            if e >= 40 and hh >= 6:
                continue                                                  # vanished: not listed in the last two runs
            miss = {0: 3.0, 3: 2.5, 6: 2.2, 9: 2.0}[hh]
            tca = base + int(9.5 * H) + e * 10
            a, b = 1000 + e, 1070 + e
            p.setdefault(str(a), []).append([b, tca, miss, 7.0]); p.setdefault(str(b), []).append([a, tca, miss, 7.0])
        for j in range(20):
            # a pair that meets twice: the early run lists the first pass, the late runs list a closer second pass
            a, b = 1200 + j, 1230 + j
            tca = base + int(9.5 * H) + j * 10 + 5 if hh < 6 else base + int(12.5 * H) + j * 10
            miss = 3.0 if hh < 6 else 1.0
            p.setdefault(str(a), []).append([b, tca, miss, 7.0]); p.setdefault(str(b), []).append([a, tca, miss, 7.0])
        passes = {"t0_utc": utc(t0), "generated_utc": utc(t0), "sats_generated_utc": utc(t0), "window_h": 24, "max_miss_km": 5.0,
                  "top_k": 6, "objects": 260, "p": p}
        rows, problems = AR.build_rows(passes, sats)
        assert not problems
        AR.write(rows, passes, sats, d)
    return d


def test_survival():
    d = survival_scenario()
    rep = EV.evaluate(d, None, log=lambda *_: None)
    # 60 plain events + 20 pairs that meet twice (40 events); 20 of the 100 are displaced by a closer pass of their pair
    assert rep["events"] == 100 and rep["events_judged"] == 100 and rep["events_displaced"] == 20, rep
    assert rep["events_listed_in_last_run"] == 40 + 20, rep
    by = {e["lead"]: e for e in rep["bins"]}
    e = by["9-12 h"]                      # run 0 only: the 60 plain events; displaced ones are left out, not counted as lost
    assert e["survival_n"] == 60 and abs(e["still_listed_share"] - 40 / 60) < 1e-9, e
    e = by["6-9 h"]                       # run 3 for the plain events, run 6 for the 20 second passes (all survive)
    assert e["survival_n"] == 80 and abs(e["still_listed_share"] - 60 / 80) < 1e-9, e
    # survivors only: 9-12 h: 40 rows moved 3.0 -> 2.0 km. 6-9 h: 40 rows moved 2.5 -> 2.0 (0.5 km), 20 second passes did not move (0 km)
    assert abs(by["9-12 h"]["moved_miss_km"]["median"] - 1.0) < 1e-6 and abs(by["9-12 h"]["moved_miss_km"]["p90"] - 1.0) < 1e-6
    assert abs(by["6-9 h"]["moved_miss_km"]["median"] - 0.5) < 1e-6 and abs(by["6-9 h"]["moved_miss_km"]["p90"] - 0.5) < 1e-6
    assert by["9-12 h"]["moved_tca_s"]["median"] == 0.0
    assert rep["coverage"]["scored"] == 0, rep["coverage"]                 # no element sets given: nothing is scored
    # an event too recent to have had a final run is not judged
    shutil.rmtree(d)
    print("ok survival: 40 of 60 still listed, and how far the miss moved, are reported correctly")


def build_runs(doc, run_hours, pred_dir, hours=4.0):
    for k in run_hours:
        t0 = T0 + timedelta(hours=k)
        out = B.build(doc, hours=hours, step=20.0, t0=t0, max_miss=25.0, top_k=10 ** 6, log=lambda *_: None)
        rows, problems = AR.build_rows(out, doc)
        assert not problems, problems
        AR.write(rows, out, doc, pred_dir)


def test_same_elements_are_stable():
    doc = make_doc()
    d = tmpdir()
    build_runs(doc, range(0, 6), d)
    rep = EV.evaluate(d, None, ref_max_lead_h=1.5, log=lambda *_: None)
    assert rep["events_judged"] >= 40, rep["events_judged"]
    judged = [e for e in rep["bins"] if "still_listed_share" in e]
    assert judged, rep["bins"]
    for e in judged:
        assert e["still_listed_share"] >= 0.95, e
        if "moved_miss_km" in e:
            assert e["moved_miss_km"]["p90"] < 0.1 and e["moved_tca_s"]["p90"] < 1.0, e
    print(f"ok identical element sets give identical predictions at every lead ({rep['events_judged']} events judged)")
    return d, doc


def test_realised_miss_matches_independent_computation(d, doc):
    # later element sets: the same orbits, mean anomaly nudged by about 2.4 km along the track, epoch 60 s newer
    rng = np.random.default_rng(11)
    new = copy.deepcopy(doc)
    for o in new["objects"]:
        dt = 60.0
        o["EPOCH"] = (T0 - timedelta(hours=2) + timedelta(seconds=dt)).strftime("%Y-%m-%dT%H:%M:%S.000000")
        o["MEAN_ANOMALY"] = (o["MEAN_ANOMALY"] + o["MEAN_MOTION"] * 360.0 * dt / 86400.0 + rng.normal(0, 0.02)) % 360.0
    new["generated_utc"] = T0.strftime("%Y-%m-%dT%H:%M:%SZ")
    ed = tmpdir()
    n = AE.append(new, os.path.join(ed, "seen"), ed, max_age_h=None)
    assert n == len(new["objects"]), n
    rep = EV.evaluate(d, ed, ref_max_lead_h=1.5, thresholds=(5.0, 10.0), log=lambda *_: None)
    cov = rep["coverage"]
    assert cov["scored"] >= 30, cov
    assert cov["scored"] + cov["no_newer_elset"] + cov["sgp4_failed"] + cov["no_epoch"] == cov["events_judged"], cov
    # independent truth: the passes job run directly on the later element sets
    truth = B.build(new, hours=10.0, step=20.0, t0=T0, max_miss=25.0, top_k=10 ** 6, log=lambda *_: None)
    tp = TP.pairs_from_output(truth)
    P, _ = EV.load_predictions(d)
    ev = EV.cluster_events(P["a"], P["b"], P["tca"], 900)
    # recompute the realised miss the way the evaluator does and compare, event by event
    elsets = EV.load_elsets(ed, set(P["a"].tolist()) | set(P["b"].tolist()))
    checked, worst = 0, 0.0
    for e_id in np.unique(ev):
        rows = np.flatnonzero(ev == e_id)
        r = rows[np.argmin((P["tca"] - P["t0"])[rows])]
        a, b, tca = int(P["a"][r]), int(P["b"][r]), float(P["tca"][r])
        ia = EV.pick_elset(elsets, a, tca, float(P["ea"][r]), 12 * H); ib = EV.pick_elset(elsets, b, tca, float(P["eb"][r]), 12 * H)
        if ia is None or ib is None:
            continue
        res = EV.realised(EV.make_satrec(a, float(elsets[a][0][ia]), elsets[a][1], ia),
                          EV.make_satrec(b, float(elsets[b][0][ib]), elsets[b][1], ib), tca)
        key = tuple(sorted((a, b)))
        if res is None or key not in tp:
            continue
        d_truth, t_truth, _ = tp[key]
        if abs((tca + res[0]) - (T0.timestamp() + t_truth)) > 300:        # a different pass of the same pair
            continue
        worst = max(worst, abs(res[1] - d_truth))
        checked += 1
    assert checked >= 20, checked
    assert worst < 0.05, worst
    # the errors themselves are of the size that was put in (a few km), not zero and not huge
    errs = [e["abs_miss_error_km"]["median"] for e in rep["bins"] if "abs_miss_error_km" in e]
    assert errs and 0.3 < np.median(errs) < 15.0, errs
    for e in rep["bins"]:
        if "realised_under_5_km" in e:
            assert 0.0 <= e["realised_under_5_km"] <= e["realised_under_10_km"] <= 1.0
    shutil.rmtree(ed)
    print(f"ok realised miss agrees with an independent run on {checked} events (worst {worst:.4f} km); "
          f"median miss error {np.median(errs):.2f} km")


def test_no_newer_elset_means_no_score(d, doc):
    ed = tmpdir()
    AE.append(doc, os.path.join(ed, "seen"), ed, max_age_h=None)              # only the element sets the predictions used
    rep = EV.evaluate(d, ed, ref_max_lead_h=1.5, log=lambda *_: None)
    assert rep["coverage"]["scored"] == 0 and rep["coverage"]["no_newer_elset"] == rep["coverage"]["events_judged"], rep["coverage"]
    for e in rep["bins"]:
        assert "abs_miss_error_km" not in e and e["scored_n"] == 0
    shutil.rmtree(ed)
    print("ok an element set that is not newer than the prediction's is never used to score it")


def test_report_prints():
    d = survival_scenario()
    rep = EV.evaluate(d, None, log=lambda *_: None)
    text = EV.fmt(rep)
    assert "still listed" in text and "not ground truth" in text and "precision, not recall" in text
    assert EV.evaluate(tmpdir(), None) is None
    shutil.rmtree(d)
    print("ok the report prints its own limits; an empty folder is reported, not crashed on")



def test_crowded_lists_are_not_counted_as_failures():
    import tempfile, pyarrow as pa, pyarrow.parquet as pq
    H = 3600
    T0 = 1_800_000_000
    d = tempfile.mkdtemp()

    def write(run, rows):
        cols = {k: [] for k in ("a", "b", "tca", "t0", "miss_km", "vrel_kms", "epoch_a", "epoch_b", "cls_a", "cls_b", "trunc")}
        for a, b, tca in rows:
            for k, v in (("a", a), ("b", b), ("tca", tca), ("t0", T0 + run * 3 * H), ("miss_km", 3.0), ("vrel_kms", 10.0),
                         ("epoch_a", T0 - H), ("epoch_b", T0 - H), ("cls_a", "debris"), ("cls_b", "debris"), ("trunc", False)):
                cols[k].append(v)
        t = pa.table(cols).replace_schema_metadata({"top_k": "2", "window_h": "24"})
        pq.write_table(t, f"{d}/pred-{run:02d}.parquet")

    tca = T0 + 8 * H
    ev = [(1000 + i, 2000 + i, tca) for i in range(100)]
    w2 = [e for e in ev[:70]]                          # 70 still listed in the final run
    crowd = []
    for i in range(70, 90):                            # 20 vanished with a full list in the final run
        crowd += [(1000 + i, 5000 + 2 * i, T0 + 20 * H), (1000 + i, 5001 + 2 * i, T0 + 21 * H)]
    write(0, ev); write(1, ev); write(2, w2 + crowd)
    r = EV.evaluate(d, None, log=lambda *a: None)
    assert r["events_crowded"] == 20, r["events_crowded"]
    b = [x for x in r["bins"] if x["lead"].startswith("6")][0]
    assert b["survival_n"] == 80 and abs(b["still_listed_share"] - 70 / 80) < 1e-9, b
    print("ok a pass missing from a full list is not counted as a failed prediction (87.5% not 70%)")

def test_pair_class_split_partitions_the_table():
    d = survival_scenario()
    quiet = lambda *_: None
    full = EV.evaluate(d, None, log=quiet)
    parts = {k: EV.evaluate(d, None, log=quiet, only=k) for k in EV.PAIR_CLASSES}
    for i, e in enumerate(full["bins"]):
        for key in ("judged", "survival_n", "scored_n"):
            assert e[key] == sum(q["bins"][i][key] for q in parts.values()), (e["lead"], key)
    assert all(q["bins"][i]["judged"] == 0 for q in [parts["involves-debris"]] for i in range(len(full["bins"])))
    assert parts["starlink-starlink"]["bins"][3]["judged"] > 0 and parts["other-payload"]["bins"][3]["judged"] > 0
    try:
        EV.evaluate(d, None, log=quiet, only="nonsense"); assert False
    except ValueError:
        pass
    cp = full["coverage_by_pair_class"]
    assert sum(v["events_judged"] for v in cp.values()) == full["events_judged"], cp
    assert "RESTRICTED TO" in EV.fmt(parts["starlink-starlink"]) and "RESTRICTED TO" not in EV.fmt(full)
    shutil.rmtree(d)
    print("ok splitting by pair class: the three tables add up to the whole one")


def test_epoch_diagnostic_and_min_newer(d, doc):
    rng = np.random.default_rng(11)
    new = copy.deepcopy(doc)
    for o in new["objects"]:
        dt = 60.0
        o["EPOCH"] = (T0 - timedelta(hours=2) + timedelta(seconds=dt)).strftime("%Y-%m-%dT%H:%M:%S.000000")
        o["MEAN_ANOMALY"] = (o["MEAN_ANOMALY"] + o["MEAN_MOTION"] * 360.0 * dt / 86400.0 + rng.normal(0, 0.02)) % 360.0
    new["generated_utc"] = T0.strftime("%Y-%m-%dT%H:%M:%SZ")
    ed = tmpdir()
    AE.append(new, os.path.join(ed, "seen"), ed, max_age_h=None)
    quiet = lambda *_: None
    r0 = EV.evaluate(d, ed, ref_max_lead_h=1.5, log=quiet)
    r_same = EV.evaluate(d, ed, ref_max_lead_h=1.5, log=quiet, min_newer_h=0.0)
    assert r0["coverage"] == r_same["coverage"] and r0["coverage"]["scored"] >= 30, r0["coverage"]
    dg = r0["epoch_diag"]
    assert sum(v["scored_events"] for v in dg.values()) == r0["coverage"]["scored"], dg
    for v in dg.values():
        if v["scored_events"]:
            assert 0.01 < v["newer_gap_min_h"]["median"] < 0.03 and 0.01 < v["newer_gap_max_h"]["median"] < 0.03, v   # 60 s newer
            assert v["used_age_h_scored"]["median"] > 0, v
    r1 = EV.evaluate(d, ed, ref_max_lead_h=1.5, log=quiet, min_newer_h=0.5)      # nothing is 30 min newer: nothing scored
    assert r1["coverage"]["scored"] == 0 and r1["coverage"]["no_newer_elset"] == r1["coverage"]["events_judged"], r1["coverage"]
    assert "AT LEAST 0.5 h NEWER" in EV.fmt(r1) and "element-set diagnostics" in EV.fmt(r0) and "AT LEAST" not in EV.fmt(r0)
    shutil.rmtree(ed)
    print("ok element-set diagnostics are reported, and --min-newer-h drops scorings from sets that are barely newer")


def test_vrel_filter_partitions_the_table():
    d = survival_scenario()                       # every row has a relative speed of 7.0 km/s
    quiet = lambda *_: None
    full = EV.evaluate(d, None, log=quiet)
    slow = EV.evaluate(d, None, log=quiet, vrel_max=7.5)
    fast = EV.evaluate(d, None, log=quiet, vrel_min=7.5)
    none = EV.evaluate(d, None, log=quiet, vrel_min=8.0)
    for i, e in enumerate(full["bins"]):
        for key in ("judged", "survival_n", "scored_n"):
            assert e[key] == slow["bins"][i][key] + fast["bins"][i][key], (e["lead"], key)
            assert fast["bins"][i][key] == 0 and none["bins"][i][key] == 0, (e["lead"], key)
    assert sum(e["judged"] for e in slow["bins"]) > 0
    g = [v["vrel_kms"] for v in full["epoch_diag"].values() if v["vrel_kms"]]
    assert g and all(abs(v["median"] - 7.0) < 1e-6 for v in g), g
    assert "RELATIVE SPEED from 7.5 km/s" in EV.fmt(fast) and "below 7.5 km/s" in EV.fmt(slow) and "RELATIVE SPEED" not in EV.fmt(full)
    shutil.rmtree(d)
    print("ok the relative-speed filter splits the table without losing or double counting a pass")


def test_age_gate_partitions_the_table():
    d = survival_scenario()               # element sets are 2 h old at the first run: about 11.5 h old at the pass
    quiet = lambda *_: None
    full = EV.evaluate(d, None, log=quiet)
    ins = EV.evaluate(d, None, log=quiet, gate="inside")
    out = EV.evaluate(d, None, log=quiet, gate="outside")
    for i, e in enumerate(full["bins"]):
        for key in ("judged", "survival_n", "scored_n"):
            assert e[key] == ins["bins"][i][key] and out["bins"][i][key] == 0, (e["lead"], key)
    tight = EV.evaluate(d, None, log=quiet, gate="inside", gate_asset_d=0.4)       # 0.4 d = 9.6 h: now everything is outside
    wide_out = EV.evaluate(d, None, log=quiet, gate="outside", gate_asset_d=0.4)
    for i, e in enumerate(full["bins"]):
        for key in ("judged", "survival_n", "scored_n"):
            assert tight["bins"][i][key] == 0 and wide_out["bins"][i][key] == e[key], (e["lead"], key)
    assert all(v["inside_gate_share"] == 1.0 for v in full["epoch_diag"].values() if v["inside_gate_share"] is not None)
    assert all(v["inside_gate_share"] == 0.0 for v in tight["epoch_diag"].values() if v["inside_gate_share"] is not None)
    assert "INSIDE THE AGE GATE" in EV.fmt(ins) and "OUTSIDE THE AGE GATE" in EV.fmt(out) and "AGE GATE (" not in EV.fmt(full)
    try:
        EV.evaluate(d, None, log=quiet, gate="sideways"); assert False
    except ValueError:
        pass
    shutil.rmtree(d)
    print("ok the age-gate filter splits the table into inside and outside without losing a pass")


if __name__ == "__main__":
    test_clusters_and_bins()
    test_survival()
    test_report_prints()
    test_archive_basics()
    d, doc = test_same_elements_are_stable()
    test_realised_miss_matches_independent_computation(d, doc)
    test_no_newer_elset_means_no_score(d, doc)
    test_epoch_diagnostic_and_min_newer(d, doc)
    shutil.rmtree(d)
    test_crowded_lists_are_not_counted_as_failures()
    test_pair_class_split_partitions_the_table()
    test_vrel_filter_partitions_the_table()
    test_age_gate_partitions_the_table()
    print("ALL OK")
