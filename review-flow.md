# Review Flow — NABL 219 Audit Discrepancy Review Process

## Overview

The review flow defines how the system presents discrepancy candidates to the human auditor, how the auditor evaluates them, and how they flow into the NAF-4 filing process.

## Seven-step clean review flow

```
1. READ document context
        │
        ▼
2. RETRIEVE exact clause/sub-clause from knowledge base
        │
        ▼
3. EXTRACT supporting evidence from document
        │
        ▼
4. CLASSIFY with one NABL 219 code (++/+/NC/NA/BLANK)
        │
        ▼
5. ASSIGN confidence score (0.0–1.0)
        │
        ▼
6. SEND to human review queue
        │
        ▼
7. IF ACCEPTED → draft NAF-4 finding fields
   IF REJECTED  → log with reason
   IF EDITED    → auditor-modified version becomes the draft
```

## Step details

### Step 1: Read document context
The Ingestion Layer parses the document and produces structured JSON with sections, extracted fields, and raw text. The reviewer (human or system) gets the document type, date, lab identifier, and key metadata.

### Step 2: Retrieve exact clause
The RAG system retrieves the most relevant sub-clause chunk from the Clause Knowledge Base. Retrieval is at **sub-clause granularity** (e.g., `7.8.4` not just `7.8`), matching how NABL 219 assessors actually check.

### Step 3: Extract supporting evidence
The system identifies the specific text from the document that is relevant to the retrieved sub-clause. This is the `cited_excerpt` in the classifier output.

### Step 4: Classify
The classifier assigns one of five NABL 219 codes:
- `++` — Compliance: excerpt clearly satisfies the sub-clause
- `+` — Compliance with remark: satisfies but improvement noted
- `NC` — Non-compliance: excerpt violates the sub-clause (specify Major or Minor)
- `NA` — Not applicable: sub-clause does not apply to this document/lab
- `BLANK` — Not assessed: insufficient evidence to decide

**NC categorization:**
- **Major NC**: Systemic failure — clause requirement entirely absent, or failure affects multiple areas. Examples: no internal audit program (§8.8), no proficiency testing participation (§7.7), no management review (§8.9).
- **Minor NC**: Isolated lapse — procedural gap that does not compromise overall system integrity. Examples: single missing signature on one report, one piece of equipment past calibration date.

### Step 5: Assign confidence
The classifier outputs a confidence score (0.0–1.0). Low-confidence flags (< 0.7) are visually distinguished in the review queue. The auditor decides what threshold to act on.

### Step 6: Human review queue
Every candidate lands in the queue. The auditor can:
- **Accept** → proceeds to NAF-4 draft generator
- **Reject** → logged with optional reason, removed from active queue
- **Edit then accept** → auditor modifies classifier output before NAF-4 draft

**Rules:**
- NC-coded items require individual review (no batch accept)
- Low-confidence `++` items may be bulk-confirmed (if configured)

### Step 7: NAF-4 draft
If accepted, the NAF-4 Draft Generator pre-fills:
- Non-Conformity Statement (from `rationale`)
- Cl. No. of ISO/IEC 17025:2017 (from `clause_ref`)
- NC category (Major/Minor suggestion)

Left for the human/CAB:
- Acceptance / Non-acceptance
- Correction and corrective actions
- Root cause analysis
- Assessor's comments
- Signatures

## Mistakes to avoid

| Mistake | Why it matters |
|---|---|
| Inventing clauses, lab facts, or corrective actions | Breaks auditor trust — fabricated evidence undermines the entire system |
| Writing NC as if model is assessor or CAB | The model is a decision-support tool, not the decision-maker |
| Hiding low-confidence outputs | Surfaces uncertainty — the auditor needs to know when the system is unsure |
| Compressing sub-clauses into top-level labels | Citations become too coarse to act on |
| Mixing observation, rationale, and filing language | Blurs the line between candidate finding and final record |

## Standard output format

```
Document: <document_id> (<document_type>)
Clause:   <clause_ref>
Evidence: <cited_excerpt>
Code:     <compliance_code> [<nc_category>]
Conf:     <confidence>
Review:   [Pending / Accepted / Rejected / Edited]
NAF-4:    <draft if accepted>
```

## References

- NABL 219 — Assessment Forms and Checklist (based on ISO/IEC 17025:2017), Issue 02, Amend 02 (01-Sep-2025)
- NABL 210 — Assessor Guide, Issue 07 (22-Jan-2020)
- NABL 213 — Operational Manual for Online Assessment (For Assessors), Issue 01 (23-Apr-2019)
- ISO/IEC 17025:2017 — General Requirements for the Competence of Testing and Calibration Laboratories
