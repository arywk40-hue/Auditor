<img src="https://r2cdn.perplexity.ai/pplx-full-logo-primary-dark%402x.png" style="height:64px;margin-right:32px"/>

# How to build a gold-standard dataset for fine-tuning this model

To build a gold-standard fine-tuning dataset for this model, keep it **synthetic-only**, clause-granular, and shaped exactly like the NABL 219 / NAF-4 workflow, so the model learns to classify audit evidence without inventing final findings.[^1][^2]

## Dataset goal

Your dataset should teach the model one thing very well: given a retrieved sub-clause and a document excerpt, predict the correct NABL code and produce a tight, evidence-based rationale.[^1]
Because NAF-4 is the real filing structure, the dataset should also train the model to prefill only the finding statement and clause reference, not the human-only fields like acceptance, corrective action, or root cause.[^1]

## Gold-standard recipe

- Use **only synthetic documents** for training and fine-tuning, never real audit reports.[^1]
- Generate examples at **sub-clause level**, not top-level clause level, because NABL 219 is checklist-based and assessor-facing at that granularity.[^1]
- Cover all five outcomes: `++`, `+`, `NC`, `NA`, and `BLANK`, including plenty of `BLANK` cases so the model learns to stop when evidence is missing.[^2][^1]
- Make every label reproducible by a human auditor from the text alone, with no hidden assumptions.
- Store one example per row in a structured JSONL format.


## What each row should contain

A strong training row can look like this:

```json
{
  "document_type": "calibration_certificate",
  "clause_ref": "7.8.4",
  "retrieved_clause_text": "...",
  "document_excerpt": "...",
  "compliance_code": "NC",
  "rationale": "...",
  "cited_excerpt": "...",
  "confidence": 0.93,
  "naf4_non_conformity_statement": "...",
  "naf4_clause_no": "7.8.4"
}
```

That structure matches your workflow because NABL 219 explicitly separates the checklist classification from the NAF-4 non-conformity form.[^1]

## How to make it gold-standard

- Write **labeling rules** first, before generating data.
- Create a clause map from NABL 219 and ISO/IEC 17025 so each sample is tied to a precise sub-clause.[^2][^1]
- Add synthetic variation in document style, wording, and format: scanned text, clean PDF text, incomplete forms, mixed headers, OCR noise.
- Balance positive and negative examples so the model does not overpredict NC.
- Include ambiguous cases where the correct label is `BLANK`, because that is a critical audit-safe behavior.[^1]
- Have a second-pass human review for every synthetic label before it enters the training set.


## Recommended label rules

| Label | When to use |
| :-- | :-- |
| `++` | The excerpt clearly satisfies the sub-clause with no remark needed [^1]. |
| `+` | The excerpt satisfies the sub-clause, but a small remark or improvement note is justified [^1]. |
| `NC` | The excerpt clearly violates the sub-clause [^1]. |
| `NA` | The sub-clause truly does not apply to the document or lab context [^1]. |
| `BLANK` | There is not enough evidence in the excerpt to decide [^1][^2]. |

## Synthetic coverage plan

Build examples across these buckets:

- Reporting clauses like `7.8.3` and `7.8.4`.
- Personnel clauses like `6.2.5` and `6.2.6`.
- Equipment and traceability like `6.4.6` and `6.5.1`.
- Management system clauses like `8.4`, `8.7`, and `8.8`.
- NABL-specific comments like NABL 133, NABL 142, NABL 143, and NABL 163 where applicable.[^1]


## Dataset quality checks

- Every label must be supported by an explicit clause-to-evidence mapping.
- No sample should require outside knowledge to understand.
- No row should contain real lab, customer, or personnel data.
- No row should mix multiple unrelated clauses unless the task is explicitly multi-label.
- A held-out test split should be created from different synthetic generation seeds so the model cannot memorize surface forms.


## Best practical split

For v1, I would use:

- 70% synthetic training.
- 15% validation.
- 15% held-out test.
- Separate test sets for:
- clean text,
- OCR-noisy text,
- incomplete evidence,
- clause-confusable cases.

That gives you a gold-standard benchmark for whether the fine-tune is actually helping or just memorizing templates.[^2][^1]

## One important warning

Do not generate training data by “mutating” real reports, even if names are removed. For your use case, the safer and cleaner path is fully synthetic generation from clause templates and audit patterns, because your design explicitly forbids real report harvesting into the fine-tuning corpus.[^1]

I can next give you a **JSONL schema**, a **labeling guide**, or a **synthetic data generation prompt pack** for this dataset.

<div align="center">⁂</div>

[^1]: 202509020341-NABL-219-doc.pdf

[^2]: IOE17025.pdf

