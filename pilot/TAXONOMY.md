# A slice is not a comparison

The optional five-layer record schema, `prefrontal.context.v2`, separates
**what can be sliced** from **which metrics may be described together**.
It uses the existing local composable registry. Taxonomy is a type of reviewed
meaning, not another approval step. Each request resolves the layers it needs.

| Layer | What is reviewed | Synthetic example |
| --- | --- | --- |
| Data | How to read the source; evidence, binding, snapshot, column map and grain | `SOURCE_ORDERS`: one row per order |
| Metric | Definition, aggregation, population and eligible dimensions | `M_GROSS_ADDS` counts completed orders; cancelled orders are excluded |
| Taxonomy | Dimensions, members and optional within-dimension parent links, with exact versions | `CHANNEL_ONLINE` is a released member of `CHANNEL`; a raw “store” value is not a released member |
| Ontology | An explicit, symmetric relationship between two pinned metric definitions | Gross adds and distinct active channels refer to the same order population. That fact alone does not permit comparison |
| Interpretation | Measure guidance, comparison disposition, caveats and known gaps | Reviewed side-by-side description only. No causation claim, ratio or implied permission |

```mermaid
flowchart LR
    S["Data · orders, one row per order"] --> M["Metric · completed-order count"]
    T["Taxonomy · period, channel, product"] --> A["Resolve approved member selection"]
    M --> A
    A --> N["Native adapter · recheck grants and source → 2 orders"]
    M --> P["Ontology · explicit metric pair"]
    M2["Metric · distinct active channels"] --> P
    P --> D["Side-by-side description?"]
    I["Interpretation · rule, caveats, gaps"] --> D
    A --> D
    D --> X["Missing rule → withhold"]
    D --> Y["Reviewed and released allowance → metadata only"]
```

Submission, independent exact-hash review, publication and use-time checks
remain the authority for **all** five layers. A source-native execution grant
is separate. The single-metric bundle need not include an unrelated
Ontology record; the comparison has its own dependency closure.

## Reproduce the distinction

From the checkout, with Python 3.9+ and no network or third-party packages:

```console
python -B -m pilot.taxonomy_demo --output-root .validation/taxonomy
python -B -m unittest pilot.test_taxonomy pilot.test_taxonomy_replay
```

The [replay](taxonomy_demo.py) writes a local database and `result.json` in
a new run directory. It uses six invented orders and separate simulated
submitter, reviewer and release-owner identities. No live human, enterprise
account or LLM participates.

| Request or change | Observed outcome |
| --- | --- |
| Gross adds · September 2026 · Online · Postpaid | Native result: **2 completed orders** |
| Replace Online with Store | A matching fact exists, but Store is not released. Resolution returns `context_unavailable` before native execution; the answer is **not zero** |
| Compare `M_GROSS_ADDS` with `M_ACTIVE_CHANNELS` on those same cuts, catalog revision 1 | Ontology v1 identifies the pair. Without an Interpretation rule, `withheld / interpretation_rule_missing` |
| Submit and independently review the comparison rule and corrected relationship | Still withheld; review alone does not change the active catalog |
| Publish `RULE_SIDE_BY_SIDE@1` and its exact dependent relationship v2, catalog revision 2 | `permitted / reviewed_side_by_side` **metadata only**. “Counts describe the same orders; they do not establish causation.” No computed comparison; `execution_authorized: false` |

This is a **rule correction**, not a source total changing. The separate
[original four-record sales replay](demo.py) still demonstrates **$3,300 →
$3,400** after a source correction and renewed review/publication.

## Use the JSON-lines port

Start [the existing CLI](COMPOSABLE.md) with the database, source root and
principals paths printed by the replay and `--principal agent`. Send this
single line to inspect the pair in the current catalog:

```json
{"operation":"context.compare","workspace":"taxonomy-demo","left":"M_GROSS_ADDS","right":"M_ACTIVE_CHANNELS","selectors":["PERIOD_2026_09","CHANNEL_ONLINE","PRODUCT_POSTPAID"]}
```

This is not a free-form join planner. There is one deterministic relationship
ID per unordered pair of canonical metric IDs. The operation resolves **both**
metrics on the same selectors, verifies the active pinned relationship, checks
the same approved source version, source-row grain and declared population,
and requires an explicit allowing Interpretation rule with no declared gaps.
A denial, gap or incompatible population is withheld. Missing, inaccessible,
stale or revoked records get a generic denial, not a leak about what exists.
Even an explicit allow is limited to this side-by-side description; arithmetic,
causal interpretation, rollup traversal and automatic cross-source matching
are not implemented. Matching labels or an empty restriction list do not
authorize anything. The native adapter implements only the demonstration
count; it cannot execute the active-channels metric or this comparison.

The decision includes versions/hashes, both measure-bundle hashes, selectors,
evidence, caveats and gaps. Rerun the check at use time. It is not a permission
token or a certificate that the source data or domain definition is true.

## Compatibility

V1 records remain V1. Their canonical bytes, approvals and released versions
are not rewritten: legacy dimensions and members still carry their original
Ontology labels. V2 requires the Taxonomy label on these kinds and an explicit
population on each metric. Release new versions with compatible exact pins;
mixed-profile dependencies are refused. The browser authoring workspace and
the separate knowledge/MCP interface are not v2 comparison executors.
