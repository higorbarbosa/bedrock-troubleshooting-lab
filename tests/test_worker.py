import sys, unittest, json, os
from unittest.mock import patch, Mock

sys.path.insert(0, "code")
import worker, stack


class Deadline(Exception):
    pass


class Cases(unittest.TestCase):
    def setUp(self):
        sdk = patch.object(worker.boto3, "client")
        self.client = sdk.start()
        self.addCleanup(sdk.stop)
        self.converse = self.client.return_value.converse
        self.converse.return_value = {
            "stopReason": "end_turn",
            "usage": {"inputTokens": 33, "outputTokens": 47},
            "output": {"message": {"content": [{"text": "fixture"}]}},
        }

    def invoke(self, m):
        with patch("builtins.print"):
            return json.loads(
                worker.handler(
                    {"queryStringParameters": {"mode": m}}, Mock(aws_request_id="test")
                )["body"]
            )

    def test_deadline(self):
        deadline = stack.build()["Resources"]["Support"]["Properties"]["Timeout"]

        def advance(seconds):
            if seconds > deadline:
                raise Deadline

        with patch.object(worker.time, "sleep", side_effect=advance) as sleep:
            with self.assertRaises(Deadline):
                self.invoke("timeout")
            sleep.assert_called_once_with(12)
        self.client.assert_not_called()

    def test_normal(self):
        self.invoke("healthy")
        self.assertEqual(
            self.converse.call_args.kwargs["inferenceConfig"]["maxTokens"], 125
        )

    def test_short(self):
        self.invoke("short")
        self.assertEqual(
            self.converse.call_args.kwargs["inferenceConfig"]["maxTokens"], 5
        )

    def test_retry(self):
        with patch.object(worker.time, "sleep") as pause:
            self.invoke("retry")
        pause.assert_called_once_with(0.5)
        self.converse.assert_called_once()

    def test_route(self):
        resources = stack.build()["Resources"]
        for name in ["Support", "Denied"]:
            self.assertEqual(
                resources[name + "Method"]["Properties"]["AuthorizationType"], "AWS_IAM"
            )
        self.assertNotIn("bedrock:", json.dumps(resources["DeniedRole"]))

    def test_guard(self):
        with patch.dict(os.environ, GUARD="fixture"):
            self.invoke("blocked")
        self.assertEqual(
            self.converse.call_args.kwargs["guardrailConfig"]["guardrailIdentifier"],
            "fixture",
        )
