import os
import requests
import sys
import tempfile
import stat
from pathlib import Path
from datetime import datetime
from ruamel.yaml import YAML

# The verdicts below are printed with a leading emoji, which a legacy Windows
# console encoding (cp1251, cp1252) cannot represent: the print then raises
# UnicodeEncodeError after the work has already succeeded.  Reconfiguring
# stdout to UTF-8 keeps the message as it is and lets undrawable characters be
# replaced rather than raised.
if (getattr(sys.stdout, "encoding", "") or "").lower().replace("-", "") != "utf8":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

ROOT = Path(__file__).resolve().parents[1]
DATA_PATH = ROOT / "data" / "problems.yaml"
API_URL = "https://api.github.com/repos/google-deepmind/formal-conjectures/git/trees/main?recursive=1"
FILE_PREFIX = "FormalConjectures/ErdosProblems/"

def fetch_formalized_problem_numbers():
    """
    Fetches the list of formalized .lean files from the GitHub repository
    and returns a set of the problem numbers.
    """
    print(f"Fetching file list from {API_URL}...")
    try:
        headers = {}
        github_token = os.environ.get("GITHUB_TOKEN")
        if github_token:
            headers["Authorization"] = f"Bearer {github_token}"
        # Without a timeout a stalled connection hangs the job until Actions
        # kills it, holding the commit-to-main queue the whole time.  A timeout
        # raises a RequestException, which the handler below reports.
        response = requests.get(API_URL, headers=headers, timeout=30)
        # Raises an exception for bad status codes (4xx or 5xx)
        response.raise_for_status()  
        data = response.json()
    except requests.exceptions.RequestException as e:
        print(f"Error fetching data from GitHub API: {e}", file=sys.stderr)
        sys.exit(1)

    # A partial listing is worse than no listing here: every problem missing from
    # it gets rewritten to formalized "no", and the workflow commits that.
    if data.get("truncated"):
        print(
            "Error: the GitHub tree listing came back truncated, so it does not "
            "contain every formalization.  Refusing to rewrite problems.yaml from "
            "a partial listing.",
            file=sys.stderr,
        )
        sys.exit(1)

    formalized_numbers = set()
    for item in data.get("tree", []):
        path = item.get("path", "")
        if item.get("type") == "blob" and path.startswith(FILE_PREFIX) and path.endswith(".lean"):
            # Extracts the number from a path like '.../412.lean'
            problem_number = Path(path).stem
            if problem_number.isdigit():
                formalized_numbers.add(problem_number)

    if not formalized_numbers:
        print(
            f"Error: no files under {FILE_PREFIX} in the listing.  Either the "
            "directory moved or the response was not the tree we asked for; "
            "either way, marking every problem unformalized would be wrong.",
            file=sys.stderr,
        )
        sys.exit(1)

    print(f"Found {len(formalized_numbers)} formalized problem files: {formalized_numbers}")
    return formalized_numbers

def update_yaml_file(formalized_numbers):
    """
    Reads the problems.yaml file, updates the 'formalized' state for each
    problem, and writes the changes back while preserving formatting.
    """
    yaml = YAML()
    yaml.preserve_quotes = True
    yaml.indent(mapping=2, sequence=2, offset=0)

    print(f"Reading data from {DATA_PATH}...")
    try:
        with open(DATA_PATH, 'r', encoding='utf-8') as f:
            data = yaml.load(f)
    except FileNotFoundError:
        print(f"Error: Data file not found at {DATA_PATH}", file=sys.stderr)
        sys.exit(1)

    today_str = datetime.now().strftime("%Y-%m-%d")
    update_count = 0

    for problem in data:
        problem_num = str(problem.get("number"))
        
        if "formalized" not in problem:
            problem["formalized"] = {}
            
        current_state = problem["formalized"].get("state")
        
        if problem_num in formalized_numbers:
            if current_state != "yes":
                problem["formalized"]["state"] = "yes"
                problem["formalized"]["last_update"] = today_str
                update_count += 1
        else:
            if current_state != "no":
                problem["formalized"]["state"] = "no"
                problem["formalized"]["last_update"] = today_str
                update_count += 1
                
    if update_count > 0:
        print(f"Updating {update_count} entries in the YAML file...")
        fd, temporary = tempfile.mkstemp(dir=DATA_PATH.parent, prefix=DATA_PATH.name + ".")
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                yaml.dump(data, f)
            os.chmod(temporary, stat.S_IMODE(DATA_PATH.stat().st_mode))
            os.replace(temporary, DATA_PATH)
        finally:
            Path(temporary).unlink(missing_ok=True)
        print("✅ YAML file updated successfully.")
    else:
        print("🧘 No changes needed. YAML file is already up-to-date.")


if __name__ == "__main__":
    formalized_set = fetch_formalized_problem_numbers()
    update_yaml_file(formalized_set)