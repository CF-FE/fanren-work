"""Win DSH stdio MCP. Read one pinned GitHub Skill into the current Run only."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
from uuid import UUID


REV = None  # Supplied by the host at launch, never by the calling Run.
WORKSPACE = "e25be43b-82b6-419d-9085-bb5c5700b1af"
PROJECT = "be3d81b3-9bbd-4b58-98f6-6180911cea96"
OUTPUT_AGENT = "189a1c3e-0601-4926-94a9-43ddb51cbc15"
REVIEW_LEAD = "ebe008e0-c3bf-455a-856c-453dcd34d0bd"
AUDIO_AGENT = "956acca2-b8a6-4c52-92fa-3718de77abb7"
REMOTE = "git@github.com:CF-FE/fanren-work.git"
PINS = {
    "fanren-script": "c238b65c1628e8287f0b1fbd7a2f1af35c215414da27d9bac1ebdcf5c62f28c7",
    "fanren-assembly": "c6f9a3576a725e0f8d92d1bcb3d1d71c521d8ccfbeb754e9d3bb9f3870598875",
    "fanren-subtitle": "66f695082b345de2b7f0686914adf31fb1f210d3dc0ca224f0e32b3fa2bb7601",
    "fanren-visual": "ec7975a7fae7159b3ae66fa9f864417ec87ae91e2830bce75280579f36fe7962",
    "fanren-audio": "3e83305d8480067bb9ff4e8092cb46056cf2100a2550be4302826b66a362fd65",
}
PACKAGES = {
    AUDIO_AGENT: {"fanren-audio"},
    OUTPUT_AGENT: {"fanren-subtitle", "fanren-assembly"},
    REVIEW_LEAD: set(),
    "57fee1c5-429c-4f28-86a6-1194def8b3bd": set(),
}
TOOL = {"name": "read_fanren_skill",
        "description": "Read the role-pinned CF-FE/fanren-work Skill. Check the returned commit. "
                       "Check access first. Review copies exclude production tools. Read SKILL.md in directory. "
                       "Returns SHA256 per file. No script execution or repository writes.",
        "inputSchema": {"type": "object", "properties": {"skill": {"type": "string", "enum": list(PINS)}},
                        "required": ["skill"], "additionalProperties": False}}
CACHE = None


def contents(root):
    if root.resolve() != root or not root.is_dir():
        raise ValueError("missing or redirected package")
    data = {}
    for path in root.rglob("*"):
        if path.resolve() != path:
            raise ValueError("redirected package entry")
        if path.is_file():
            data[path.relative_to(root).as_posix()] = path.read_bytes()
    return data


def tree_digest(data):
    digest = hashlib.sha256()
    for key in sorted(data):
        digest.update(key.encode() + b"\0" + hashlib.sha256(data[key]).digest())
    return digest.hexdigest()


def verified(root, name, pins=PINS):
    data = contents(root)
    if tree_digest(data) != pins[name]:
        raise ValueError("package differs from pinned tree")
    return data


def source_path(name):
    return "skills/" + name


def prepare():
    """Host-side provisioning only. Never pass the SSH identity to a Run."""
    rev, pins, cache = REV, PINS, CACHE
    if cache.exists():
        for name in pins:
            verified(cache / name, name, pins)
        return
    git = r"C:\Program Files\Git\cmd\git.exe"
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "USERPROFILE", "TEMP", "TMP", "WINDIR",
           "COMSPEC", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "SYSTEMDRIVE", "USERNAME",
           "HOMEDRIVE", "HOMEPATH") if k in os.environ}
    env.update(PATH=r"C:\Windows\System32;C:\Windows\System32\OpenSSH;C:\Program Files\Git\cmd",
               HOME=env["USERPROFILE"], GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="NUL",
               GIT_TERMINAL_PROMPT="0", GIT_SSH_VARIANT="ssh",
               GIT_SSH_COMMAND="C:/Windows/System32/OpenSSH/ssh.exe -F NUL -o BatchMode=yes "
                               "-o StrictHostKeyChecking=yes -o ForwardAgent=no -o ConnectTimeout=8")
    with tempfile.TemporaryDirectory(dir=cache.parent) as tmp:
        def run(*args):
            subprocess.run([git, "-c", "core.autocrlf=false", *args], cwd=tmp, check=True,
                           timeout=22, stdin=subprocess.DEVNULL, capture_output=True, env=env)
        run("init", "-q")
        run("remote", "add", "origin", REMOTE)
        run("fetch", "--no-tags", "--depth=1", "--filter=blob:none", "origin", rev)
        run("sparse-checkout", "set", "--no-cone", *("/"+source_path(k)+"/" for k in pins))
        run("checkout", "--detach", rev)
        source = Path(tmp)
        for name in pins:
            verified(source / source_path(name), name, pins)
        # A rename from a private Windows tempfile retains its restricted ACL.
        # Copy only verified bytes to a new directory inheriting the integration ACL.
        stage = cache.parent / ("prepare-" + secrets.token_hex(8))
        stage.mkdir()
        for name in pins:
            materialize(stage / name, verified(source / source_path(name), name, pins))
        stage.rename(cache)


def marker(path):
    if path.resolve() != path or not path.is_file():
        raise ValueError("missing or redirected daemon marker")
    obj = json.loads(path.read_bytes())
    if not isinstance(obj, dict):
        raise ValueError("invalid daemon marker")
    return obj


def uid(value):
    if not isinstance(value, str) or str(UUID(value)) != value or not UUID(value).int:
        raise ValueError("invalid task or issue ID")
    return value


def native(*args):
    cli = Path.home() / ".multica/bin/multica.exe"
    if (Path(os.getenv("MULTICA_CLI_PATH", "")) != cli or cli.resolve(strict=True) != cli
            or not os.getenv("MULTICA_TOKEN", "").startswith("mat_")):
        raise ValueError("native Run credentials required")
    result = subprocess.run([str(cli), "--workspace-id", WORKSPACE, "issue", *args, "--output", "json"],
                            check=True, timeout=10, stdin=subprocess.DEVNULL, capture_output=True)
    return json.loads(result.stdout)


def run_directory():
    agent = os.environ["MULTICA_AGENT_ID"]
    task = uid(os.environ["MULTICA_TASK_ID"])
    if agent not in PACKAGES or os.environ["MULTICA_WORKSPACE_ID"] != WORKSPACE:
        raise ValueError("unassigned agent or workspace")
    cwd = Path.cwd()
    roots = (Path.home() / "multica_workspaces", Path.home() / "AppData/Local/MulticaReview/runs")
    root = cwd.parent.parent.parent
    if (cwd.resolve(strict=True) != cwd or root not in roots
            or cwd.parent.parent.name != "cloud-work-bb5c5700b1af"
            or not re.fullmatch(r"clou-\d+-[a-f0-9]{12}", cwd.parent.name)
            or not (cwd.name == "worktree" or (root == roots[0] and cwd.name == "workdir"))):
        raise ValueError("expected an isolated cloud-work Run directory")
    owner = marker(cwd.parent / ".task_owner")
    env = marker(cwd.parent / ".managed_env.json")
    issue = uid(env["issue_id"])
    original = uid(owner["task_id"])
    if (owner["workspace_id"] != WORKSPACE or env["workspace_id"] != WORKSPACE
            or env["managed_by"] != "multica-daemon-managed-env" or env["agent_id"] != agent
            or not cwd.parent.name.endswith("-" + original[-12:])):
        raise ValueError("daemon identity mismatch")
    # Only the review leader may resume a managed squad workspace from an earlier Run.
    if original != task:
        ctx = marker(cwd / ".multica/daemon_task_context.json")
        if (agent != REVIEW_LEAD or cwd.name != "workdir" or ctx["agent_id"] != agent
                or ctx["managed_by"] != "multica-daemon-task" or ctx["issue_id"] != issue):
            raise ValueError("Run directory mismatch")
    card = native("get", issue)
    if (card["id"] != issue or card["workspace_id"] != WORKSPACE or card["project_id"] != PROJECT):
        raise ValueError("wrong project")
    runs = [row for row in native("runs", issue, "--active") if row["id"] == task]
    if (len(runs) != 1 or runs[0]["agent_id"] != agent or runs[0]["workspace_id"] != WORKSPACE
            or runs[0]["issue_id"] != issue or runs[0]["status"] != "running"
            or (runs[0].get("work_dir") and Path(runs[0]["work_dir"]) != cwd)):
        raise ValueError("inactive or foreign Run")
    return cwd, agent


# Exact source sections and command examples are pinned by the full package hash.
SECTIONS = {
    "fanren-script": ("5. 质量岗独验与负责人冻结",),
    "fanren-audio": ("6. 质量岗独验",),
    "fanren-visual": ("4. 验图：先单张，再并排",),
    "fanren-subtitle": ("只读检查", "质量岗独验"),
    "fanren-assembly": ("质量岗独验", "装配与质量岗独验的实播边界"),
}
EXAMPLES = {
    "fanren-visual": ("- `python scripts/cover.py verify ",),
    "fanren-subtitle": ('python3 "$S/subtitle.py" check ',),
    "fanren-assembly": ('python3 "$S/assemble.py" check ', 'python3 "$S/assemble.py" restore '),
}


REVIEW_TOOLS = {
    "fanren-subtitle": ("scripts/check_srt.py", "scripts/locate.py", "scripts/timeline.py"),
    "fanren-assembly": ("scripts/playback.py",),
}


def review_files(name, data):
    text = data["SKILL.md"].decode()
    parts = [f"# {name} · 同版验收摘录",
             "只核原卡指定的同版原件。以下混合程序的命令仅供核对验收方法，未随摘录发放。"
             "仅使用已获准的独验入口，缺项向父级报告未验范围，不借生产身份或代制作。"]
    result = {path: data[path] for path in REVIEW_TOOLS.get(name, ())}
    if name == "fanren-audio":
        parts.append(r"""整轨在受管环境使用 `station.py verify --mp3-sha256 <原帖摘要>`，须已核收全部分件。
单段 WAV 按原卡另取摘要，在 Win 受管独听环境用
`$HOME\.multica\integrations\dsh\review_listen.py --single-only --clip <原件> <原帖摘要>`。
技术核验不替代实听。""")
    for prefix in EXAMPLES.get(name, ()):
        line, = [line for line in text.splitlines() if line.startswith(prefix)]
        parts.append(line if prefix.startswith("- ") else "`" + line + "`")
    for heading in SECTIONS[name]:
        heading_line = "## " + heading + "\n"
        if text.count(heading_line) != 1:
            raise ValueError("missing or ambiguous review section")
        parts.append(heading_line + text.split(heading_line)[1].split("\n## ", 1)[0].strip())
    result["SKILL.md"] = ("\n\n".join(parts) + "\n").encode()
    return result


def release_evidence(root, revision):
    """Maintenance only. The host compares these claims to its own approved binding."""
    packages, excerpts = {}, {}
    for name in PINS:
        original = verified(root / source_path(name), name)
        review = review_files(name, original)
        excerpts[name] = review["SKILL.md"].decode()
        packages[name] = dict(tree=tree_digest(original), review=tree_digest(review),
                              files=sorted(set(review) - {"SKILL.md"}))
    roles = {agent: {name: package_access(agent, name) for name in PINS} for agent in PACKAGES}
    return dict(version="project-packages/1", workspace=WORKSPACE, project=PROJECT, revision=revision,
                repository=REMOTE, packages=packages, roles=roles, excerpts=excerpts)


def package_access(agent, name):
    if name not in PINS or agent not in PACKAGES:
        raise ValueError("unassigned skill or agent")
    return "full" if name in PACKAGES[agent] else "review"


def materialize(target, data):
    # Use ordinary inherited permissions, not tempfile's Windows 0700 ACL.
    target.mkdir()
    for key, value in data.items():
        path = target / key
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(value)


def read_skill(name):
    if name not in PINS:
        raise ValueError("unknown skill")
    cwd, agent = run_directory()
    if not REV or not re.fullmatch("[0-9a-f]{40}", REV) or not CACHE or CACHE.name != REV:
        raise ValueError("pinned host revision required")
    rev = REV
    data = verified(CACHE / name, name)
    access = package_access(agent, name)
    if access == "review":
        data = review_files(name, data)
    # The runtime can checkpoint a Run's worktree and check it out again with
    # different line endings. Keep these exact bytes out of those checkpoints.
    scratch = cwd / "fanren-skills"
    if not scratch.exists():
        scratch.mkdir()
        with (scratch / ".gitignore").open("xb") as stream:
            stream.write(b"*\n")
    ignore = scratch / ".gitignore"
    if ignore.resolve() != ignore or ignore.read_bytes() != b"*\n":
        raise ValueError("unexpected Run scratch directory")
    target = scratch / f"{name}-{access}-{rev[:12]}"
    if not target.exists():
        materialize(target, data)
    if contents(target) != data:
        raise ValueError("Run copy differs from approved files")
    return dict(repository="CF-FE/fanren-work", commit=rev, source=source_path(name),
                skill=name, access=access, directory=target.relative_to(cwd).as_posix(),
                python_executable=str(CACHE.parent / "venv/Scripts/python.exe"),
                sha256={k:hashlib.sha256(v).hexdigest() for k,v in data.items()})


def answer(message):
    method = message["method"]
    params = message.get("params", {})
    if method == "initialize":
        supported = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
        version = params.get("protocolVersion")
        return dict(protocolVersion=version if version in supported else supported[-1],
                    capabilities={"tools":{}}, serverInfo={"name":"fanren-repo","version":"1.0.0"})
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools":[TOOL]}
    if method != "tools/call":
        raise LookupError(method)
    try:
        args = params["arguments"]
        if params["name"] != TOOL["name"] or set(args) != {"skill"}:
            raise ValueError("expected read_fanren_skill(skill)")
        result = read_skill(args["skill"])
        return {"content":[{"type":"text","text":json.dumps(result)}]}
    except (OSError, ValueError, KeyError, TypeError, IndexError, subprocess.SubprocessError) as exc:
        return {"isError":True,"content":[{"type":"text","text":str(exc)}]}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--revision")
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--release-evidence", action="store_true")
    args = parser.parse_args()
    if args.revision or args.prepare or args.release_evidence:
        if not re.fullmatch("[0-9a-f]{40}", args.revision or ""):
            parser.error("expected full fanren-work commit")
        REV = args.revision
        CACHE = Path(__file__).resolve().parent / REV
    if args.release_evidence:
        if args.prepare:
            parser.error("release evidence cannot prepare a cache")
        print(json.dumps(release_evidence(Path(__file__).resolve().parents[2], REV)))
        sys.exit(0)
    if args.prepare:
        prepare()
        print(REV)
        sys.exit(0)
    for line in sys.stdin.buffer:
        reply = {"jsonrpc":"2.0", "id":None}
        try:
            request = json.loads(line)
            if "id" not in request:
                continue
            reply["id"] = request["id"]
            reply["result"] = answer(request)
        except LookupError:
            reply["error"] = {"code":-32601,"message":"Unknown method"}
        except (TypeError, ValueError, AttributeError):
            reply["error"] = {"code":-32600,"message":"Invalid request"}
        print(json.dumps(reply), flush=True)
