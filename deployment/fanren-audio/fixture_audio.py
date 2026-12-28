"""Test-only provisioner; never staged with the host."""
import hashlib,json
from pathlib import Path

def fixture(root,inputs,operation=None):
    raw=(Path(__file__).parent/"profiles/416.json").read_bytes()
    profile=json.loads(raw)
    issue=profile["scope"]["issue"]
    home=root/"tasks"/issue
    (home/"inputs").mkdir(parents=True,exist_ok=True)
    (home/"contract.json").write_bytes(raw)
    (home/"inputs/content.json").write_bytes(inputs.read_bytes())
    (root/"active.json").write_text(json.dumps(dict(issue=issue,contract=hashlib.sha256(raw).hexdigest(),
                                                  operation=operation,slot=0)))
    return home
