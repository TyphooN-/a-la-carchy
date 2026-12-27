# Passive metrics summary

The Local sampler already fetches `/metrics` once for each uniquely observed
loaded worker. The token ledger still uses only its two cumulative counters.
This repair projects three additional gauges from that **same response**:
`prompt_tokens_seconds`, `predicted_tokens_seconds`, and `requests_processing`.
It adds no endpoint or request, and changes neither worker admission nor the
independent `/slots` no-wake/provenance guard.

The additive `engineMetrics` object has its own contract, worker identity and
observation clock. It contains only bounded numeric fields and fixed labels.
Malformed, duplicate, out-of-range, non-ASCII or unrepresentable gauges withhold
the entire optional summary without discarding valid token history. Zero phase
throughput is unobserved (an empty averaging bucket), not a fabricated zero speed;
zero processing is a legitimate observed activity value. Missing is not zero.

Scraping can clear the short-term averages even while a request is processing.
For each missing or zero phase gauge, use that worker's cumulative tokens divided
by its corresponding processing seconds from the **same scrape**:
`prompt_tokens_total / prompt_seconds_total` or
`tokens_predicted_total / tokens_predicted_seconds_total`. A missing, duplicate,
invalid or zero duration disables only that fallback. Before a worker has recorded
work for a phase there may still be no rate to show.

These are **engine averages over recorded work**, not instantaneous speeds or
changes in token counts divided by the polling interval. Generation totals can
include the first token, whereas the short-term gauge can count decode steps;
generation work may only be credited at completion. `rateScope` identifies the
phases using worker totals. The sampled current-task path remains separate.

The generated Local text uses metrics only when its own worker/time binding is
fresh, validated and compatible with the row. It labels that path `Engine
averages` and `not current-task rates`; qualifying slot samples keep their
existing `Sampled wall-clock · current tasks` label. An independent UI clock
expires either path even when the producer stops. Metrics activity cannot become
a forged task identity. Context/cache and exact request counts are not inferred.

The native model-mix hero excludes Local by design. Its mostly-model phrase now
says `Cloud history`, rather than implying that it describes the whole current
workload. Cloud and sampled Local ledgers retain their existing deduplication and
coverage semantics. The current native `usageNote`/`UsageNote` shape is supported
only with exact complete witnesses; legacy support and ambiguity refusals remain.

Source/self-test proof, independent review, managed installation, natural live
publication and actual popup inspection are separate stages. A headless fixture
or source-review PASS does not prove that a real Heretic request ran. Never load
a model, restart the router, reset history or weaken slot admission for this proof.
