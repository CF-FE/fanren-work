"""Read-only native return check. Never grants approval or dispatches work."""
import argparse
import json
import subprocess
from uuid import UUID


# The same dependency is bundled from multica-4-dot/deployment/production_cycle.
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from handoff_trace import trace as inspect_return


def native(*args):
    return json.loads(subprocess.check_output(
        ["multica", "issue", *args, "--output", "json"], timeout=30))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("project", "issue", "trigger", "agent"):
        parser.add_argument(field, type=lambda s: str(UUID(s)))
    parser.add_argument("--current", type=lambda s: str(UUID(s)))
    a = parser.parse_args()
    card = native("get", a.issue)
    if card["project_id"] != a.project or card["id"] != a.issue:
        raise ValueError("wrong project or issue")
    runs = native("runs", a.issue)
    thread = native("comment", "list", a.issue, "--thread", a.trigger, "--full")
    print(json.dumps(inspect_return(card, thread, runs, a.trigger, a.agent, a.current)))
