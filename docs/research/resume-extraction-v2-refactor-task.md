# ARTIFEX Resume-only Extraction Accuracy & Stability Refactor

## Objective

Improve Resume extraction accuracy and stability through a separately versioned
Resume pipeline while preserving the behavior and evaluation meaning of JD
extraction. Official Gold is read-only for this task.

## Implemented design

The `v1_legacy` path remains the default. `v2_structured` adds a Resume-only
policy, prompt, deterministic work-experience calculation, block classification,
evidence grounding, and structural validation. The runner selects the version
with `--resume-pipeline-version`; JD execution does not consume this option.

## Acceptance protocol

1. Capture the JD freeze manifest, Resume source scan, and Resume baseline.
2. Run the 30-case regression set.
3. Run all 100 cases against unchanged official Gold.
4. Repeat the full v2 run three times and report mean, standard deviation,
   minimum, and maximum.
5. Recompute the JD freeze report and require every protected hash to match.

## Required evidence

The run directory contains architecture documents, policy, error summary,
regression inputs, before/after evaluations, field comparison, stability and
ablation summaries, JD freeze/non-regression reports, raw results, retry and
failure records, and `run_context.json`.

## Safety boundaries

No Gold editing, evaluator edits, JD prompt edits, JD schema edits, deletion of
failed cases, or conversion of unexecuted cases into successes is permitted.
