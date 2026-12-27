"""Check repeated calls without HTTP, time thresholds or dependence on test order."""

from unittest import TestCase
from unittest.mock import patch

from services.agent.cloud_llm import openai_tools
from voiceagent.schemas import MediaVolumeArgs


class ToolSchemaCacheTests(TestCase):
    def test_repeated_requests_do_not_rebuild_the_validator_schema(self):
        with patch.object(MediaVolumeArgs, "model_json_schema", wraps=MediaVolumeArgs.model_json_schema) as emit:
            first = openai_tools()
            first[2]["function"]["parameters"]["properties"]["direction"]["enum"].clear()
            first[2]["function"]["parameters"]["required"].clear()
            output = openai_tools()[2]["function"]["parameters"]
        self.assertEqual(output["properties"]["direction"]["enum"], ["up", "down"])
        self.assertEqual(output["required"], ["direction"])
        self.assertLessEqual(emit.call_count, 1)
