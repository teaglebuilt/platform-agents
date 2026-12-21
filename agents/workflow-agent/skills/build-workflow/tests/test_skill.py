"""Offline contract checks for the build-workflow skill.

These are not a substitute for live kagent/n8n MCP integration tests.
"""
import json
import re
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT.parents[1]


class SkillContractTests(unittest.TestCase):
    def test_frontmatter_and_name(self):
        content = (ROOT / "SKILL.md").read_text()
        self.assertTrue(content.startswith("---\n"))
        metadata = content.split("---\n", 2)[1]
        self.assertIn(f"name: {ROOT.name}\n", metadata)
        self.assertIn("description:", metadata)

    def test_full_workflow_lifecycle_documented(self):
        content = (ROOT / "SKILL.md").read_text()
        for token in (
            "get_sdk_reference", "search_nodes", "get_node_types", "validate_workflow",
            "create_workflow_from_code", "get_workflow_details", "update_workflow",
            "prepare_test_pin_data", "test_workflow", "get_execution",
            "k8s_get_resources", "READY_TO_ACTIVATE", "ACTIVE_VERIFIED",
            "Secret", "rollback", "approval",
        ):
            self.assertIn(token.lower(), content.lower(), token)

    def test_package_references_resolve(self):
        content = (ROOT / "SKILL.md").read_text()
        for ref in re.findall(r"references/[a-z-]+\.md", content):
            self.assertTrue((ROOT / ref).is_file(), ref)

    def test_shipped_in_the_agent_plugin(self):
        # The chart installs skills from the agent's plugin image (task push-plugin).
        manifest = json.loads((PLUGIN / "plugin.json").read_text())
        self.assertEqual(manifest["name"], PLUGIN.name)
        template = (PLUGIN / "chart" / "templates" / "agent-template.yaml").read_text()
        self.assertIn('include "workflow.pluginOci"', template)
        values = yaml.safe_load((PLUGIN / "chart" / "values.yaml").read_text())
        self.assertIn(ROOT.name, values["plugin"]["skills"])

if __name__ == "__main__":
    unittest.main()
