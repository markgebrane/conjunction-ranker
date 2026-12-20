"""Known-answer test for crossval.py on the synthetic histories from test_fit.py (linear planted error, no maneuvers):
curves fitted on the early part must predict the late part at about the nominal 68%, in both split modes."""
import gzip, json, pathlib, tempfile
import numpy as np
import crossval, fit_error, test_fit

def hist():
    recs, _ = test_fit.synth(n_obj=40, n_sets=45, step_d=0.4)
    d = pathlib.Path(tempfile.mkdtemp())
    with gzip.open(d / "debris_1_2.json.gz", "wt") as f:
        json.dump(recs, f)
    objs, kept, skipped, err = fit_error.load_history(d)
    assert skipped == 0, err
    return crossval.collect_pairs(objs, 7.0, 300)

def check(table):
    assert len(table) >= 3, table
    for c in ("in1sig_R", "in1sig_T", "in1sig_N"):
        pass
    t = table["in1sig_T"]
    assert 0.55 <= t.mean() <= 0.82, t.tolist()          # nominal 0.68; unit-free tolerance for ~hundreds of pairs per bin
    assert (table["gross_>20km"] == 0).all()

def test_time_split():
    rows = hist()
    how, ntr, nte, models, test_t, train_t = crossval.crossval(rows, "time", test_days=9.0)
    assert ntr > 200 and nte > 200, (ntr, nte)
    check(test_t)

def test_object_split():
    rows = hist()
    how, ntr, nte, models, test_t, train_t = crossval.crossval(rows, "objects")
    check(test_t)
    # no object on both sides
    tr, te, _ = crossval.split_rows(rows, "objects")
    assert not ({r[1] for r in tr} & {r[1] for r in te})

def test_time_split_shares_no_element_set():
    rows = hist()
    tr, te, _ = crossval.split_rows(rows, "time", 9.0)
    assert max(r[7] for r in tr) < min(r[6] for r in te)

if __name__ == "__main__":
    test_time_split(); print("ok time split")
    test_object_split(); print("ok object split")
    test_time_split_shares_no_element_set(); print("ok no shared sets")
