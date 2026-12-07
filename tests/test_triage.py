#!/usr/bin/env python3
"""Offline checks of the pure parts of scripts/triage.py."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import triage


def test_field_changes_ignores_the_derived_status():
    old = {"7": {"number": "7", "oeis": ["possible"], "status": {"state": "open"}}}
    new = {"7": {"number": "7", "oeis": ["A000001"], "status": {"state": "solved"}}}
    assert triage.field_changes(old, new) == {"7": {"oeis": (["possible"], ["A000001"])}}
    assert triage.field_changes(old, old) == {}


def test_fc_main_theorems_only():
    lean = '''
@[category research solved, AMS 5, formal_proof using lean4 at
  "https://github.com/a/b/blob/abc/P.lean#L10"]
theorem erdos_9.parts.i : True := sorry

@[category research solved, AMS 5]
theorem erdos_9.parts.ii : True := sorry

@[category research solved, AMS 5, formal_proof using lean4 at "https://x/y.lean"]
theorem erdos_9.variants.easy : True := sorry
'''
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "FormalConjectures" / "ErdosProblems"
        d.mkdir(parents=True)
        (d / "9.lean").write_text(lean, encoding="utf-8")
        rec = triage.fc_main_proofs(tmp)["9"]
    assert rec["urls"] == ["https://github.com/a/b/blob/abc/P.lean#L10"]
    assert rec["complete"] is False          # part ii has no proof; the variant is ignored
    assert rec["category"] == "research solved"


def test_same_proof_ignores_line_anchors():
    assert triage.same_proof("https://g/x.lean#L1", "https://g/x.lean#L9-L12")
    assert not triage.same_proof("https://g/x.lean", "https://g/y.lean")


def test_report_text_cannot_ping_or_close_the_code_block():
    s = triage.safe("ping @someone ``` done")
    assert "```" not in s and "@s" not in s


def test_issue_titles_name_their_problem():
    for title, want in [("867: values of the maximal subset", ["867"]),
                        ("Problem 531: computational record", ["531"]),
                        ("#864: complete extremizer populations", ["864"]),
                        ("Erdős problem 643 (t = 3): small values", ["643"]),
                        ("Some problems with a theoretical attack strategy", [])]:
        assert triage.PROB.findall(title) == want, title


def test_palomar_check_needs_an_id_and_is_offline_safe():
    assert triage.palomar_check("1220", {"url": "https://github.com/a/b"}, {}, False) == (False, None)
    ok, note = triage.palomar_check(
        "1220", {"url": "https://github.com/a/b", "note": "PALOMAR-2026-09-26-000001"}, {}, True)
    assert not ok and "offline" in note


def test_plan_acts_only_on_the_mechanical_buckets():
    prs = [{"number": i, "kind": k, "head": "abc", "notes": []}
           for i, k in enumerate(["OEIS", "LEAN-FC", "LANDED", "DUPLICATE",
                                  "REVIEW", "BLOCKED", "HELD"])]
    assert [(v, r["kind"]) for v, r in triage.plan(prs)] == [
        ("merge", "OEIS"), ("merge", "LEAN-FC"), ("close", "LANDED"), ("close", "DUPLICATE")]


def test_dry_run_changes_nothing():
    steps = [("merge", {"number": 1, "kind": "OEIS", "head": "abcdef0123", "notes": []}),
             ("close", {"number": 2, "kind": "LANDED", "head": "x", "notes": []})]
    lines, merged = triage.apply_plan("nobody/nothing", steps, apply=False)
    assert merged == 0 and lines == ["would merge #1 (OEIS) at abcdef01",
                                     "would close #2 (LANDED)"]


def test_both_lean_proof_tags_count_but_not_other_systems():
    attr = '@[category research solved, formal_proof using %s at "https://x/p.lean"]'
    assert triage.PROOF.search(attr % "lean4")
    assert triage.PROOF.search(attr % "formal_conjectures")
    assert not triage.PROOF.search(attr % "other_system")
