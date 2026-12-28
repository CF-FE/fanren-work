"""No GPU or model import. Verify the same isolated venv as the protected bridge."""
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import sys

HOME=Path(__file__).resolve().parent
INT4=Path("D:/fanren-work/_preparation/qwen-quant-1p7b-20261030-1/venv/Scripts/python.exe")
LOCK={"torch":"2.11.0+cu128","torchaudio":"2.11.0+cu128","transformers":"4.57.3",
      "bitsandbytes":"0.50.2","accelerate":"1.12.0","qwen-tts":"0.1.1",
      "numpy":"2.2.6","safetensors":"0.8.0"}


def check():
    if not (sys.flags.isolated and not sys.flags.no_site and sys.dont_write_bytecode
            and Path(sys.executable)==INT4 and Path(sys.prefix)==INT4.parent.parent
            and sys.version_info[:3]==(3,11,15)):
        raise PermissionError("wrong managed interpreter")
    release=json.loads((HOME.parent/"release.json").read_bytes())
    for name in ("launcher","bridge_python","interpreter","quant_factory.py","guard_writer.py",
                 "native_qualification.py","policy.py","reply_client.py","endpoint.json","cert.pem"):
        path=Path(release[name]) if name in ("launcher","bridge_python","interpreter") else HOME/name
        if path.resolve(strict=True)!=path or sha256(path.read_bytes()).hexdigest()!=release["pins"][name]:
            raise PermissionError("runtime changed")
    if any(version(name)!=pin for name,pin in LOCK.items()):
        raise PermissionError("dependency metadata drift")
    return LOCK


if __name__=="__main__":
    print(json.dumps(check()))
