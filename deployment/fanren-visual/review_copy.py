"""Project pinned visual checks to the Mac reviewer without production subcommands."""
import hashlib
from pathlib import Path
import sys

SKILL = Path(__file__).resolve().parents[2] / "skills/fanren-visual"


def build():
    source = (SKILL / "scripts/cover.py").read_bytes()
    if hashlib.sha256(source).hexdigest() != "fa12213f16d5f3ae19b4a3932df6360f07a0e9010764507545510678027da2c8":
        raise ValueError("review projection requires a verified matching cover.py")
    text = source.decode()
    checks = text[text.index("HEX ="):text.index("def load_spec")]
    checks += text[text.index("def record_file"):text.index("def clean_spec")]
    checks += text[text.index("def art_asset"):text.index('    if a.command in ("character","illustration")')]
    checks += text[text.index("    root=Path(a.package)", text.index("def art_asset")):text.index("def main()")]
    return """import argparse, hashlib, json, re
from pathlib import Path
from PIL import Image
""" + checks + """
if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["illustration-check", "character-check"])
    parser.add_argument("--spec", required=True)
    parser.add_argument("--package", required=True)
    try:
        print(json.dumps(art_asset(parser.parse_args())))
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.error(str(exc))
"""


if __name__ == "__main__":
    target = Path(sys.argv[1])
    body = build()
    section = (SKILL / "SKILL.md").read_text().split("## 4. ", 1)[1].split("## 5. ", 1)[0]
    target.mkdir(parents=True, exist_ok=False, mode=0o700)
    (target / "cover.py").write_text(body)
    (target / "review.md").write_text("## 4. " + section)
    for path in target.iterdir():
        path.chmod(0o400)
        print(path.name, hashlib.sha256(path.read_bytes()).hexdigest())
    target.chmod(0o500)
