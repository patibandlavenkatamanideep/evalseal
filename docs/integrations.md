# Integrations

EvalSeal is not an eval platform, and is not trying to become one. Tools like promptfoo
and Braintrust already run evals, store traces, draw dashboards and organize human review,
and they do it well. EvalSeal is the layer around them that answers different questions:
*was this result stable when repeated, can it be compared with the last one, what exactly
produced it, and can someone else check that it has not been changed?*

This page describes how the two fit together. **Importing another tool's results is not
built yet** - it is the [v2.3 milestone](../ROADMAP.md). What follows says what works
today, and the proposed shape of each wrapper, marked as proposed.

## Who owns what

| | the eval tool | EvalSeal |
|---|---|---|
| running evals at scale, providers, caching | owns it | only for its own repeated runs |
| storing prompts, responses and traces | owns it | stores hashes, never the text |
| dashboards, history, search | owns it | a self-contained HTML receipt per run |
| human review and labelling | owns it | points at which cases to review |
| **repeated-run instability** | usually one run per case | flip rate and a Wilson interval per case |
| **a sealed receipt** | results live in its store | a hash-linked, optionally signed record |
| **provenance** | varies | requested vs served model, parameters, rubric and judge prompt hashes, dataset hash, code and environment |
| **comparability** | usually compares scores directly | refuses to compare runs graded differently, and pairs runs item by item |
| **a PR artifact and CI gate** | varies | [a workflow](pr-receipt-workflow.md), a policy file, JSON and JUnit output |

The division that matters: the eval tool keeps the data; EvalSeal keeps what makes a
claim about that data checkable.

## What works today

**Run the tool's cases through EvalSeal.** If a tool's cases can be written as JSONL of
`{"case_id", "prompt", "expected"}`, EvalSeal can run them itself against any
OpenAI-compatible endpoint or the Anthropic Messages API, repeat each one N times, and
seal the result. The tool keeps doing what it does; EvalSeal adds a repeated, sealed
measurement of the same cases.

**Wrap a model call from Python.** `LocalCallableTarget` wraps any function from prompt
to text, so a harness that already knows how to call its model can hand that function to
`run_eval` and get a sealed record back:

```python
from evalseal import Dataset, LocalCallableTarget, RegexScorer, run_eval

record = run_eval(
    Dataset.from_jsonl("cases.jsonl"),
    LocalCallableTarget(my_existing_model_call, name="my-model"),
    RegexScorer(r"^PASS"),
    n_repeats=5,
)
```

**Bind an exported results file to a receipt.** Whatever a tool exports can be tied to an
EvalSeal receipt by hash, so a later edit to either is detectable:

```bash
evalseal anchor report.json --ledger .evalseal/ledger.jsonl \
  --artifact exported-results.json --out anchor.json
```

This does not interpret the exported file. It proves the file is unchanged since it was
anchored alongside the receipt.

## Importing another tool's results

**One adapter is implemented: promptfoo.** `evalseal import` reads a promptfoo export
into a sealed record, without re-running anything:

```bash
evalseal import your-export.json --ledger .evalseal/promptfoo.jsonl
```

It seals the SHA-256 of the export, so `verify --artifacts` can show that the file you
kept is the file that was sealed, and produces an ordinary record that `verify`, `diff`,
`gate`, `report` and `anchor` accept. What it does **not** do is vouch for how the tool
produced the scores: the receipt says "these are the scores in this file", and its
provenance names the file, not a model call EvalSeal observed. That distinction is
recorded rather than blurred — `manifest.imported.gaps` names every field the export
could not fill, and an imported receipt is never comparable, because the grading code
belongs to another tool.

[The quickstart](../examples/integrations/promptfoo/README.md) runs it end to end;
[the field mapping](importers/promptfoo.md) has a column for what each field does not
support.

**There is no generic import format.** A line like
`{"case_id": "refund-policy-3", "repeat": 0, "score": 1.0}` reads cleanly and carries no
provenance whatsoever, which is the opposite of the point; and a framework written
against one example fits one example. The sections below are **proposed** — kept for the
ownership and trust-boundary analysis, not as a promise of a shape.

### promptfoo (implemented)

- **promptfoo owns:** the test configuration, providers, assertions, running the matrix,
  caching, and its result viewer.
- **EvalSeal owns:** reading the repeats promptfoo recorded and measuring flips over
  them, separating a row nothing graded from a row that was graded and failed, sealing
  the result, and the PR artifact. It does not repeat anything itself on an import.
- **Shape:** `promptfoo eval -o export.json`, then `evalseal import`. Repeats come from
  `repeatGroupId` and `repeatIndex`; case ids from `testCase.description`, or a digest
  of the case's vars when it has no description — never from `testIdx`, which looks like
  a case index and is a row index.
- **Trust boundary:** EvalSeal seals promptfoo's own record of the results. It can show
  that export has not changed since it was sealed. It cannot confirm the provider calls
  behind it happened, because promptfoo made them — and it cannot check that two exports
  were graded the same way, because the grading code is promptfoo's and the export names
  its version without digesting it. So two imports are **never** comparable, and two
  missing that same field are not thereby comparable.

What was assumed here before the importer existed — an assertion-configuration hash
standing in for the rubric hash — is not what shipped: an assertion config is not the
code that grades, and hashing it would have manufactured exactly the comparability the
export cannot support. The mapping was written against a real export from promptfoo
0.125.1 (`results.version: 3`) before any importer code, and its provenance is recorded
beside the fixture.

### Braintrust (proposed wrapper shape)

- **Braintrust owns:** experiments, datasets, scorers, traces, the comparison UI, and
  human review.
- **EvalSeal would own:** repeat-level instability, a sealed and portable receipt of an
  experiment, comparability evidence, and the CI gate.
- **Shape:** export an experiment's per-row scores; map rows to `case_id` and repeats to
  `repeat`; import and seal, with the export's hash and the experiment identifier as
  provenance. A scorer change between two experiments would make them incomparable in
  EvalSeal's terms even if their scores look comparable in the UI.

- **Trust boundary:** the same. A sealed Braintrust export is evidence about the export,
  not about the experiment that produced it, and the receipt would say which.

As with promptfoo, field names will come from Braintrust's documented export and a real
export, not from this page.

### LangSmith / Langfuse traces (proposed wrapper shape)

For agent traces specifically, the field-by-field mapping onto EvalSeal's frozen-response
artifact - span name to tool, span input and output to their digests, parent id to case id
- is written out in [docs/agent-eval-receipts.md](agent-eval-receipts.md). What a trace
store cannot do is prove the trace was not edited afterwards; sealing its digest into a
receipt is the gap that closes. Keep the trace: a digest without the artifact proves
nothing later.


- **They own:** tracing, spans, latency and token accounting, datasets, annotation
  queues, and the UI where a team actually reads runs.
- **EvalSeal would own:** turning N traced runs of the same cases into one sealed
  receipt with per-case flip rates, and refusing to compare two of them if the scoring
  configuration moved.
- **Shape:** export the runs for one dataset over one project; map each traced run to a
  `case_id` and a `repeat`; take the score from whichever evaluator the platform ran.
  The evaluator's identity - its name and version, the prompt it used, the model behind
  it - becomes the evaluator fingerprint's inputs.
- **Trust boundary:** EvalSeal would be sealing *their* record of what happened. It can
  prove the export has not changed since it was sealed. It cannot confirm the trace
  describes a call that was made, because it did not make the call.

### Replay-style workflows (Kitaru and similar)

- **They own:** capturing a session and replaying it deterministically, including tool
  calls and environment state.
- **EvalSeal would own:** the receipt for a replay - what was replayed, under which
  grader, how stable the verdicts were across repeats, and whether two replays are
  comparable.
- **Shape:** the replay tool emits per-case outcomes; EvalSeal seals them with the
  session digest as an artifact. EvalSeal's own cassettes are a narrow version of the
  same idea, so the natural boundary is: their tool replays the world, EvalSeal replays
  the grading and seals the result.
- **What to seal, concretely.** This part is no longer hypothetical.
  [docs/agent-eval-receipts.md](agent-eval-receipts.md) defines the two artifacts, and
  `run --artifact ROLE=PATH` binds either by digest today:

  ```bash
  evalseal run --suite agent-suite.json \
    --artifact tool_acl=tools.json \
    --artifact tool_responses=replay-transcript.json
  ```

  The tool registry becomes the ACL artifact; the transcript becomes the frozen-response
  artifact, one entry per tool call keyed by (case, repeat, seq) with input and response
  digests. Sealing only the ACL is not enough: the ACL says what the agent *could* call,
  and the responses are the world it was evaluated inside. Two runs with an identical
  ACL and different recorded responses are not the same experiment, and
  `verify --artifacts` is what notices.
- **Trust boundary:** a deterministic replay is not a live run. A receipt over a replay
  proves the analysis is reproducible from the recording, never that the model would
  behave that way today. EvalSeal already says this about its own cassettes and says it
  here. It also does not observe the agent: **EvalSeal has no tool loop and does not
  replay agents.** It binds the files a harness produced, and a harness that misreports
  its own tool calls seals just as cleanly as one that does not.

## Performance and systems benchmarks

The same receipt logic applies to latency and throughput benchmarks, where run-to-run
variance is often larger than the differences being reported. There, the provenance that
decides comparability is different, and has to be sealed for a result to mean anything:

- inference backend and version,
- hardware: accelerator model and count, driver, memory,
- batch size and concurrency,
- prompt and output length distribution,
- cache state: warm or cold, prefix caching on or off,
- and the variance across repeated runs, not a single best run.

This is the BetterBench-style critique applied to throughput rather than accuracy: a
benchmark number without its configuration is not reproducible, and the configuration is
exactly what tends to go unrecorded.

EvalSeal today seals the Python version and platform, the provider, endpoint, model and
sampling parameters, and the digests of the dataset, suite and cassette. It does not seal
hardware, batch size or cache state.
A performance importer would carry these as provenance and bring them into a
comparability fingerprint of their own, so that a faster number from a different batch
size is reported as incomparable rather than as an improvement. That is not built; it is
the direction, and contributions are welcome under the roadmap's integration milestone.

## Principles for any integration

- **Complementary, not competing.** An integration should never require moving data out
  of the tool that owns it. EvalSeal needs hashes and scores, not the traces.
- **No fabricated provenance.** An importer records what it was given. It must not claim
  EvalSeal observed a model call it did not observe.
- **Comparability before deltas.** Whatever defines grading in the source tool - an
  assertion set, a scorer version, a rubric - goes into the evaluator fingerprint.
- **Verified against real exports.** Importers are built against documented formats and
  tested on recorded exports, like every other external format in EvalSeal.
