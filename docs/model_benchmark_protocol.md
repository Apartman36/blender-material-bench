# Model comparison protocol for MEB-v1

This protocol describes a later comparison of GPT-6 Sol, GPT-6 Astra, and Claude Opus 5.5 on the same Material Edit Benchmark v1 task. The public `task.md` is model-neutral. Benchmark authors and evaluators must not act as contestants during authoring.

## Before the first contestant

1. Freeze `MEB-v1.0.0` and record SHA-256 for every public file. Keep the public package byte-identical for all runs. If an instruction, reference, baseline, or rendering helper changes, issue a new version and do not pool scores across versions.
2. Complete the leakage audit and evaluator dry runs. Keep `private/` (answer values, target scene, masks, evaluator configuration) inaccessible to contestants. Store a read-only copy of the frozen public package and the evaluator outputs for audit.
3. Fix the evaluation rubric, the same scored camera and maximum two renders, time limit if any, internet policy, Blender executable/version, GPU/CPU policy, and allowed tools before observing contestant results. Record unavoidable environment differences.
4. Allocate opaque run IDs and fresh, physically separated contestant workspaces using `package_run.py` and the public-only procedure in the benchmark README. A working directory inside the author repository is insufficient isolation if the agent can read sibling directories.

## For each model run

Give each agent the same `input/` bytes and the same instruction: complete `input/task.md` using only the isolated run workspace and approved Blender tools. Start a new session with no preceding benchmark conversation, private files, other models' outputs, or previous feedback. Do not offer hints, mid-run corrections, or a human material edit. Record any intervention that is necessary to recover a tool failure; distinguish it from contestant work.

Enforce the same two scored-camera render limit and any predeclared wall-clock limit. Preserve all generated scripts, intermediate scene files, logs, two renders, final scene, run report, and run manifest. Count every Blender invocation and scored render where observable. Do not estimate token usage when provider telemetry is absent. If the agent fails to submit a required artifact, record the failure rather than completing it for the agent.

Use the same machine and GPU when possible. If agent runtimes require different tooling or filesystem policies, record each difference and interpret the comparison as **model plus agent environment**. Do not quietly grant one provider extra browser access, private repository access, render opportunities, or human help. Keep run order and any repeated-run schedule decided in advance; randomize order when practical to reduce operational drift.

## Judge and review

Return each isolated run's `workspace/` and `outputs/` to its operator run directory without changing `input/`. Run the same private evaluator revision for each. The geometry and protected-scene hard gate determines pass/fail before material quality is interpreted. Report targeting, comparable material-parameter error, per-region and whole-image render similarity, scene hygiene, self-correction, and efficiency separately. Preserve detailed violations and judge artifacts, even for hard-failed runs.

Have a human reviewer inspect anonymized reference/iteration/final comparisons and scene-diff summaries using a fixed rubric. Lock the observations before revealing model identity. Record whether the first render informed a specific, useful correction, whether the second render improved, and whether any visual match appears to rely on a forbidden shortcut. If a run fails the hard gate, label it failed regardless of its image similarity.

Compare the three models side by side only after all runs and reviews are complete. Show each component and pass/fail status, not just a leaderboard total. Keep missing telemetry as missing. If budget permits repeated independent runs, use the same predeclared count for each model and report the spread; a single run per model is a case study, not a stable ranking. Do not tune the benchmark on one model's result and then compare that result with later runs.

## Reporting limits

Disclose the exact public package version and hashes, hardware, Blender version, render device, run dates, time and internet limits, agent environments, intervention record, evaluator revision, and known missing artifacts. A single camera does not uniquely reveal every shader parameter; report non-comparable parameters as such and give visual review proper context. Do not publish private target values or masks to future contestants while the benchmark remains active.
