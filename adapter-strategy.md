# Adapter Strategy — Single vs Per-Clause-Family LoRA for NABL/17025 Classifier

## The core tradeoff

A single multi-task LoRA adapter shares one small set of low-rank weights across all clause families (impartiality, personnel competence, facilities, reporting, management system), while separate adapters per clause family train independent weight deltas that get swapped in/out at inference time.

## Where a single adapter wins

- Simpler serving: one Ollama model image, no runtime adapter-switching.
- Lower ops overhead: one fine-tuning run, one evaluation set, one versioning story.
- Works well when clause families share underlying structure — most NABL 219 sub-clauses follow the same "state requirement → check evidence → classify ++/+/NC/NA/blank" pattern.
- Better for v1 given that scope (7.8.3/7.8.4 only) is not yet finalized.

## Where per-clause-family adapters win

- Higher precision on structurally distinct clause types: 7.8 (reporting) checks field presence/absence; 6.2 (personnel) checks procedural evidence chains; these are different reasoning patterns.
- Easier debugging and targeted retraining — retrain only the underperforming family.
- Standard production pattern at scale — each adapter is versioned, evaluated, and rolled back independently.
- Downside: more moving parts in provenance store; Ollama multi-adapter serving is less mature than vLLM.

## Concrete hyperparameter recommendations

Based on 2025–2026 industry consensus for LoRA/QLoRA fine-tuning of 7B–8B class models:

| Hyperparameter | Recommended value | Notes |
|---|---|---|
| Rank `r` | **16** | Default for 90% of tasks. Increase to 32 if eval loss plateaus. Decrease to 8 for datasets < 500. |
| Alpha `lora_alpha` | **32** | 2× the rank — standard scaling factor. |
| Dropout `lora_dropout` | **0.1** | Prevents overfitting on small datasets (< 10K samples). Set to 0 for large datasets. |
| Target modules | **all-linear** | Q, K, V, O, gate, up, down projections. Consistently outperforms Q+V-only targeting. |
| Learning rate | **2e-4** | With cosine schedule and linear warmup. Range: 1e-4 to 3e-4. |
| Batch size | **4–8** (per device) | Use gradient accumulation to reach effective batch size of 32–64. |
| Epochs | **2–3** | Watch validation loss — stop if it climbs (catastrophic forgetting risk). |
| Precision (final) | **bf16** | Use QLoRA (4-bit) for prototyping; switch to LoRA (bf16) for production. |
| Optimizer | **AdamW 8-bit** | Memory-efficient. |

## Dataset sizing guidelines

| Dataset size | Expected outcome |
|---|---|
| 200–500 examples | Strong results for narrow tasks (single clause family) |
| 500–1,000 examples | Recommended minimum for multi-clause classifier |
| 1,000–5,000 examples | Complex domain adaptation across clauses 4–8 |
| **Quality > quantity** | 200 expert-validated examples outperform 2,000 noisy ones |

## Practical recommendation

Start with a **single adapter** (r=16, alpha=32, all-linear, lr=2e-4) scoped to test reports and calibration certificates (clauses 7.8.3/7.8.4). Split into per-family adapters only if held-out synthetic evaluation shows a specific clause family (e.g., 8.x management-system judgment calls) underperforming relative to others.

## Evaluation metrics

| Metric | Target | How to measure |
|---|---|---|
| Accuracy | ≥ 85% | Overall correct code prediction |
| Precision (per code) | ≥ 80% | TP / (TP + FP) per compliance code |
| Recall (per code) | ≥ 75% | TP / (TP + FN) per compliance code |
| F1 (weighted) | ≥ 80% | Macro or weighted across all five codes |
| Format compliance | ≥ 98% | Valid JSON output with correct schema |
| Blank/NA precision | ≥ 80% | Critical for audit-safe behavior |
