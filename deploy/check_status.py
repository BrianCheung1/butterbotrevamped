"""Prints the GitHub checks result for a commit: success, pending, none
(no checks ran) or failure. Public repo, so no token is needed."""

import json
import sys
import urllib.request

repo, sha = sys.argv[1], sys.argv[2]
request = urllib.request.Request(
    f"https://api.github.com/repos/{repo}/commits/{sha}/check-runs?per_page=100",
    headers={"Accept": "application/vnd.github+json",
             "User-Agent": "butterbot-autoupdate"},
)  # fmt: skip
try:
    with urllib.request.urlopen(request, timeout=15) as response:
        runs = json.load(response)["check_runs"]
except Exception as e:  # GitHub down or busy: try again next time
    print(f"GitHub: {type(e).__name__}: {e}", file=sys.stderr)
    print("pending")
    sys.exit(0)
if not runs:
    print("none")
elif any(run["status"] != "completed" for run in runs):
    print("pending")
elif all(run["conclusion"] in ("success", "skipped", "neutral") for run in runs):
    print("success")
else:
    print("failed")
