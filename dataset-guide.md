# Synthetic Dataset Guide — Gold-Standard Training Data for NABL/17025 Classifier

## Dataset goal

Teach the model one thing: given a retrieved sub-clause and a document excerpt, predict the correct NABL 219 compliance code (`++`/`+`/`NC`/`NA`/`BLANK`) with an evidence-based rationale. The dataset must be **synthetic-only**, clause-granular, and shaped like the NABL 219 / NAF-4 workflow.

## Generation methodology

### Template-based structured generation

Use a parameterized template approach (not free-form LLM prompting) to ensure label accuracy and coverage:

1. **Define a stochastic schema** per document type — each element (lab name, test date, equipment ID, etc.) is a random variable with a distribution or value range.
2. **Sample parameters** — generate realistic but fake values from type-specific generators (lab name pools, date ranges, equipment ID formats).
3. **Render document** — produce a structured text representation of the synthetic document.
4. **Apply intentional discrepancies** — for each sub-clause being tested, systematically introduce (or omit) the relevant evidence.
5. **Auto-label** — the label is deterministic based on what was introduced/omitted.

### Multi-sample prompting for diversity

For each clause-excerpt pair, generate 3–5 variants with different wording, document structure, and evidence presentation to prevent the model from memorizing surface forms.

### Coverage requirements

| Bucket | Sub-clauses | Target samples | Key discrepancy types |
|---|---|---|---|
| **Reporting — Test reports** | 7.8.1, 7.8.2, 7.8.3 | 200+ | Missing mandatory fields (title, method ID, authorizer, results, units), missing decision rule, ambiguous statement of conformity |
| **Reporting — Calibration certs** | 7.8.1, 7.8.2, 7.8.4, 7.8.6 | 150+ | Missing MU, missing traceability evidence, missing environmental conditions, no decision rule |
| **Reporting — Amendments** | 7.8.8 | 50+ | Unidentified changes, missing reason for amendment, no date on re-issue |
| **Personnel** | 6.2.1–6.2.6 | 100+ | Missing authorization records, expired competence assessment, untrained personnel signing reports |
| **Equipment & Traceability** | 6.4.1–6.4.13, 6.5.1–6.5.3 | 150+ | Uncalibrated equipment, missing calibration labels, expired calibration, no intermediate checks, broken traceability chain |
| **Facilities & Environment** | 6.3.1–6.3.5 | 50+ | Missing environmental monitoring records, inadequate access control, cross-contamination risk |
| **Contract Review** | 7.1.1–7.1.8 | 50+ | Missing documented contract review, deviation not communicated to customer, no decision rule agreement |
| **Method Validation** | 7.2.1–7.2.2 | 80+ | Missing validation records, unverified methods, incorrect scope of validation |
| **Sampling** | 7.3.1–7.3.3 | 40+ | No sampling plan, missing sampling location records, no MU estimate for sampling |
| **Technical Records** | 7.5.1–7.5.2 | 60+ | Missing amendment trail, illegible records, unsigned technical records |
| **Measurement Uncertainty** | 7.6.1–7.6.3 | 60+ | Missing MU budget, incorrect MU calculation, no MU for critical measurements |
| **Quality Assurance** | 7.7.1–7.7.3 | 80+ | Missing PT/ILC participation, no QC charts, no inter-laboratory comparison |
| **Complaints** | 7.9.1–7.9.7 | 40+ | No complaint procedure, missing complaint records, investigation not documented |
| **Nonconforming Work** | 7.10.1–7.10.3 | 50+ | No NC procedure, missing NC log, corrective action not tracked to closure |
| **Data Management** | 7.11.1–7.11.6 | 40+ | No data backup, missing software validation, uncontrolled spreadsheets |
| **Management System** | 8.1–8.9 | 150+ | Missing internal audit records, no management review, no risk assessment, document control failures, corrective action system not functioning |

**Total target:** ~1,500–2,000 high-quality synthetic examples for v1.

### Label distribution target

| Code | Target % | Rationale |
|---|---|---|
| `++` | 30% | Representative of well-run labs |
| `+` | 20% | Common — minor observations are frequent |
| `NC` | 25% | Core training signal — must include both Major and Minor |
| `NA` | 10% | Important for clauses that genuinely don't apply |
| `BLANK` | 15% | Critical — teaches the model to refuse when evidence is insufficient |

## JSONL schema

```json
{
  "document_type": "test_report|calibration_certificate|sampling_report|technical_record|management_record",
  "clause_ref": "7.8.3",
  "retrieved_clause_text": "Full text of the sub-clause from ISO 17025...",
  "document_excerpt": "Synthetic document text to classify...",
  "compliance_code": "++|+|NC|NA|BLANK",
  "nc_category": "Major|Minor|null",
  "rationale": "Explanation linking evidence to code...",
  "cited_excerpt": "Specific text from document_excerpt supporting the decision...",
  "confidence": 0.95,
  "naf4_non_conformity_statement": "Only populated if NC — draft finding statement...",
  "naf4_clause_no": "7.8.3",
  "generation_seed": 42,
  "variant_id": 1
}
```

## Quality checks

- Every label must be reproducible from the clause text + document excerpt alone.
- No synthetic document should resemble any real lab, customer, or personnel data.
- No row mixes multiple unrelated clauses.
- Held-out test set generated from different seeds than training set.
- Manual spot-check of 10% of synthetic labels before dataset is finalized.

## Train/Validation/Test split

| Split | % | Unique seeds | Purpose |
|---|---|---|---|
| Training | 70% | Seeds 0–999 | Fine-tuning |
| Validation | 15% | Seeds 1000–1499 | Early stopping, hyperparameter tuning |
| Test | 15% | Seeds 1500–1999 | Final evaluation (never seen during tuning) |

Additional test sets for robustness evaluation:
- Clean text (baseline)
- OCR-noisy text (character transpositions, merged words)
- Incomplete evidence (abrupt truncation)
- Clause-confusable cases (near-matches between 7.8.3 and 7.8.4)

## Warning

Do not generate training data by "mutating" real reports, even with names removed. The design explicitly forbids real report harvesting into the fine-tuning corpus. Use fully synthetic generation from clause templates and audit patterns only.
