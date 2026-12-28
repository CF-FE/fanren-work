import json
from unittest import TestCase
from unittest.mock import patch, MagicMock, call

import public_evidence as p


class PublicEvidence(TestCase):
    def test_no_redirect_proxy_or_credentials(self):
        with patch.object(p.http.client, "HTTPSConnection") as https, patch.dict(
                p.os.environ, {"HTTPS_PROXY":"invalid", "MULTICA_TOKEN":"sensitive"}):
            response = https.return_value.getresponse.return_value.__enter__.return_value
            response.getheader.side_effect = lambda name, default: default
            for target in ("../config.json", "https://other.invalid", "readme.md"):
                with self.assertRaises(p.Stop):
                    p.fetch(target)
            https.assert_not_called()
            response.status = 302
            with self.assertRaises(p.Stop):
                p.fetch("config.json")
            response.read.assert_not_called()
            self.assertEqual(https.call_args.args, ("huggingface.co",))
            https.return_value.request.assert_called_once_with("GET", p.ROOT+"config.json")
            response.status = 200
            response.read.return_value = b"x"*4908
            with self.assertRaisesRegex(p.Stop, "source_mismatch"):
                p.fetch("config.json")
            response.read.assert_called_once_with(4909)

    def test_report_and_changed_trigger(self):
        def files(extra):
            yield json.dumps({"talker_config":{"spk_id":dict.fromkeys(p.SPEAKERS,1)}}).encode()
            yield ("\n".join(["---","license: apache-2.0"] + ["sensitive"]*153 +
                             [f"| {n} | {extra} | language |" for n in p.SPEAKERS])).encode()

        with patch.object(p,"grant",return_value=("trigger","temp")) as grant, patch.object(p,"fetch") as fetch:
            fetch.side_effect = files("fixture")
            result = p.audit({"id":"run"}, {})
            self.assertNotIn("sensitive",result)
            self.assertFalse(json.loads(result)["execution_permitted"])
            self.assertEqual(fetch.call_args_list, [call("config.json"),call("README.md")])
            fetch.side_effect = files("a"*3000)
            with self.assertRaisesRegex(p.Stop,"report_too_large"):
                p.audit({"id":"run"},{})
            fetch.side_effect = files("fixture")
            grant.side_effect = [("trigger","temp"),("other","temp")]
            with self.assertRaisesRegex(p.Stop,"changed_grant"):
                p.audit({"id":"run"},{})

    def test_grant_and_isolation(self):
        ctx = {"id":"task","cwd":"cwd","temp":"temp"}
        policy = {"agent":p.AGENT}
        items = {k:v[1] for k,v in p.PINS.items()}
        spec = dict(agent=p.AGENT, project=p.PROJECT, issue=p.ISSUE, items=items)
        with patch.object(p.scope,"context",return_value={"id":"task","cwd":"cwd"}), \
                patch.object(p.scope,"delegation",return_value=("trigger",{},spec)), \
                patch.object(p.scope,"check_child",return_value="key") as check, patch.object(p,"datetime") as tm:
            tm.now.return_value = p.UNTIL.replace(year=2026)
            self.assertEqual(p.grant(ctx,policy),("trigger","key"))
            check.assert_called_once_with("cwd","temp")
            with patch.dict(items,{"config.json":"0"*64}), self.assertRaises(p.Stop):
                p.grant(ctx,policy)
            tm.now.return_value = p.UNTIL
            with self.assertRaises(p.Stop):
                p.grant(ctx,policy)
