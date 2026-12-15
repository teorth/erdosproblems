"""The verdict scripts must not die on a non-UTF-8 console (the bug behind #744).

CI runs only on ubuntu-latest, where stdout is UTF-8, so nothing covered the
reconfigure guard in the scripts that print an emoji verdict.  On a Windows
console stdout starts out as a single-byte codec (cp1251, cp1252) with strict
error handling, and ``print("✅ Validation OK.")`` raises UnicodeEncodeError
*after* the work is done: the user gets a traceback and a non-zero exit code
where the script had actually succeeded.

Three checks, from cheap to end-to-end:

* every script that prints non-ASCII configures stdout itself -- this is the
  one that fails when a guard is deleted, even where an import would hide it;
* importing each importable script in a fresh interpreter under a non-UTF-8
  stdout makes its own guard reconfigure the stream (no cross-module masking:
  each module is loaded alone, so a sibling's guard cannot cover for it);
* the entry points run end-to-end under a non-UTF-8 stdout and still report
  success.

``PYTHONIOENCODING`` is set without an ``:replace`` suffix on purpose.  With
``errors="replace"`` the codec substitutes ``?`` by itself, so the run would
pass whether or not the guard is present; strict handling is what reproduces
the real console.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"

# Codecs a non-UTF-8 console hands the interpreter: Cyrillic Windows, Western
# Windows, and the POSIX/C locale fallback.
CODECS = ["cp1251", "cp1252", "ascii"]

# The scripts that print a non-ASCII verdict, as of this test being written.
VERDICT_SCRIPTS = [
    "derive_status.py",
    "update_forum_status.py",
    "update_formalization_status.py",
    "validate.py",
]

# Scripts that run a network fetch inside main() but are importable without it,
# so the isolation check can load them without touching the forum or the API.
IMPORTABLE = ["derive_status", "update_forum_status", "update_formalization_status"]

# script -> extra argv, for the end-to-end check
ENTRY_POINTS = [
    ("validate.py", []),
    ("derive_status.py", ["--check"]),
    ("generate_readme.py", ["--check"]),
]

_GUARD = re.compile(r"sys\.stdout\.reconfigure\(\s*encoding=[\"']utf-8[\"']")


def _run(script_args, codec):
    """Run a python command with stdout bound to ``codec`` (strict)."""
    env = dict(os.environ, PYTHONIOENCODING=codec)
    return subprocess.run(
        [sys.executable, *script_args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )


def test_every_non_ascii_script_configures_its_own_stdout():
    """A script that prints non-ASCII must not rely on its codec being UTF-8.

    Unlike the subprocess checks, this one notices the guard being removed from
    ``validate.py``: that script prints its verdict after ``from derive_status
    import ...``, and the guard in the imported module reconfigures stdout for
    the whole process, so a subprocess run of ``validate.py`` stays green with
    its own guard deleted.
    """
    offenders = []
    for path in sorted(SCRIPTS.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        prints_non_ascii = any(
            any(ord(ch) > 127 for ch in line)
            for line in text.splitlines()
            if re.search(r"\bprint\(", line) and not line.lstrip().startswith("#")
        )
        if prints_non_ascii and not _GUARD.search(text):
            offenders.append(path.name)
    assert offenders == [], (
        "these scripts print non-ASCII without reconfiguring stdout: "
        + ", ".join(offenders)
        + "; see the guard at the top of scripts/derive_status.py"
    )


@pytest.mark.parametrize("module", IMPORTABLE)
@pytest.mark.parametrize("codec", CODECS)
def test_importing_the_script_makes_a_non_ascii_print_safe(module, codec):
    """Each script's guard fixes the stream for its own prints, on its own."""
    code = (
        "import sys; sys.path.insert(0, 'scripts'); "
        f"import {module}; "
        "print('\\u2705 ok')"
    )
    proc = _run(["-c", code], codec)
    assert proc.returncode == 0, (
        f"importing {module} did not make stdout usable under {codec}\n"
        f"stderr:\n{proc.stderr}"
    )
    assert "UnicodeEncodeError" not in proc.stderr


@pytest.mark.parametrize(
    "script,extra",
    ENTRY_POINTS,
    ids=[s for s, _ in ENTRY_POINTS],
)
@pytest.mark.parametrize("codec", CODECS)
def test_verdict_script_reports_success_on_a_non_utf8_console(script, extra, codec):
    """The verdict line still comes out, with the exit code the check expects."""
    proc = _run([str(SCRIPTS / script), *extra], codec)
    assert proc.returncode == 0, (
        f"{script} exited {proc.returncode} with stdout as {codec}\n"
        f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    )
    assert proc.stdout.strip(), f"{script} printed nothing with stdout as {codec}"
    assert "UnicodeEncodeError" not in proc.stderr
