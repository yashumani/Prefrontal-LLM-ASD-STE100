"""Acceptance tests for the explicitly opted-in governed taxonomy contract."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from .composable_cli import CLI
from .composable_demo import FACTS, SELECTORS, WORKSPACE, demo_records, principal_fixture
from .composable_model import TAXONOMY_SCHEMA, relationship_id, validate_record
from .composable_native import execute_native
from .composable_registry import ComposableRegistry
from .context_pilot import ContextError, digest


LEFT, RIGHT, RULE = "M_GROSS_ADDS", "M_ACTIVE_CHANNELS", "RULE_SIDE_BY_SIDE"


class TaxonomyAcceptance(unittest.TestCase):
    def setUp(self):
        scratch = Path(".validation") / "taxonomy-tests"
        scratch.mkdir(parents=True, exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "orders.json").write_text(json.dumps(FACTS), encoding="utf-8")
        (self.root / "domain.txt").write_text("Synthetic reviewed definitions and rules.\n", encoding="utf-8")
        self.people = principal_fixture()
        self.principals = self.root / "principals.json"
        self.principals.write_text(json.dumps(self.people), encoding="utf-8")
        self.database = self.root / "context.sqlite3"
        self.registry = ComposableRegistry(self.database, self.root, lambda: self.people)
        self.addCleanup(self.registry.close)
        self.legacy = demo_records(self.root)
        self.bodies = copy.deepcopy(self.legacy)
        for body in self.bodies:
            body["schema"] = TAXONOMY_SCHEMA
            if body["kind"] in ("dimension", "member"):
                body["layer"] = "taxonomy"
            elif body["kind"] == "measure":
                body["spec"]["population"] = "COMPLETED_ORDERS"
        right = copy.deepcopy(next(body for body in self.bodies if body["id"] == LEFT))
        right.update(id=RIGHT, name="Active channels", aliases=[])
        right["spec"]["expression"] = "count_distinct_completed_channels"
        self.bodies.append(right)

    def custom(self, identifier, layer, kind, spec, deps=(), version=1):
        body = copy.deepcopy(next(body for body in self.bodies if body["kind"] == "guidance"))
        body.update(id=identifier, version=version, layer=layer, kind=kind, spec=spec,
                    name=identifier, dependencies=[{"id": key, "version": v} for key, v in deps])
        return body

    def relation(self, rule=None, version=1):
        pair = sorted((LEFT, RIGHT))
        deps = [(key, 1) for key in pair] + ([(rule, 1)] if rule else [])
        return self.custom(relationship_id(LEFT, RIGHT), "ontology", "relationship",
                           {"measures": pair, "rule": rule}, deps, version)

    def rule(self, disposition="allow", gaps=()):
        return self.custom(RULE, "interpretation", "comparison_rule",
                           {"disposition": disposition, "caveats": ["No causal inference."], "gaps": list(gaps)})

    def review(self, records):
        receipts = self.registry.submit_batch("submitter", records)
        for body, receipt in zip(records, receipts):
            self.registry.review("reviewer", WORKSPACE, body["id"], body["version"], receipt, "approved")

    def release(self, records):
        return self.registry.publish("releaser", WORKSPACE,
                                     [{key: body[key] for key in ("id", "version")} for body in records])

    def publish(self, *records):
        self.review(list(records))
        return self.release(records)

    def compare(self, selectors=SELECTORS, actor="agent"):
        return self.registry.compare(actor, WORKSPACE, LEFT, RIGHT, selectors)

    def assert_unavailable(self, action, *args):
        with self.assertRaises(ContextError) as caught:
            action(*args)
        self.assertEqual(caught.exception.code, "context_unavailable")

    def assert_decision(self, result, status, reason):
        self.assertEqual((result["status"], result["reason"]), (status, reason))
        self.assertFalse(result["execution_authorized"])
        for key in ("value", "query", "sql"):
            self.assertNotIn(key, result)

    def test_comparison_waits_for_reviewed_rule_and_exact_release(self):
        initial = self.relation()
        self.publish(*self.bodies, initial)
        gap = self.compare()
        self.assert_decision(gap, "withheld", "interpretation_rule_missing")
        self.assertTrue(gap["gaps"])
        updated = self.relation(RULE, version=2)
        rule = self.rule()
        self.review([rule, updated])
        self.assert_decision(self.compare(), "withheld", "interpretation_rule_missing")
        self.release([rule, updated])
        result = self.compare()
        self.assert_decision(result, "permitted", "reviewed_side_by_side")
        self.assertEqual(result["caveats"], ["No causal inference."])
        self.assertEqual(result["gaps"], [])
        self.assertTrue(result["provenance"])

    def test_taxonomy_resolves_reviewed_members_only_and_not_native_for_second_metric(self):
        self.publish(*self.bodies, self.rule(), self.relation(RULE))
        registry = self.registry
        left = registry.resolve("agent", WORKSPACE, LEFT, SELECTORS)
        taxonomy = {row["record"]["id"] for row in left["records"] if row["record"]["layer"] == "taxonomy"}
        self.assertTrue(set(SELECTORS) <= taxonomy)
        self.assertEqual(execute_native(registry, "agent", left, self.root)["value"], 2)
        right = registry.resolve("agent", WORKSPACE, RIGHT, SELECTORS)
        with self.assertRaisesRegex(ContextError, "^unsupported_native_query$"):
            execute_native(registry, "agent", right, self.root)
        self.assertTrue(any(fact["channel"] == "store" for fact in FACTS))
        slice_with_unreleased_member = ["CHANNEL_STORE", "PRODUCT_POSTPAID", "PERIOD_2026_09"]
        self.assert_unavailable(registry.resolve, "agent", WORKSPACE, LEFT, slice_with_unreleased_member)
        self.assert_unavailable(self.compare, slice_with_unreleased_member)

    def test_restricted_rule_and_missing_relation_do_not_widen_authority(self):
        self.publish(*self.bodies)
        self.assert_unavailable(self.compare)
        self.publish(self.rule("deny"), self.relation(RULE))
        self.assert_decision(self.compare(), "withheld", "interpretation_restricted")
        self.assert_unavailable(self.compare, SELECTORS, "submitter")
        self.registry.revoke("releaser", WORKSPACE, RULE, 1)
        self.assert_unavailable(self.compare)

    def test_stale_policy_evidence_withholds_an_existing_comparison(self):
        evidence = self.root / "rule.txt"
        evidence.write_text("Approved side-by-side wording", encoding="utf-8")
        rule = self.rule()
        rule["provenance"] = [self.registry.evidence("rule.txt")]
        self.publish(*self.bodies, rule, self.relation(RULE))
        self.assert_decision(self.compare(), "permitted", "reviewed_side_by_side")
        evidence.write_text("Changed wording needs a new review", encoding="utf-8")
        self.assert_unavailable(self.compare)
        # Independent single-metric use does not depend on the comparison rule.
        left = self.registry.resolve("agent", WORKSPACE, LEFT, SELECTORS)
        self.assertEqual(execute_native(self.registry, "agent", left, self.root)["value"], 2)

    def test_explicit_gap_withholds_even_with_allow_disposition(self):
        self.publish(*self.bodies, self.rule(gaps=["Review currency conversion."]), self.relation(RULE))
        result = self.compare()
        self.assert_decision(result, "withheld", "interpretation_gaps")
        self.assertEqual(result["gaps"], ["Review currency conversion."])

    def test_population_mismatch_is_not_overridden_by_allow_rule(self):
        self.bodies[-1]["spec"]["population"] = "ALL_ORDERS"
        self.publish(*self.bodies, self.rule(), self.relation(RULE))
        self.assert_decision(self.compare(), "withheld", "population_mismatch")

    def test_legacy_records_keep_old_exact_hash_and_v2_does_not_convert_them(self):
        self.publish(*self.legacy)
        bundle = self.registry.resolve("agent", WORKSPACE, LEFT, SELECTORS)
        for expected in self.legacy:
            if expected["kind"] == "member" and expected["id"] not in SELECTORS:
                continue
            actual = next(row for row in bundle["records"] if row["record"]["id"] == expected["id"])
            self.assertEqual(actual["hash"], digest(expected))
        # V2 measures cannot silently derive taxonomy from V1 Ontology dimensions.
        self.review([self.bodies[-1]])
        self.assert_unavailable(self.release, [self.bodies[-1]])
        self.assertEqual(self.registry.revalidate("agent", bundle), bundle)

    def test_relationship_requires_exact_dependencies_and_canonical_pair(self):
        original = self.relation(RULE)
        self.assertEqual(validate_record(original), original)
        mutations = [
            {"dependencies": original["dependencies"][:-1]},
            {"layer": "taxonomy"},
            {"spec": {**original["spec"], "measures": list(reversed(original["spec"]["measures"]))}},
        ]
        for updates in mutations:
            with self.subTest(updates=updates), self.assertRaisesRegex(ContextError, "^invalid_record$"):
                validate_record(dict(original, **updates))

    def test_json_lines_exposes_metadata_only_and_has_no_runtime_mode(self):
        self.publish(*self.bodies, self.rule(), self.relation(RULE))
        port = CLI(self.database, self.root, self.principals, "agent")
        self.addCleanup(port.close)
        request = {"operation": "context.compare", "workspace": WORKSPACE,
                   "left": LEFT, "right": RIGHT, "selectors": SELECTORS}
        valid = port.execute_line(json.dumps(request))
        self.assertTrue(valid["ok"], valid)
        self.assert_decision(valid["result"], "permitted", "reviewed_side_by_side")
        invalid = port.execute_line(json.dumps(dict(request, mode="ratio")))
        self.assertFalse(invalid["ok"])
        self.assertEqual(invalid["error"]["code"], "invalid_request")
