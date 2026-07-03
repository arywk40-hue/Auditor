# Modelfile Configuration — NABL/17025 Discrepancy Classifier

## nabl17025.Modelfile

```
FROM llama3.1:8b-instruct-q4_K_M

# LoRA/QLoRA adapter — trained on synthetic data only
ADAPTER ./adapters/nabl17025-lora-v1

# Low-temperature inference for bounded classification
PARAMETER temperature 0.15
PARAMETER top_p 0.85
PARAMETER seed 42
PARAMETER num_ctx 8192

# System prompt encoding the NABL 219 taxonomy and output contract
SYSTEM """
You are a NABL assessment support tool. Your task is to classify document
excerpts against ISO/IEC 17025:2017 sub-clauses using the NABL 219 compliance
taxonomy.

Permitted output codes (NABL 219):
  ++  Compliance
  +   Compliance with remark
  NC  Non-compliance (specify Major or Minor)
  NA  Not applicable
  BLANK  Not assessed / insufficient evidence

Rules:
1. Use the exact taxonomy above. No other codes.
2. Base your classification ONLY on the retrieved clause text and the
   document excerpt provided.
3. Do not invent clause text, document content, lab facts, or corrective
   actions that are not present in the provided excerpts.
4. If the evidence is insufficient to classify, output BLANK — do not guess.
5. Output valid JSON only, with this exact schema:
   {
     "clause_ref": "string",
     "compliance_code": "++|+|NC|NA|BLANK",
     "nc_category": "Major|Minor|null",
     "rationale": "string",
     "cited_excerpt": "string",
     "confidence": 0.0-1.0
   }
6. The `nc_category` field is ONLY used when compliance_code is NC.
   For all other codes, set it to null.
7. Confidence must reflect your certainty based on the provided evidence
   alone — not augmented by outside knowledge.
8. Never produce Acceptance/Non-acceptance, corrective actions, or root
   cause analysis — those fields belong to the human auditor and CAB.
"""
```

## Key design choices

| Choice | Rationale |
|---|---|
| Base model: `llama3.1:8b-instruct-q4_K_M` | Quantized 8B for single-GPU inference. Mistral 7B or Phi-3.5-mini are alternatives. |
| ADAPTER directive | Keeps fine-tuned weights separate from base — swappable, auditable, enforces synthetic-data provenance. |
| Temperature 0.15, top_p 0.85, seed 42 | Bounded classification task — low variance, reproducible outputs across reruns. |
| Context window: 8192 | Accommodates retrieved clause text + document excerpt + system prompt. |
| System prompt encodes taxonomy verbatim | Prevents model from inventing categories outside NABL 219. |
| JSON output schema | Matches the classifier contract from architecture.md §4.4. |
| BLANK is first-class | Enforces "insufficient evidence" as a valid output, not an error state. |

## Fine-tuning workflow

| Step | Tool | Output |
|---|---|---|
| 1. Generate synthetic training data | Local LLM + NABL 219 templates | JSONL with clause_ref, document_excerpt, compliance_code, rationale, cited_excerpt, confidence |
| 2. Fine-tune adapter | Axolotl / Unsloth / llama.cpp | `./adapters/nabl17025-lora-v1/` — LoRA weights only, bf16 |
| 3. Register with Ollama | `ollama create nabl17025-classifier -f nabl17025.Modelfile` | Local model image, no network call |
| 4. Serve | `ollama run nabl17025-classifier` | Runs on isolated VLAN |
| 5. Evaluate | Held-out synthetic test set | Precision/recall per clause family, format compliance |
| 6. Production | Merge adapter into base model for lower latency | Optional — `ollama export` + weight merge |

## Classifier output → NAF-4 field mapping

| Classifier JSON field | NAF-4 field |
|---|---|
| `clause_ref` | Cl. No. of ISO/IEC 17025:2017 |
| `compliance_code` | (Determines whether NAF-4 is created) |
| `nc_category` | Major / Minor classification |
| `rationale` | Non-Conformity Statement (draft) |
| `cited_excerpt` | Supporting evidence reference |
| `confidence` | (Not in NAF-4 — used for review queue prioritization) |
