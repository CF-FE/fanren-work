"""No model access or credentials. Exercise the actual HTTP wire formatting."""
import base64
from email.parser import BytesParser
from email.policy import default
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "transport", Path(__file__).resolve().parents[1] / "scripts/image_transport.py")
transport = importlib.util.module_from_spec(spec)
spec.loader.exec_module(transport)


class Images(unittest.TestCase):
    def setUp(self):
        self.tls = self.enterContext(patch.object(transport.ssl, "create_default_context"))
        self.https = self.enterContext(patch.object(transport.http.client, "HTTPSConnection"))
        self.conn = self.https.return_value
        self.response = self.conn.getresponse.return_value.__enter__.return_value
        self.response.status = 200
        self.response.getheader.return_value = "req_001"
        self.art = transport.PNG + b"test"
        self.usage = dict(input_tokens=3, output_tokens=7, total_tokens=10)
        self.data = dict(data=[dict(b64_json=base64.b64encode(self.art).decode())],
                         usage=dict(self.usage, untrusted="sensitive"))
        self.response.read.return_value = json.dumps(self.data).encode()

    def run_request(self, *args):
        return transport.submit("secret", "job-01", "灯", *args)

    def assert_proxy(self):
        self.tls.assert_called_once_with(cafile="/etc/ssl/cert.pem")
        self.https.assert_called_once_with("127.0.0.1", 7897, context=self.tls.return_value, timeout=180)
        self.conn.set_tunnel.assert_called_once_with("api.openai.com", 443)
        self.assertEqual([c[0] for c in self.conn.method_calls[:2]], ["set_tunnel", "request"])

    def test_proxy_failure_no_direct_fallback(self):
        self.conn.request.side_effect = ConnectionRefusedError("secret")
        with self.assertRaises(transport.TransportError):
            self.run_request()
        self.assert_proxy()
        self.conn.request.assert_called_once()
        self.conn.close.assert_called_once()

    def test_missing_ca_fails_closed(self):
        self.tls.side_effect = FileNotFoundError()
        with self.assertRaises(transport.TransportError):
            self.run_request()
        self.https.assert_not_called()

    def test_generate(self):
        self.assertEqual(self.run_request(), (self.art, "req_001", self.usage))
        self.assert_proxy()
        call = self.conn.request.call_args
        self.assertEqual(call.args, ("POST", "/v1/images/generations"))
        self.assertEqual(call.kwargs["headers"]["X-Client-Request-Id"], "job-01")
        self.assertEqual(call.kwargs["headers"]["Authorization"], "Bearer secret")
        self.assertEqual(json.loads(call.kwargs["body"]), dict(
            model="gpt-image-2.6-sunburst", n=1, quality="high", size="1280x1280", output_format="png", prompt="灯"))
        self.response.read.assert_called_once_with(transport.MAX_RESPONSE + 1)
        self.conn.close.assert_called_once()

    def test_edit(self):
        mask = transport.PNG + b"mask\r\n"
        self.run_request(self.art, mask)
        self.assert_proxy()
        call = self.conn.request.call_args
        self.assertEqual(call.args, ("POST", "/v1/images/edits"))
        header = "Content-Type: " + call.kwargs["headers"]["Content-Type"] + "\r\n\r\n"
        msg = BytesParser(policy=default).parsebytes(header.encode() + call.kwargs["body"])
        fields = {p.get_param("name", header="Content-Disposition"): p.get_payload(decode=True)
                  for p in msg.iter_parts()}
        self.assertEqual(fields.pop("image"), self.art)
        self.assertEqual(fields.pop("mask"), mask)
        self.assertEqual(fields, {k: str(v).encode() for k, v in dict(transport.SETTINGS, prompt="灯").items()})

    def test_preflight(self):
        for args in ((None, self.art), (self.art, None), (self.art, b"jpg")):
            with self.assertRaises(ValueError):
                self.run_request(*args)
        with self.assertRaises(ValueError):
            transport.submit("secret", "x\nheader", "a")
        self.https.assert_not_called()

    def test_http_failures(self):
        for status in (301, 401, 429, 500):
            self.response.status = status
            with self.assertRaisesRegex(transport.TransportError, str(status)):
                self.run_request()
        self.response.read.assert_not_called()
        self.assertEqual(self.conn.request.call_count, 4)

    def test_timeout_after_send(self):
        self.conn.getresponse.side_effect = TimeoutError("secret")
        with self.assertRaises(transport.TransportError) as exc:
            self.run_request()
        self.assertNotIn("secret", str(exc.exception))
        self.assertIsNone(exc.exception.__context__)
        self.conn.request.assert_called_once()
        self.conn.close.assert_called_once()

    def test_missing_or_inconsistent_accounting_preserves_image(self):
        for usage in (None, {}, [], {"total_tokens": 10}, dict(self.usage, input_tokens=True),
                      dict(self.usage, output_tokens=-2), dict(self.usage, total_tokens="10"),
                      dict(self.usage, total_tokens=11)):
            payload = {"data": self.data["data"]}
            if usage is not None:
                payload["usage"] = usage
            self.response.read.return_value = json.dumps(payload).encode()
            self.assertEqual(self.run_request(), (self.art, "req_001", None))

    def test_partial_details_keep_totals_and_valid_counts(self):
        usage = dict(self.usage, input_tokens_details={"text_tokens": 2, "image_tokens": False},
                     output_tokens_details={"image_tokens": 7, "private": "secret"})
        self.response.read.return_value = json.dumps(dict(self.data, usage=usage)).encode()
        self.assertEqual(self.run_request()[2], dict(
            self.usage, input_tokens_details={"text_tokens": 2}, output_tokens_details={"image_tokens": 7}))
        usage.update(input_tokens_details={"text_tokens": 2, "image_tokens": 3},
                     output_tokens_details="invalid")
        self.response.read.return_value = json.dumps(dict(self.data, usage=usage)).encode()
        self.assertEqual(self.run_request()[2], self.usage)

    def test_bad_receipt(self):
        for payload in (b"secret", b"{}", b'{"data":[]}',
                        json.dumps(dict(self.data, data=self.data["data"]*2)).encode(),
                        json.dumps(dict(self.data, data=[dict(b64_json="!")])).encode()):
            self.response.read.return_value = payload
            with self.assertRaises(transport.TransportError):
                self.run_request()
        self.response.read.return_value = json.dumps(self.data).encode()
        with patch.object(transport, "MAX_RESPONSE", 32), self.assertRaises(transport.TransportError):
            self.run_request()
        self.response.getheader.return_value = None
        with self.assertRaises(transport.TransportError):
            self.run_request()
