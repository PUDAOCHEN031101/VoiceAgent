"""Exercise local model selection without importing HTTP, audio or provider clients."""

from itertools import product
import unittest

from unittest.mock import patch

from services.agent import siliconflow_allowlist as policy
from services.agent.siliconflow_allowlist import coerce_agent_model, coerce_allowed_model

DEFAULT = "fixture/default"
CHAT = frozenset({DEFAULT, "fixture/chat"})
ACCOUNT = CHAT | {"fixture/embedding"}


class ModelSelectionTests(unittest.TestCase):
    def setUp(self):
        models = patch.multiple(
            policy,
            DEFAULT_VOICEAGENT_MODEL=DEFAULT,
            TOOL_CHAT_MODEL_IDS=CHAT,
            ALLOWED_SILICONFLOW_MODEL_IDS=ACCOUNT,
        )
        models.start()
        self.addCleanup(models.stop)

    def test_tool_policy_is_stricter_than_account_policy(self):
        self.assertLess(CHAT, ACCOUNT)
        self.assertIn(DEFAULT, CHAT)
        self.assertEqual(coerce_allowed_model("fixture/embedding"), "fixture/embedding")
        self.assertEqual(coerce_agent_model("fixture/embedding"), DEFAULT)

    def test_fallback_beats_default_when_the_requested_model_cannot_call_tools(self):
        self.assertEqual(
            coerce_agent_model(" fixture/embedding ", fallback=" fixture/chat "),
            "fixture/chat",
        )

    def test_all_configured_pairs_and_missing_values(self):
        values = [None, "", "  ", "unknown/id", *sorted(ACCOUNT)]
        for requested, fallback in product(values, repeat=2):
            for choose, allowed in ((coerce_agent_model, CHAT), (coerce_allowed_model, ACCOUNT)):
                expected = requested if requested in allowed else fallback if fallback in allowed else DEFAULT
                self.assertEqual(choose(requested, fallback=fallback), expected, (requested, fallback))


if __name__ == "__main__":
    unittest.main()
