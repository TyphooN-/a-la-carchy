# Passive metrics summary

The Local sampler already fetches `/metrics` once for each uniquely observed
loaded worker. The token ledger still uses only its two cumulative counters.
The sampler reads `prompt_tokens_seconds`, `predicted_tokens_seconds` and
`requests_processing` from that **same response**. When present, it also
projects `requests_deferred`, `kv_cache_tokens` and `kv_cache_usage_ratio`.
It adds no endpoint or request, and changes neither worker admission nor the
independent `/slots` no-wake/provenance guard.

The additive `engineMetrics` object has its own contract, worker identity and
observation clock. It contains only bounded numeric fields and fixed labels.
Malformed, duplicate or out-of-range phase or processing gauges withhold the
summary without discarding valid token history. An invalid queue or KV gauge
withholds just that detail. Zero phase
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

## Native Agents clones

The stock `LocalStatistics.qml` reads flat engine fields, while the managed
observer publishes `local-task-rates/1` with nested `engineMetrics`. To adapt
a compatible native source, run from the repository root with `source` set to
the source Agents directory and `out` to an empty staging directory:

```sh
python3 -IB extras/agents-clone/native/router_panel.py --separate-heading \
  "$source/LocalStatistics.qml" "$out/LocalStatistics.qml"
python3 -IB tests/local-native-router.py "$out/LocalStatistics.qml"
```

Omit `--separate-heading` if the enclosing panel does not draw the router title.
Use this file before versioning the clone's QML directory. This step does not
install the widget, change the stock collector or read a live account.
The adapter prefers valid task measurements per phase. When slots are not
available, it can still show measured activity and labeled engine averages,
including on idle workers. As in the managed view, a fresh but empty phase
can reuse that model and worker's last measured average for less than 60
seconds. The two phases expire independently. A dash means no measurement.
Slot counts, context and prompt reuse require actual slot observations. A
stale sample cannot replace a live rate or erase the recorded week. Token
counts use decimal K/M/B/T; speeds remain in tokens per second.

The native model-mix hero excludes Local by design. Its mostly-model phrase now
says `Cloud history`, rather than implying that it describes the whole current
workload. Cloud and sampled Local ledgers retain their existing deduplication and
coverage semantics. The current native `usageNote`/`UsageNote` shape is supported
only with exact complete witnesses; legacy support and ambiguity refusals remain.

Source/self-test proof, independent review, managed installation, natural live
publication and actual popup inspection are separate stages. A headless fixture
or source-review PASS does not prove that a real Heretic request ran. Never load
a model, restart the router, reset history or weaken slot admission for this proof.
