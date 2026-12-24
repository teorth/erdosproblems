#!/usr/bin/env python3
"""Offline checks of the pure parts of scripts/triage.py."""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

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


def _triage_repo(tmp_path, monkeypatch, main_oeis, prs):
    """Run triage_prs over real git branches.  `prs` maps a PR number to
    (oeis list for problem 1, extra files, gh fields)."""
    repo = tmp_path / "repo"
    root = Path(__file__).resolve().parents[1]
    for name in ("scripts/validate.py", "scripts/derive_status.py",
                 "schema/problems.schema.json"):
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / name, repo / name)

    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
                       cwd=repo, check=True, capture_output=True)

    def write(oeis):
        row = {"number": "1", "prize": "no",
               "informal_status": {"state": "open", "last_update": "2026-01-01"},
               "formal_status": {"state": "unformalized"},
               "status": {"state": "open", "last_update": "2026-01-01"},
               "formalized": {"state": "no", "last_update": "2026-01-01"},
               "oeis": oeis, "tags": ["number theory"]}
        (repo / "data").mkdir(exist_ok=True)
        (repo / "data" / "problems.yaml").write_text(
            yaml.safe_dump([row], sort_keys=False), encoding="utf-8")

    git("init", "-q", "-b", "main")
    write(main_oeis)
    git("add", "-A")
    git("commit", "-q", "-m", "main")
    git("remote", "add", "origin", str(repo))
    listing = []
    for n, (oeis, extra, meta) in prs.items():
        git("checkout", "-q", "-b", "b%d" % n, "main")
        write(oeis)
        for name, text in extra.items():
            (repo / name).write_text(text, encoding="utf-8")
        git("add", "-A")
        git("commit", "-q", "--allow-empty", "-m", "pr")
        git("update-ref", "refs/pull/%d/head" % n, "HEAD")
        git("checkout", "-q", "main")
        listing.append(dict({"number": n, "title": "t", "createdAt": "2026-01-02",
                             "updatedAt": "2026-01-02", "isDraft": False,
                             "files": [{"path": p} for p in
                                       ["data/problems.yaml", *extra]]}, **meta))
    real_sh = triage.sh
    monkeypatch.setattr(triage, "ROOT", repo)
    monkeypatch.setattr(triage, "sh", lambda args, cwd=repo: real_sh(args, cwd))
    monkeypatch.setattr(triage, "gh_json", lambda args: listing)
    monkeypatch.setattr(triage, "oeis_backlinks", lambda *a: True)
    text = (repo / "data" / "problems.yaml").read_text(encoding="utf-8")
    out = triage.triage_prs("o/r", text, triage.load(text), {}, False, set())
    return {r["number"]: r["kind"] for r in out}


def test_oeis_bucket_only_takes_pure_additions(tmp_path, monkeypatch):
    kinds = _triage_repo(tmp_path, monkeypatch, ["A000001", "possible"], {
        1: (["A000001", "A000002"], {}, {}),     # adds an id, drops 'possible'
        2: (["possible"], {}, {}),               # deletes a linked id
        3: (["A000003"], {}, {}),                # swaps one id for another
        4: (["A000001", "possible", "submitted"], {}, {}),   # no id added
        5: (["A000001"], {}, {}),                # only drops 'possible'
    })
    assert kinds == {1: "OEIS", 2: "REVIEW", 3: "REVIEW", 4: "REVIEW", 5: "REVIEW"}


def test_landed_does_not_cover_a_pr_with_other_changes(tmp_path, monkeypatch):
    kinds = _triage_repo(tmp_path, monkeypatch, ["A000001"], {
        1: (["A000001"], {}, {}),
        2: (["A000001"], {"scripts/new.py": "x = 1\n"}, {}),
    })
    assert kinds == {1: "LANDED", 2: "BLOCKED"}


def test_duplicate_needs_a_usable_original_and_nothing_extra(tmp_path, monkeypatch):
    new = ["A000001", "A000002"]
    kinds = _triage_repo(tmp_path, monkeypatch, ["A000001"], {
        1: (new, {}, {"isDraft": True}),
        2: (new, {}, {}),                                   # not a copy of a draft
        3: (new, {}, {}),                                   # a true duplicate of #2
        4: (new, {"scripts/new.py": "x = 1\n"}, {}),       # carries more than #2
    })
    assert kinds == {1: "BLOCKED", 2: "OEIS", 3: "DUPLICATE", 4: "BLOCKED"}
