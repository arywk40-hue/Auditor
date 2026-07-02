Here's the core tradeoff between a single unified adapter and per-clause-family adapters for your NABL 17025 classifier, given the specific shape of your task.

## The core tension

A single multi-task LoRA adapter shares one small set of low-rank weights across all clause families (impartiality, personnel competence, facilities, reporting, management system), while separate adapters per clause family train independent weight deltas that get swapped in/out at inference time. Research on merging LoRAs shows that adapters trained on more dissimilar data tend to perform better when combined than adapters trained on very similar data, which is a useful signal for how to think about your clause families — some are more distinct than others. [arxiv](https://arxiv.org/html/2508.02978v1)

## Where a single adapter wins

- Simpler serving: one Ollama model image, no runtime adapter-switching logic in your inference engine.
- Lower ops overhead: one fine-tuning run, one evaluation set, one versioning story in your audit/provenance log.
- Works well when clause families share underlying structure — many NABL 219 sub-clauses across 4-8 follow the same "state a requirement, check for documented evidence, classify ++/+/NC/NA/blank" pattern, so a shared representation may generalize fine. [emergentmind](https://www.emergentmind.com/topics/multi-task-qlora-fine-tuning)
- Better choice for your v1 given your own §8 open question — you're not even sure yet whether v1 should cover just 7.8.3/7.8.4 (test reports, calibration certs) or the broader clause set, so a single adapter avoids premature specialization.

## Where per-clause-family adapters win

- Higher precision on structurally distinct clause types — 7.8 (reporting fields) is checking for presence/absence of mandatory fields, while 6.2 (personnel competence) is checking for procedural/record evidence chains; these are different reasoning patterns, and task-specific LoRA modules generally outperform generalist ones exactly when tasks require different reasoning styles. [emergentmind](https://www.emergentmind.com/topics/task-specific-lora)
- Easier debugging and targeted retraining — if your synthetic-eval metrics show poor recall specifically on 8.x (management system, more judgment-heavy), you can retrain just that adapter without touching the ones performing well on 7.8.
- At scale, this is the standard production pattern — teams managing many LoRA adapters typically organize by task/domain specifically so each can be versioned, evaluated, and rolled back independently. [ertas](https://www.ertas.ai/blog/managing-lora-adapters-production-at-scale)
- Downside: more moving parts in your provenance store (which adapter version fired on which document), and Ollama's native multi-adapter serving is less mature than vLLM's, which supports efficient multi-LoRA batching more natively. [proceedings.neurips](https://proceedings.neurips.cc/paper_files/paper/2024/file/747dc7c6566c74eb9a663bcd8d057c78-Paper-Conference.pdf)

## Practical recommendation for your system

| Factor | Single adapter | Per-clause-family adapters |
|---|---|---|
| Best for | v1 build, narrow scope (7.8.3/7.8.4 only) | v2+, once scope expands to clauses 4-8 |
| Ops complexity | Low — one Modelfile, one adapter | Higher — adapter registry, routing logic |
| Precision ceiling | Good if clause families are structurally similar | Higher, since each adapter specializes on distinct reasoning patterns  [emergentmind](https://www.emergentmind.com/topics/task-specific-lora) |
| Serving stack fit | Ollama (as in your current Modelfile) | vLLM better suited for multi-LoRA batching  [proceedings.neurips](https://proceedings.neurips.cc/paper_files/paper/2024/file/747dc7c6566c74eb9a663bcd8d057c78-Paper-Conference.pdf) |
| Debugging/retraining | Retrain whole adapter to fix any regression | Retrain only the underperforming clause family |

Given that your own design doc already flags "which document types are in scope for v1" as unresolved, the practical path is to start with a single adapter scoped to test reports and calibration certificates (clauses 7.8.3/7.8.4), then split into per-family adapters only if your held-out synthetic evaluation shows a specific clause family (e.g., 8.x management-system judgment calls) underperforming relative to others.

Do you want me to draft a v2 of the Modelfile with adapter-routing logic stubbed in (so it's ready to split later without a rewrite), or keep the current single-adapter version as final for now?