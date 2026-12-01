"""End-to-end evidence for the five-layer synthetic replay."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from .composable_cli import CLI
from .taxonomy_demo import LEFT, RIGHT, SELECTORS, WORKSPACE, run_demo


class TaxonomyReplayTest(unittest.TestCase):
    def test_replay_and_reopen(self):
        with TemporaryDirectory() as output_root:
            report = run_demo(output_root)
            on_disk = json.loads(
                (Path(report["run_dir"]) / "result.json").read_text(encoding="utf-8")
            )
            self.assertEqual(report, on_disk)
            self.assertEqual(report["layers"], ["data", "interpretation", "metric", "ontology", "taxonomy"])
            self.assertEqual(report["approved_slice"]["count"], 2)
            self.assertTrue(report["unreleased_slice"]["matching_fact_exists"])
            self.assertEqual(report["unreleased_slice"]["resolution_denied"], "context_unavailable")
            comparison = report["comparison"]
            self.assertEqual(comparison["before_review"], comparison["reviewed_not_released"])
            self.assertEqual(comparison["initial_catalog_revision"] + 1, comparison["catalog_revision"])
            self.assertEqual({item["version"] for item in comparison["reviewed_correction"]}, {1, 2})

            cli = CLI(report["database"], report["source_root"], report["principals"], "agent")
            try:
                reopened = cli.execute_line(json.dumps({
                    "operation": "context.compare",
                    "workspace": WORKSPACE,
                    "left": LEFT,
                    "right": RIGHT,
                    "selectors": SELECTORS,
                }))
                self.assertEqual(reopened, {"ok": True, "result": comparison["after_release"]})
                self.assertFalse(reopened["result"]["execution_authorized"])
            finally:
                cli.close()
