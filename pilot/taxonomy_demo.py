"""Replay the five-layer local context flow with synthetic data and simulated reviews."""

import argparse
import json
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from tempfile import mkdtemp

from .composable_demo import FACTS, SELECTORS, demo_records, principal_fixture
from .composable_model import TAXONOMY_SCHEMA, ContextError, relationship_id, validate_record
from .composable_native import execute_native
from .composable_registry import ComposableRegistry


WORKSPACE = "taxonomy-demo"
LEFT = "M_GROSS_ADDS"
RIGHT = "M_ACTIVE_CHANNELS"
RULE = "RULE_SIDE_BY_SIDE"
CAVEAT = "Counts describe the same orders; they do not establish causation."
STORE_SELECTORS = ["CHANNEL_STORE", "PRODUCT_POSTPAID", "PERIOD_2026_09"]


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def seed_sources(root):
    write_json(root / "orders.json", FACTS)
    (root / "domain.txt").write_text(
        "Synthetic order records: one row per order. The completed-order population excludes "
        "cancelled orders. Gross adds counts completed orders. Active channels counts the distinct "
        "channels represented by those same completed orders. These are not production definitions.\n"
        "Period is required; channel and product are optional. The released members in this fixture are "
        "September 2026, Online, and Postpaid. The source contains Store, but it is not a released member.\n"
        "The metrics are related through the same source, grain, and population. This version does not "
        "define whether the measures can be presented side by side.\n",
        encoding="utf-8",
    )
    (root / "comparison-policy.txt").write_text(
        f"These measures may be presented side by side only for the same approved selection, "
        f"source, grain, and completed-order population. {CAVEAT}\n"
        "This policy does not approve a ratio, cross-metric calculation, or native source access.\n",
        encoding="utf-8",
    )


def proposal_batches(registry, now):
    initial = demo_records(registry.root, now=now)
    for record in initial:
        record["schema"] = TAXONOMY_SCHEMA
        if record["kind"] in {"dimension", "member"}:
            record["layer"] = "taxonomy"
        if record["kind"] == "measure":
            record["spec"]["population"] = "COMPLETED_ORDERS"

    left = next(record for record in initial if record["id"] == LEFT)
    right = deepcopy(left)
    right.update(id=RIGHT, name="Active channels", aliases=[],
                 description="Distinct channels represented by the completed synthetic orders.")
    right["spec"]["expression"] = "count_distinct_completed_channels"

    def proposal(identifier, kind, layer, spec, dependencies=(), path="domain.txt", version=1):
        record = deepcopy(left)
        record.update(
            id=identifier, kind=kind, layer=layer, version=version, spec=spec, aliases=[],
            name=identifier.replace("_", " ").title(), description="Illustrative synthetic " + kind + ".",
            provenance=[registry.evidence(path)],
            dependencies=[{"id": dep, "version": 1} for dep in dependencies],
        )
        return record

    pair = sorted([LEFT, RIGHT])
    pair_id = relationship_id(LEFT, RIGHT)
    unqualified = proposal(pair_id, "relationship", "ontology", {"measures": pair, "rule": None}, pair)
    rule = proposal(RULE, "comparison_rule", "interpretation",
                    {"disposition": "allow", "caveats": [CAVEAT], "gaps": []}, path="comparison-policy.txt")
    updated = proposal(pair_id, "relationship", "ontology", {"measures": pair, "rule": RULE},
                       [*pair, RULE], path="comparison-policy.txt", version=2)
    initial.extend((right, unqualified))
    return [validate_record(record) for record in initial], [validate_record(rule), validate_record(updated)]


def run_demo(output_root):
    """Save an independently rerunnable, scoped evidence report."""
    parent = Path(output_root)
    parent.mkdir(parents=True, exist_ok=True)
    directory = Path(mkdtemp(prefix="run-", dir=parent))
    source_root = directory / "sources"
    source_root.mkdir()
    seed_sources(source_root)
    people = principal_fixture()
    for person in people.values():
        person["workspace"] = WORKSPACE
    principals_path = directory / "principals.json"
    write_json(principals_path, people)
    database = directory / "context.sqlite3"
    now = datetime.now(timezone.utc)

    with ComposableRegistry(database, source_root, people, clock=lambda: now) as registry:
        initial, correction = proposal_batches(registry, now)

        def review(records):
            hashes = registry.submit_batch("submitter", records)
            for body, content_hash in zip(records, hashes):
                registry.review("reviewer", WORKSPACE, body["id"], body["version"], content_hash, "approved")
            return [{**ref, "hash": h} for ref, h in zip(references(records), hashes)]

        def references(records):
            return [{"id": body["id"], "version": body["version"]} for body in records]

        def compare():
            return registry.compare("agent", WORKSPACE, LEFT, RIGHT, SELECTORS)

        review(initial)
        original_release = registry.publish("releaser", WORKSPACE, references(initial), expected_revision=0)
        approved = registry.resolve("agent", WORKSPACE, LEFT, SELECTORS)
        result = execute_native(registry, "agent", approved, source_root, clock=lambda: now)

        # Confirm the negative example is not a zero-result query: Store has matching
        # facts but registry resolution stops before any native request can run.
        store_present = any(row["channel"] == "store" and row["period"] == "2026-09"
                            and row["product"] == "postpaid" and row["status"] == "completed" for row in FACTS)
        try:
            registry.resolve("agent", WORKSPACE, LEFT, STORE_SELECTORS)
        except ContextError as exc:
            store_error = exc.code
        else:
            raise RuntimeError("Unreleased Store member resolved")

        before_review = compare()
        reviewed_correction = review(correction)
        reviewed_only = compare()
        corrected_release = registry.publish("releaser", WORKSPACE, references(correction),
                                             expected_revision=original_release)
        after_release = compare()

        # The second metric is not executable through the synthetic native adapter.
        right_bundle = registry.resolve("agent", WORKSPACE, RIGHT, SELECTORS)
        try:
            execute_native(registry, "agent", right_bundle, source_root, clock=lambda: now)
        except ContextError as exc:
            right_error = exc.code
        else:
            raise RuntimeError("Metadata-only comparison acquired an unsupported native implementation")

    if not (result["unit"] == "orders" and result["value"] == 2
            and store_present and store_error == "context_unavailable"
            and before_review["status"] == reviewed_only["status"] == "withheld"
            and before_review["reason"] == reviewed_only["reason"] == "interpretation_rule_missing"
            and before_review["gaps"] and reviewed_only["gaps"] and after_release["status"] == "permitted"
            and after_release["reason"] == "reviewed_side_by_side" and after_release["caveats"] == [CAVEAT]
            and after_release["gaps"] == []
            and all(proof["execution_authorized"] is False for proof in (before_review, reviewed_only, after_release))
            and right_error == "unsupported_native_query"):
        raise RuntimeError("Taxonomy replay did not match the expected governed outcomes")

    report = {
        "contract": "prefrontal.taxonomy.demo.v1",
        "workspace": WORKSPACE,
        "run_dir": str(directory.resolve()),
        "database": str(database.resolve()),
        "source_root": str(source_root.resolve()),
        "principals": str(principals_path.resolve()),
        "layers": sorted({record["layer"] for record in initial}),
        "approval_simulation": "distinct local submitter/reviewer/releaser fixture roles",
        "approved_slice": {"metric": LEFT, "selectors": SELECTORS, "count": result["value"],
                           "unit": result["unit"], "bundle_hash": approved["bundle_hash"],
                           "source_sha256": result["evidence"]["source_sha256"]},
        "unreleased_slice": {"selectors": STORE_SELECTORS, "matching_fact_exists": store_present,
                             "resolution_denied": store_error},
        "comparison": {"metrics": [LEFT, RIGHT], "initial_catalog_revision": original_release,
                       "reviewed_correction": reviewed_correction, "catalog_revision": corrected_release,
                       "before_review": before_review, "reviewed_not_released": reviewed_only,
                       "after_release": after_release, "right_native_error": right_error},
        "live_model_calls": 0,
        "network_calls": 0,
    }
    write_json(directory / "result.json", report)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-root", default=".validation/taxonomy-demo")
    args = parser.parse_args(argv)
    print(json.dumps(run_demo(args.output_root), separators=(",", ":"), allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
