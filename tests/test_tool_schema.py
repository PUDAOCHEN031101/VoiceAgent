"""Check the exact model-facing contract without issuing a provider request."""

import hashlib
import json
import unittest

from services.agent.cloud_llm import openai_tools
from voiceagent.schemas import LaunchAppArgs, MediaVolumeArgs, OpenUrlArgs


def fingerprint():
    wire = json.dumps(openai_tools(), ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(wire.encode("utf-8")).hexdigest()


class ToolSchemaTests(unittest.TestCase):
    def test_public_parameters_match_executor_validation(self):
        expected = (
            ("open_url", OpenUrlArgs),
            ("launch_app", LaunchAppArgs),
            ("media_volume", MediaVolumeArgs),
        )
        tools = openai_tools()
        self.assertEqual(len(tools), len(expected))
        for tool, (name, model) in zip(tools, expected):
            self.assertEqual(tool["type"], "function")
            self.assertEqual(tool["function"]["name"], name)
            parameters = tool["function"]["parameters"]
            self.assertEqual(parameters["type"], "object")
            self.assertEqual(parameters["required"], model.model_json_schema()["required"])
            self.assertEqual(set(parameters["properties"]), set(model.model_fields))
        self.assertEqual(tools[1]["function"]["parameters"]["properties"]["app"]["enum"], ["edge", "notepad"])
        self.assertEqual(tools[2]["function"]["parameters"]["properties"]["steps"], {
            "type": "integer", "minimum": 1, "maximum": 20,
        })

    def test_each_call_returns_independent_nested_data(self):
        before = fingerprint()
        first = openai_tools()
        first[1]["function"]["parameters"]["properties"]["app"]["enum"].append("unavailable")
        first[2]["function"]["parameters"]["required"].clear()
        self.assertEqual(fingerprint(), before)

    def test_executor_still_rejects_unlisted_aliases_and_limits(self):
        for model, data in (
            (LaunchAppArgs, {"app": "unavailable"}),
            (MediaVolumeArgs, {"direction": "up", "steps": 21}),
            (MediaVolumeArgs, {"direction": "down", "steps": 0}),
        ):
            with self.assertRaises(ValueError):
                model.model_validate(data)
