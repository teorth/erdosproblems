#!/usr/bin/env python3
r"""Triage the open pull requests and issues, and run the housekeeping checks.

Written for the scheduled maintenance pass (.github/workflows/maintenance.yml)
and usable locally.  By default it makes no changes: it reads the repository,
the GitHub API and a few public sites, and prints a report (optionally also as
JSON), including what it *would* do.  With --apply it also merges the OEIS and
LEAN-FC buckets (each merge pinned to the triaged commit) and closes LANDED and
DUPLICATE PRs, and nothing else.  A PR labelled "maintainer-review", or parked
in MAINTENANCE.md, is never acted on.  MAINTENANCE.md explains the buckets.

Pull requests are sorted from facts a submitter cannot assert -- which fields of
which entries the merged result changes, whether it merges, whether the result
validates, whether a new OEIS entry links back to the problem, whether
formal-conjectures links the same proof -- and never from the description.

  LANDED      merging it would change nothing; main already has it
  DUPLICATE   an older open PR makes the same change
  OEIS        only adds OEIS ids, each backlinking to its problem; merges and validates
  LEAN-FC     only sets formal_status, to a proof formal-conjectures links or a
              registered Palomar entry for that problem and repository
  REVIEW      needs a person: status, prize, tags, comments, code, or an OEIS
              id without a backlink, a Lean link formal-conjectures lacks, ...
  BLOCKED     draft, conflicting, failing validation, or stray files
  HELD        parked in MAINTENANCE.md's deferred queue

Usage:
  python scripts/triage.py [--json FILE] [--repo OWNER/NAME] [--offline]
                           [--fc PATH] [--apply]

Requires `gh` (authenticated) and git >= 2.38.  --offline skips the OEIS,
erdosproblems.com and formal-conjectures lookups.  --fc points at an existing
formal-conjectures checkout instead of making a sparse clone.
"""
import argparse
import collections
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
REPO = "teorth/erdosproblems"
DATA = "data/problems.yaml"
UA = {"User-Agent": "erdosproblems-maintenance-report"}
SOLVED = {"proved", "disproved", "solved"}
STALE_DAYS = 90


def sh(args, cwd=ROOT):
    p = subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return p.returncode, p.stdout


def gh_json(args):
    code, out = sh(["gh"] + args)
    try:
        return json.loads(out) if code == 0 and out.strip() else None
    except json.JSONDecodeError:
        return None


def load(text):
    rows = yaml.safe_load(text) or []
    return {str(r["number"]): r for r in rows if isinstance(r, dict) and "number" in r}


def http_get(url, timeout=30):
    try:
        import requests
        r = requests.get(url, headers=UA, timeout=timeout)
        return r.status_code, r.text
    except Exception as e:  # network trouble is reported, never fatal
        return None, str(e)


# ------------------------------------------------------------------ held list

HELD = re.compile(r"\*\*#(\d+)\*\*")


def held_numbers():
    """PRs/issues parked in MAINTENANCE.md: anything written **#N** in its
    deferred queue.  A hold must outlive the pass that made it, because GitHub
    recomputes mergeability and a parked branch can look mergeable later."""
    path = ROOT / "MAINTENANCE.md"
    if not path.exists():
        return set()
    text = path.read_text(encoding="utf-8")
    i = text.find("## Deferred queue")
    if i < 0:
        return set()
    j = text.find("\n## ", i + 4)
    return {int(n) for n in HELD.findall(text[i:j if j > 0 else len(text)])}


# -------------------------------------------------------- formal-conjectures

ATTR = re.compile(
    r"@\[(?P<attr>[^\]]*)\]\s*(?:\n\s*)*theorem\s+(?P<name>erdos_(?P<n>\d+)(?P<rest>[\w.]*))")
# Both tags are Lean: "lean4" is a standalone development, "formal_conjectures"
# a proof written inside a fork of formal-conjectures.  "other_system" (a
# non-Lean prover) does not count towards formal_status: Lean.
PROOF = re.compile(
    r'formal_proof\s+using\s+(?:lean4|formal_conjectures)\s+at\s*"(?P<url>[^"]+)"')


def fc_main_proofs(fc_root):
    """{problem: {"urls": [...], "complete": bool, "category": str}} for every
    formal-conjectures Erdős file.  Main theorems are erdos_N and
    erdos_N.parts.*; variants are ignored, as in issue #474."""
    out = {}
    d = Path(fc_root) / "FormalConjectures" / "ErdosProblems"
    if not d.is_dir():
        return out
    for f in d.glob("*.lean"):
        text = f.read_text(encoding="utf-8", errors="replace")
        mains = []
        for m in ATTR.finditer(text):
            rest = m.group("rest")
            if rest and not rest.startswith(".parts."):
                continue
            pm = PROOF.search(m.group("attr"))
            cat = re.search(r"category\s+([\w ]+?)(?:,|$)", m.group("attr"))
            mains.append((m.group("n"), pm.group("url") if pm else None,
                          cat.group(1).strip() if cat else ""))
        if not mains:
            continue
        n = mains[0][0]
        urls = [u for _, u, _ in mains if u]
        out[n] = {"urls": urls, "complete": all(u for _, u, _ in mains),
                  "category": mains[0][2]}
    return out


def fetch_fc(dest):
    code, _ = sh(["git", "clone", "-q", "--depth", "1", "--filter=blob:none", "--sparse",
                  "https://github.com/google-deepmind/formal-conjectures", str(dest)])
    if code:
        return False
    code, _ = sh(["git", "sparse-checkout", "set", "FormalConjectures/ErdosProblems"],
                 cwd=dest)
    return code == 0


PALOMAR_ID = re.compile(r"PALOMAR-\d{4}-\d\d-\d\d-\d{6}")
PALOMAR_DATA = "https://data.palomar-registry.org"


def palomar_check(number, fs, cache, offline):
    """Whether the new formal_status of problem `number` is backed by a
    registered Palomar entry: one named in its url or note, with status
    'registered', that names the problem (in its title, or as the declaration
    erdos_N / ErdosN in its full record: combined entries and entries titled by
    a conjecture's name do the latter), and whose source repository is the one
    the url links (or the url is the entry itself).  Checked at the registry,
    never from the PR's text.  Returns (ok, note)."""
    url, note = (fs or {}).get("url", "") or "", (fs or {}).get("note", "") or ""
    ids = sorted(set(PALOMAR_ID.findall(url + " " + note)))
    if not ids:
        return False, None
    if offline:
        return False, "Palomar %s not checked (offline)" % ", ".join(ids)
    for pid in ids:
        if pid not in cache:
            code, text = http_get("%s/versions/%s.json" % (PALOMAR_DATA, pid))
            entry, repo, record = None, None, ""
            try:
                entry = json.loads(text)["entries"][-1] if code == 200 else None
                if entry:
                    c2, t2 = http_get("%s/%s" % (PALOMAR_DATA, entry["path"]))
                    if c2 == 200:
                        record = t2
                        repo = (json.loads(t2).get("source") or {}).get("repository")
            except (ValueError, KeyError, IndexError, TypeError):
                entry = None
            cache[pid] = (entry, repo, record)
        entry, repo, record = cache[pid]
        if not entry or entry.get("status") != "registered":
            continue
        if not (re.search(r"(?<!\d)%s(?!\d)" % number, entry.get("title", ""))
                or re.search(r"[Ee]rdos_?%s(?!\d)" % number, record)):
            continue
        if pid in url or (repo and repo.lower() in url.lower()):
            return True, "Palomar %s registered" % pid
    return False, "Palomar %s: not registered, wrong problem, or url does not match" % ", ".join(ids)


def same_proof(a, b):
    """Two proof URLs name the same file at the same commit (line anchors aside)."""
    strip = lambda u: u.split("#", 1)[0].rstrip("/")
    return strip(a) == strip(b)


# ---------------------------------------------------------------- OEIS / site

def oeis_backlinks(aid, number, cache):
    """True/False whether OEIS entry aid links to erdosproblems.com/number;
    None if the lookup failed."""
    if aid not in cache:
        code, text = http_get("https://oeis.org/search?q=id:%s&fmt=json" % aid)
        cache[aid] = text if code == 200 else None
    text = cache[aid]
    if text is None:
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    entries = data if isinstance(data, list) else (data or {}).get("results") or []
    if not entries:
        return False
    blob = json.dumps(entries[0])
    return bool(re.search(r"erdosproblems\.com/(?:forum/thread/)?%s(?!\d)" % number, blob))


def page_edited(number, cache):
    """The date of the latest revision in a problem page's history, or None.
    A status change is normally held until the page reflects it, so a page
    edited after the PR was opened is the cue to re-read it."""
    if number not in cache:
        code, text = http_get("https://www.erdosproblems.com/history/%s" % number)
        dates = re.findall(r"\b20\d\d-\d\d-\d\d\b", text or "") if code == 200 else []
        cache[number] = max(dates) if dates else None
    return cache[number]


# ------------------------------------------------------------- validation

def validate(merged_yaml, base_yaml):
    """Run this checkout's validate.py on a candidate problems.yaml.  Only data
    from the PR is used; the scripts and schema come from main."""
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        for sub in ("scripts", "schema", "data"):
            (t / sub).mkdir()
        for name in ("scripts/validate.py", "scripts/derive_status.py",
                     "schema/problems.schema.json"):
            shutil.copyfile(ROOT / name, t / name)
        (t / DATA).write_text(merged_yaml, encoding="utf-8")
        (t / "base.yaml").write_text(base_yaml, encoding="utf-8")
        p = subprocess.run([sys.executable, str(t / "scripts/validate.py"),
                            "--base", str(t / "base.yaml")], cwd=t, capture_output=True,
                           text=True, encoding="utf-8", errors="replace",
                           env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        lines = [l for l in p.stdout.splitlines() if "[notice]" not in l]
        return p.returncode == 0, lines[-6:]


# ---------------------------------------------------------------- the diff

def field_changes(old, new):
    """{problem: {field: (old, new)}} between two parsed databases, ignoring
    the derived 'status' field."""
    out = {}
    for n in sorted(set(old) | set(new), key=lambda s: int(s) if s.isdigit() else 10**9):
        a, b = old.get(n, {}), new.get(n, {})
        if a == b:
            continue
        ch = {k: (a.get(k), b.get(k)) for k in set(a) | set(b)
              if k != "status" and a.get(k) != b.get(k)}
        out[n] = ch or {"status": (a.get("status"), b.get("status"))}
    return out


def oeis_ids(v):
    return {x for x in (v or []) if isinstance(x, str) and re.fullmatch(r"A\d{6}", x)}


# ---------------------------------------------------------------- PR triage

def triage_prs(repo, main_text, main_db, fc, offline, held):
    prs = gh_json(["pr", "list", "--repo", repo, "--state", "open", "--limit", "200",
                   "--json", "number,title,author,isDraft,mergeable,files,createdAt,"
                             "updatedAt,statusCheckRollup,headRefOid,labels"]) or []
    oeis_cache, page_cache, palomar_cache, seen = {}, {}, {}, {}
    out = []
    for p in sorted(prs, key=lambda p: p["number"]):
        n = p["number"]
        ref = "refs/triage/pr%d" % n
        sh(["git", "fetch", "-q", "-f", "origin", "pull/%d/head:%s" % (n, ref)])
        files = [f["path"] for f in p["files"]]
        data_only = files == [DATA]
        stray = [f for f in files if f != DATA] if DATA in files else []
        r = {"number": n, "title": p["title"], "author": (p.get("author") or {}).get("login", ""),
             "created": p["createdAt"][:10], "updated": p["updatedAt"][:10],
             "head": p.get("headRefOid", ""), "files": files, "notes": []}
        labels = {l["name"].lower() for l in p.get("labels") or []}
        code, tree = sh(["git", "merge-tree", "--write-tree", "HEAD", ref])
        conflict = code != 0
        tree = tree.split("\n", 1)[0].strip()
        changes = {}
        if DATA in files:
            if conflict:
                _, mb = sh(["git", "merge-base", "HEAD", ref])
                _, a = sh(["git", "show", "%s:%s" % (mb.strip(), DATA)])
                _, b = sh(["git", "show", "%s:%s" % (ref, DATA)])
                changes = field_changes(load(a), load(b))
            else:
                _, merged = sh(["git", "show", "%s:%s" % (tree, DATA)])
                changes = field_changes(main_db, load(merged))
                ok, tail = validate(merged, main_text)
                if not ok:
                    r["notes"].append("validate.py fails on the merged data: "
                                      + " / ".join(tail)[:300])
                r["valid"] = ok
        r["changes"] = {k: sorted(v) for k, v in changes.items()}
        fields = {f for ch in changes.values() for f in ch}

        # duplicates: same new value for the same field of the same entry
        sig = tuple(sorted((k, f, json.dumps(v[1], sort_keys=True, default=str))
                           for k, ch in changes.items() for f, v in ch.items()))
        # Closing needs an original that could itself be merged, and a copy that
        # carries nothing beyond it (the signature only covers the data).
        dup_of = seen.get(sig) if sig and data_only else None

        oeis_ok, lean_ok = None, None
        if fields == {"oeis"} and data_only:
            missing, unknown = [], []
            additive = True
            for k, ch in changes.items():
                added = oeis_ids(ch["oeis"][1]) - oeis_ids(ch["oeis"][0])
                removed = oeis_ids(ch["oeis"][0]) - oeis_ids(ch["oeis"][1])
                if removed:
                    additive = False
                    r["notes"].append("%s: removes %s" % (k, ", ".join(sorted(removed))))
                if not added:
                    additive = False
                    r["notes"].append("%s: adds no OEIS id" % k)
                if "possible" in (ch["oeis"][0] or []) and "possible" not in (ch["oeis"][1] or []):
                    r["notes"].append("%s: drops 'possible'" % k)
                for aid in sorted(added):
                    b = None if offline else oeis_backlinks(aid, k, oeis_cache)
                    (unknown if b is None else missing if not b else []).append("%s->%s" % (k, aid))
            if missing:
                r["notes"].append("no backlink to the problem: " + ", ".join(missing))
            if unknown:
                r["notes"].append("OEIS lookup failed: " + ", ".join(unknown))
            oeis_ok = additive and not missing and not unknown
        if fields == {"formal_status"} and data_only:
            lean_ok = True
            for k, ch in changes.items():
                fs = ch["formal_status"][1] or {}
                url = fs.get("url", "")
                rec = fc.get(k)
                if rec and rec["urls"] and rec["complete"] and any(
                        same_proof(url, u) for u in rec["urls"]):
                    continue                                   # formal-conjectures links it
                ok, pnote = palomar_check(k, fs, palomar_cache, offline)
                if ok:
                    r["notes"].append("%s: %s" % (k, pnote))
                    continue                                   # a registered Palomar entry
                lean_ok = False
                if not rec or not rec["urls"]:
                    r["notes"].append("%s: formal-conjectures links no proof" % k)
                elif not rec["complete"]:
                    r["notes"].append("%s: formal-conjectures links only some main theorems" % k)
                else:
                    r["notes"].append("%s: PR url differs from formal-conjectures' link" % k)
                if pnote:
                    r["notes"].append("%s: %s" % (k, pnote))
        if "informal_status" in fields and not offline:
            for k, ch in changes.items():
                if "informal_status" in ch:
                    old = (ch["informal_status"][0] or {}).get("state")
                    new = (ch["informal_status"][1] or {}).get("state")
                    edited = page_edited(k, page_cache)
                    since = " (after the PR was opened: re-read the page)" if (
                        edited and edited > r["created"]) else ""
                    r["notes"].append("%s: %s -> %s; page last edited %s%s" % (
                        k, old, new, edited or "?", since))
        failing = [c.get("name") for c in p.get("statusCheckRollup") or []
                   if (c.get("conclusion") or c.get("state")) in ("FAILURE", "ERROR")]
        if failing:
            r["notes"].append("failing checks: " + ", ".join(failing))
        if not p.get("statusCheckRollup"):
            r["notes"].append("no CI run (first-time contributor awaiting approval?)")

        usable = not (p["isDraft"] or conflict or stray or r.get("valid") is False
                      or failing)
        if sig and usable:
            seen.setdefault(sig, n)

        # compare whole trees: `changes` says nothing about files besides DATA
        _, main_tree = sh(["git", "rev-parse", "HEAD^{tree}"])
        if DATA in files and not conflict and tree == main_tree.strip():
            kind = "LANDED"
        elif n in held:
            kind = "HELD"
        elif HOLD_LABEL in labels:
            kind = "HELD"
            r["notes"].append("labelled '%s'" % HOLD_LABEL)
        elif dup_of is not None:
            kind = "DUPLICATE"
            r["notes"].append("same change as #%d" % dup_of)
        elif not usable:
            kind = "BLOCKED"
            if p["isDraft"]:
                r["notes"].append("draft")
            if conflict:
                r["notes"].append("conflicts with main")
            if stray:
                r["notes"].append("stray files: " + ", ".join(stray))
        elif oeis_ok:
            kind = "OEIS"
        elif lean_ok:
            kind = "LEAN-FC"
        else:
            kind = "REVIEW"
            if not data_only:
                r["notes"].append("touches code or docs: " + ", ".join(files)[:200])
            other = fields - {"oeis", "formal_status"}
            if other:
                r["notes"].append("changes " + ", ".join(sorted(other)))
        r["kind"] = kind
        out.append(r)
        sh(["git", "update-ref", "-d", ref])
    return out


# ------------------------------------------------------------- issue triage

PROB = re.compile(r"(?:\b[Pp]roblems?\s*#?|Erd(?:ő|o)s\s+(?:[Pp]roblem\s*)?#?|^#|^(?=\d{1,4}:))(\d{1,4})\b")


def triage_issues(repo, main_db, held):
    issues = gh_json(["issue", "list", "--repo", repo, "--state", "open", "--limit", "200",
                      "--json", "number,title,author,createdAt,updatedAt,labels"]) or []
    today = dt.date.today()
    out = []
    for i in sorted(issues, key=lambda i: i["number"]):
        if i["title"] == "Maintenance report":
            continue
        nums = sorted(set(PROB.findall(i["title"])), key=int)
        states = {k: (main_db.get(k, {}).get("informal_status") or {}).get("state", "?")
                  for k in nums}
        idle = (today - dt.date.fromisoformat(i["updatedAt"][:10])).days
        labels = {l["name"].lower() for l in i.get("labels") or []}
        sequence = "help wanted" in labels or re.search(
            r"help wanted|sequence|oeis", i["title"], re.I)
        flags = []
        if i["number"] in held:
            flags.append("HELD")
        if nums and all(s in SOLVED for s in states.values()):
            flags.append("PROBLEM SOLVED" + (" (help-wanted/sequence: maybe obsolete)"
                                             if sequence else ""))
        if idle > STALE_DAYS:
            flags.append("STALE %dd" % idle)
        out.append({"number": i["number"], "title": i["title"],
                    "author": (i.get("author") or {}).get("login", ""),
                    "idle_days": idle, "problems": states, "flags": flags})
    return out


# ------------------------------------------------------------- housekeeping

def housekeeping(main_db, fc):
    out = {}
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    for name, args in (("validate", ["scripts/validate.py"]),
                       ("derive_status", ["scripts/derive_status.py", "--check"])):
        p = subprocess.run([sys.executable] + args, cwd=ROOT, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", env=env)
        lines = [l for l in p.stdout.splitlines() if "[notice]" not in l]
        out[name] = {"ok": p.returncode == 0, "tail": lines[-5:]}
    if fc:
        lag, disagree = [], []
        for n, rec in sorted(fc.items(), key=lambda kv: int(kv[0])):
            e = main_db.get(n)
            if not e:
                continue
            informal = (e.get("informal_status") or {}).get("state")
            formal = (e.get("formal_status") or {}).get("state")
            if rec["complete"] and rec["urls"] and formal != "Lean":
                lag.append({"problem": n, "informal": informal, "url": rec["urls"][0]})
            cat = rec["category"]
            if lag and lag[-1]["problem"] == n:
                continue            # already listed above; one row per problem
            if formal == "Lean":
                continue            # "open (Lean)" etc. differ from FC by design (issue #346)
            if cat.startswith("research"):
                fc_solved = cat.endswith("solved")
                if fc_solved != (informal in SOLVED) and informal not in (
                        "independent", "not provable", "not disprovable"):
                    disagree.append({"problem": n, "fc": cat, "here": informal})
        out["fc_lag"] = lag
        out["fc_disagree"] = disagree
    return out


# ------------------------------------------------------------------ report

def safe(s):
    """Repository text is data: keep it from closing a code block or pinging."""
    return s.replace("```", "'''").replace("@", "@​")


ORDER = ["LANDED", "DUPLICATE", "OEIS", "LEAN-FC", "REVIEW", "BLOCKED", "HELD"]
MEANING = {
    "LANDED": "merging changes nothing; close as superseded",
    "DUPLICATE": "an older open PR makes the same change",
    "OEIS": "OEIS ids only, each backlinks to its problem; merges and validates",
    "LEAN-FC": "formal_status only, linked by formal-conjectures or a registered Palomar entry",
    "REVIEW": "needs a person",
    "BLOCKED": "draft, conflict, failing validation/CI, or stray files",
    "HELD": "parked in MAINTENANCE.md",
}


def report(prs, issues, hk):
    w = []
    w.append("=" * 78)
    w.append("HOUSEKEEPING")
    w.append("=" * 78)
    for name in ("validate", "derive_status"):
        h = hk[name]
        w.append("  %-14s %s" % (name, "ok" if h["ok"] else "PROBLEM"))
        if not h["ok"]:
            w.extend("      " + safe(l) for l in h["tail"])
    if "fc_lag" in hk:
        w.append("  formal-conjectures links a proof of every main theorem, but formal_status"
                 " is not Lean (%d):" % len(hk["fc_lag"]))
        for x in hk["fc_lag"]:
            w.append("      %-5s %-12s %s" % (x["problem"], x["informal"], x["url"]))
        d = hk["fc_disagree"]
        w.append("  formal-conjectures category disagrees with informal_status, no proof"
                 " linked (%d; advisory -- FC's category is not authoritative):" % len(d))
        w.extend(textwrap.wrap(" ".join("%s(%s/%s)" % (x["problem"], x["here"],
                                                     x["fc"].replace("research ", ""))
                                        for x in d), 72,
                               initial_indent="      ", subsequent_indent="      "))
    else:
        w.append("  formal-conjectures checks skipped")
    for kind in ORDER:
        rows = [r for r in prs if r["kind"] == kind]
        w.append("")
        w.append("=" * 78)
        w.append("PR %s (%d) -- %s" % (kind, len(rows), MEANING[kind]))
        w.append("=" * 78)
        for r in rows:
            probs = ",".join(r["changes"])[:20]
            w.append("  #%-4d %-16s %-20s %s" % (r["number"], safe(r["author"])[:16], probs,
                                                safe(r["title"])[:60]))
            for x in r["notes"]:
                w.append("        " + safe(x))
        if not rows:
            w.append("  (none)")
    w.append("")
    w.append("=" * 78)
    w.append("ISSUES (%d)" % len(issues))
    w.append("=" * 78)
    for i in issues:
        probs = " ".join("%s:%s" % kv for kv in i["problems"].items())
        w.append("  #%-4d idle %3dd  %-28s %s" % (i["number"], i["idle_days"], probs[:28],
                                                  safe(i["title"])[:50]))
        for f in i["flags"]:
            w.append("        " + f)
    return "\n".join(w)


# ----------------------------------------------------------- applying the pass

HOLD_LABEL = "maintainer-review"      # a PR with this label is never acted on
ACTIONS = {"OEIS", "LEAN-FC", "LANDED", "DUPLICATE"}
WHY = {
    "OEIS": "it only adds OEIS ids, each new OEIS entry links back to its problem, it merges "
            "cleanly, and the merged data passes `validate.py`",
    "LEAN-FC": "it only sets `formal_status`, to a proof that formal-conjectures links (or that "
               "is registered on Palomar for this problem and repository), it merges cleanly, "
               "and the merged data passes `validate.py`",
}


def plan(prs):
    """What the pass would do: (verb, pr) for every PR in an actionable bucket."""
    out = []
    for r in prs:
        if r["kind"] in ("OEIS", "LEAN-FC"):
            out.append(("merge", r))
        elif r["kind"] in ("LANDED", "DUPLICATE"):
            out.append(("close", r))
    return out


def apply_plan(repo, steps, apply):
    """Carry out (or, without apply, describe) the plan.  Every merge is pinned
    to the commit that was triaged, so a push after triage makes it fail."""
    lines, merged = [], 0
    for verb, r in steps:
        n = r["number"]
        if verb == "merge":
            what = "merge #%d (%s) at %s" % (n, r["kind"], r["head"][:8])
            if not apply:
                lines.append("would " + what)
                continue
            code, _ = sh(["gh", "pr", "merge", str(n), "--repo", repo, "--merge",
                          "--match-head-commit", r["head"]])
            if code:
                lines.append("FAILED to " + what + " (changed since triage, or no longer mergeable)")
                continue
            merged += 1
            lines.append("merged #%d (%s)" % (n, r["kind"]))
            sh(["gh", "pr", "comment", str(n), "--repo", repo, "--body",
                "Merged automatically by the scheduled maintenance pass: %s. "
                "See MAINTENANCE.md in the repository for what the pass may do." % WHY[r["kind"]]])
        else:
            dup = next((x for x in r["notes"] if x.startswith("same change as #")), None)
            reason = ("it makes the same change as an earlier open pull request (%s)" % dup[15:]
                      if dup else "merging it would no longer change anything on main")
            if not apply:
                lines.append("would close #%d (%s)" % (n, r["kind"]))
                continue
            code, _ = sh(["gh", "pr", "close", str(n), "--repo", repo, "--comment",
                          "Closed automatically by the scheduled maintenance pass: %s. "
                          "Thanks for the contribution; reopen if this is wrong." % reason])
            lines.append(("closed #%d (%s)" % (n, r["kind"])) if not code
                         else "FAILED to close #%d" % n)
    return lines, merged


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", metavar="FILE")
    ap.add_argument("--repo", default=REPO)
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--fc", metavar="PATH")
    ap.add_argument("--apply", action="store_true",
                    help="merge OEIS and LEAN-FC PRs and close LANDED and DUPLICATE ones; "
                         "without it the report only says what it would do")
    a = ap.parse_args(argv)
    if a.apply:
        if a.offline:
            ap.error("--apply needs the online checks")
        sh(["git", "fetch", "-q", "origin", "main"])
        _, head = sh(["git", "rev-parse", "HEAD"])
        _, tip = sh(["git", "rev-parse", "FETCH_HEAD"])
        if head.strip() != tip.strip():
            ap.error("--apply must run on a checkout of the current origin/main")

    main_text = (ROOT / DATA).read_text(encoding="utf-8")
    main_db = load(main_text)
    held = held_numbers()

    fc = {}
    if a.fc:
        fc = fc_main_proofs(a.fc)
    elif not a.offline:
        with tempfile.TemporaryDirectory() as tmp:
            if fetch_fc(Path(tmp) / "fc"):
                fc = fc_main_proofs(Path(tmp) / "fc")

    prs = triage_prs(a.repo, main_text, main_db, fc, a.offline, held)
    issues = triage_issues(a.repo, main_db, held)
    hk = housekeeping(main_db, fc)
    # never act while main itself fails validation
    steps = plan(prs) if hk["validate"]["ok"] else []
    actions, merged = apply_plan(a.repo, steps, a.apply)
    head = ["=" * 78, "ACTIONS (%s)" % ("applied" if a.apply else "dry run: nothing was changed"),
            "=" * 78]
    if not hk["validate"]["ok"]:
        head.append("  none: main does not validate")
    head.extend("  " + x for x in actions or ["(none)"])
    print("\n".join(head) + "\n\n" + report(prs, issues, hk))
    if a.json:
        Path(a.json).write_text(json.dumps({"prs": prs, "issues": issues, "housekeeping": hk,
                                            "actions": actions, "merged": merged},
                                           indent=1, default=str), encoding="utf-8")
    return 0 if hk["validate"]["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
