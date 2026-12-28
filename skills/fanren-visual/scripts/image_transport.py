"""One Images API request, after the host has checked and consumed the grant."""
import base64
from contextlib import closing
import http.client
import json
import re
import secrets
import ssl

SETTINGS = dict(model="gpt-image-2.6-sunburst", size="1280x1280", quality="high",
                output_format="png", n=1)
PNG = b"\x89PNG\r\n\x1a\n"
MAX_RESPONSE = 16 * 1024 * 1024


class TransportError(RuntimeError):
    """A request may have reached the service. Never automatically resubmit."""


def _edit(fields, base, mask):
    boundary = secrets.token_hex(32)
    pieces = []
    for name, value in fields.items():
        pieces.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    for name, data, limit in (("image", base, 50), ("mask", mask, 4)):
        if not isinstance(data, bytes) or not data.startswith(PNG) or len(data) >= limit * 1024 * 1024:
            raise ValueError("expected bounded PNG image and mask")
        pieces.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{name}.png"\r\nContent-Type: image/png\r\n\r\n'.encode(),
                       data, b"\r\n"])
    pieces.append(f"--{boundary}--\r\n".encode())
    return b"".join(pieces), "multipart/form-data; boundary=" + boundary


def _usage(data):
    """Missing accounting must not discard a delivered image or imply zero cost."""
    if not isinstance(data, dict):
        return None
    result = {}
    for name in ("input_tokens", "output_tokens", "total_tokens"):
        count = data.get(name)
        if type(count) is not int or count < 0:
            return None
        result[name] = count
    if result["total_tokens"] != result["input_tokens"] + result["output_tokens"]:
        return None
    for name in ("input_tokens", "output_tokens"):
        details = data.get(name + "_details")
        if not isinstance(details, dict):
            continue
        known = {k: details[k] for k in ("text_tokens", "image_tokens")
                 if type(details.get(k)) is int and 0 <= details[k] <= result[name]}
        if known and sum(known.values()) <= result[name]:
            result[name + "_details"] = known
    return result


def submit(key, execution, prompt, base=None, mask=None):
    """The caller must verify image contents, permissions and frozen input digests."""
    if not isinstance(key, str) or not re.fullmatch(r"[!-~]+", key):
        raise ValueError("invalid API credential")
    if not isinstance(execution, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", execution):
        raise ValueError("invalid execution ID")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 32000:
        raise ValueError("invalid image prompt")
    fields = dict(SETTINGS, prompt=prompt)
    if base is None and mask is None:
        path = "/v1/images/generations"
        body = json.dumps(fields, ensure_ascii=False).encode()
        mime = "application/json"
    else:
        path = "/v1/images/edits"
        body, mime = _edit(fields, base, mask)
    headers = {"Authorization": "Bearer " + key, "Content-Type": mime,
               "X-Client-Request-Id": execution, "Connection": "close"}
    problem = "Images API transport failure"
    try:
        context = ssl.create_default_context(cafile="/etc/ssl/cert.pem")
        with closing(http.client.HTTPSConnection("127.0.0.1", 7897, context=context, timeout=180)) as conn:
            conn.set_tunnel("api.openai.com", 443)
            conn.request("POST", path, body=body, headers=headers)
            with conn.getresponse() as response:
                if response.status != 200:
                    raise TransportError(f"Images API HTTP {int(response.status)}")
                payload = response.read(MAX_RESPONSE + 1)
                request_id = response.getheader("x-request-id")
        problem = "invalid Images API response"
        if len(payload) > MAX_RESPONSE or not re.fullmatch(r"[A-Za-z0-9._:-]{1,200}", request_id or ""):
            raise ValueError
        data = json.loads(payload)
        item, = data["data"]
        png = base64.b64decode(item["b64_json"], validate=True)
        if not png.startswith(PNG):
            raise ValueError
        return png, request_id, _usage(data.get("usage"))
    except (http.client.HTTPException, OSError, ValueError, KeyError, TypeError, RecursionError):
        # Raise outside the handler to avoid retaining server data as an exception cause.
        pass
    raise TransportError(problem)
