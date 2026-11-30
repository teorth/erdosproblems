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
