"""Offline checks against a temporary SQLite ledger and a mocked HTTP transport."""

from decimal import Decimal
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ledger as db
import providers as provider


class ProviderTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="studio-cloud-mock-")
        self.addCleanup(scratch.cleanup)
        self.enterContext(patch.object(db, "DATA", Path(scratch.name).resolve()))
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "STUDIO_CLOUD_URL": "https://chat.example.invalid/v1",
                    "STUDIO_CLOUD_MODEL": "test-model-v1",
                    "STUDIO_CLOUD_TOKEN": "demo-test-token-not-real",
                    "STUDIO_INPUT_CNY_PER_M": "2.5",
                    "STUDIO_OUTPUT_CNY_PER_M": "5",
                    "STUDIO_ALLOW_CLOUD": "1",
                },
                clear=True,
            )
        )
        self.enterContext(
            patch.object(
                socket.socket, "connect", side_effect=AssertionError("no network")
            )
        )
        self.enterContext(
            patch("socket.getaddrinfo", side_effect=AssertionError("no DNS"))
        )
        self.post = self.enterContext(patch.object(provider.requests.Session, "post"))
        self.res = self.post.return_value.__enter__.return_value
        self.res.status_code = 200
        self.msg = [
            {"role": "system", "content": "输出 JSON"},
            {"role": "user", "content": "写五句口播"},
        ]
        self.schema = {
            "type": "object",
            "properties": {"hook": {"type": "string"}},
            "required": ["hook"],
            "additionalProperties": False,
        }
        self.ok = {
            "choices": [
                {"message": {"content": '{"hook":"合规正文"}'}, "finish_reason": "stop"}
            ],
            "usage": {
                "prompt_tokens": 101,
                "completion_tokens": 50,
                "total_tokens": 151,
            },
        }
        self.respond(self.ok)
        db.init()
        db.create("test", "科技", "writing", {"title": "test"})
        db.save_config({"tokens": 12000, "daily": 20, "per": 5})

    def respond(self, reply):
        self.res.iter_content.return_value = [json.dumps(reply).encode()]

    def run_ask(self):
        return provider.ask("test", "科技", "编剧", self.msg, self.schema)

    def rows(self, table="reservations"):
        with db.db() as con:
            return [dict(x) for x in con.execute("SELECT * FROM " + table)]

    def test_disabled_and_missing_settings_fail_closed(self):
        del os.environ["STUDIO_ALLOW_CLOUD"]
        self.assertFalse(provider.enabled())
        with self.assertRaises(ValueError):
            self.run_ask()
        os.environ["STUDIO_ALLOW_CLOUD"] = "1"
        for k in provider.ENV:
            with patch.dict(os.environ, {k: ""}), self.assertRaises(ValueError):
                self.run_ask()
        for v in ("-1", "NaN", "Infinity", "oops", "0"):
            with (
                patch.dict(os.environ, {"STUDIO_INPUT_CNY_PER_M": v}),
                self.assertRaises(ValueError),
            ):
                self.run_ask()
        self.post.assert_not_called()
        self.assertFalse(self.rows())

    def test_no_plain_http_credentials_or_query_parameters(self):
        for url in (
            "http://chat.example.invalid",
            "https://a:b@chat.example.invalid/",
            "https://host.invalid/v1?token=q",
            "https://host.invalid/responses",
        ):
            os.environ["STUDIO_CLOUD_URL"] = url
            with self.assertRaises(ValueError):
                self.run_ask()
        self.post.assert_not_called()

    def test_editor_only_local_and_no_credentials_in_payload(self):
        with self.assertRaises(ValueError):
            provider.ask("test", "科技", "选题编辑", self.msg, self.schema)
        self.msg[-1]["content"] = os.environ["STUDIO_CLOUD_TOKEN"]
        with self.assertRaises(ValueError):
            self.run_ask()
        self.post.assert_not_called()

    def test_budget_blocks_before_connecting(self):
        db.save_config({"tokens": 10})
        with self.assertRaisesRegex(ValueError, "Token"):
            self.run_ask()
        db.save_config({"tokens": 12000, "per": 0})
        with self.assertRaisesRegex(ValueError, "单条"):
            self.run_ask()
        self.post.assert_not_called()

    def test_request_receipt_and_rounded_price(self):
        self.assertTrue(provider.enabled())
        identity = provider.model_id()
        self.assertNotIn("example.invalid", identity)
        with patch.dict(
            os.environ, {"STUDIO_CLOUD_URL": "https://another.example.invalid"}
        ):
            self.assertNotEqual(provider.model_id(), identity)
        self.assertEqual(self.run_ask(), {"hook": "合规正文"})
        self.post.assert_called_once()
        self.assertEqual(
            self.post.call_args.args[0],
            "https://chat.example.invalid/v1/chat/completions",
        )
        opts = self.post.call_args.kwargs
        self.assertFalse(opts["allow_redirects"])
        self.assertEqual(
            opts["headers"]["Authorization"],
            "Bearer " + os.environ["STUDIO_CLOUD_TOKEN"],
        )
        data = json.loads(opts["data"])
        self.assertTrue(data["response_format"]["json_schema"]["strict"])
        self.assertEqual(data["max_completion_tokens"], provider.MAX_OUTPUT)
        self.assertNotIn(os.environ["STUDIO_CLOUD_TOKEN"].encode(), opts["data"])
        receipt = self.rows()[0]
        self.assertEqual(receipt["status"], "settled")
        self.assertEqual(
            receipt["tokens"], len(opts["data"]) + 1024 + provider.MAX_OUTPUT
        )
        usage = self.rows("usage")[0]
        self.assertEqual((usage["input"], usage["output"]), (101, 50))
        self.assertEqual(Decimal(usage["cost"]), Decimal("0.000503"))
        self.assertGreater(Decimal(receipt["value"]), Decimal(usage["cost"]))

    def test_unauthorized_is_released_without_retry(self):
        self.res.status_code = 401
        with self.assertRaisesRegex(RuntimeError, "401"):
            self.run_ask()
        self.post.assert_called_once()
        self.assertEqual(self.rows()[0]["status"], "released")
        self.assertFalse(self.rows("usage"))

    def test_timeout_is_redacted_and_held_without_retry(self):
        token = os.environ["STUDIO_CLOUD_TOKEN"]
        self.post.side_effect = provider.requests.Timeout(
            "https://chat.example.invalid/" + token
        )
        with self.assertRaises(RuntimeError) as caught:
            self.run_ask()
        self.assertNotIn(token, str(caught.exception))
        self.assertNotIn("https:", str(caught.exception))
        self.post.assert_called_once()
        self.assertEqual(self.rows()[0]["status"], "unknown")
        self.assertFalse(self.rows("usage"))
        self.assertNotIn(token, str(self.rows("events")) + str(self.rows()))

    def test_redirect_and_unconfirmed_status_are_held(self):
        for code in (307, 500):
            self.res.status_code = code
            with self.assertRaisesRegex(RuntimeError, "保留预算"):
                self.run_ask()
        self.assertEqual(self.post.call_count, 2)
        self.assertTrue(all(r["status"] == "unknown" for r in self.rows()))

    def test_bad_usage_holds_but_bad_output_charges(self):
        self.respond({"choices": self.ok["choices"]})
        with self.assertRaisesRegex(RuntimeError, "预留号"):
            self.run_ask()
        self.assertEqual(self.rows()[0]["status"], "unknown")
        self.ok["choices"][0]["message"]["content"] = '{"unexpected": "bad"}'
        self.respond(self.ok)
        with self.assertRaisesRegex(ValueError, "已按用量"):
            self.run_ask()
        self.assertEqual(len(self.rows("usage")), 1)
        self.assertEqual(self.post.call_count, 2)

    def test_overrun_settled_at_reported_usage(self):
        self.ok["usage"] = {"prompt_tokens": 125, "completion_tokens": 513}
        self.respond(self.ok)
        with self.assertRaisesRegex(RuntimeError, "超过预留"):
            self.run_ask()
        self.assertEqual(self.rows("usage")[0]["output"], 513)

    def test_writer_requires_work_consent_and_reuses_accepted_output(self):
        import writer

        item = {"category": "科技", "allowCloud": False}
        with patch.object(writer, "root", db.DATA / "missing-local-model"):
            with self.assertRaises(ValueError):
                writer.invoke("test", item, "编剧", {"选题": "离线示例"})
        self.post.assert_not_called()
        item["allowCloud"] = True
        script = dict.fromkeys(writer.RULES["编剧"]["output"], "测试用旁白")
        self.ok["choices"][0]["message"]["content"] = json.dumps(script)
        self.respond(self.ok)
        for _ in range(2):
            self.assertEqual(
                writer.invoke("test", item, "编剧", {"选题": "离线示例"}), script
            )
        self.post.assert_called_once()
        self.assertEqual(len(self.rows("usage")), 1)
        with db.db() as conn:
            self.assertAlmostEqual(sum(db.charges("test", conn).values()), 0.000503)


if __name__ == "__main__":
    unittest.main()
