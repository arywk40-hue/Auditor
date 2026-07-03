# Local ISO/IEC 17025 Audit Discrepancy-Detection System — Architecture & Design Doc

**Scope:** A decision-support tool that reads real NABL-style audit/assessment records (test reports, calibration certificates, technical records, management-system documentation) and flags candidate discrepancies against IS/ISO/IEC 17025:2017, for human auditor review. Every component below runs on local infrastructure — no discrepancy detection, embedding, or scoring step calls an external API.

---

## 1. Grounding: what "discrepancy" means in this domain

This isn't a generic "LLM reads a PDF" problem. NABL already has a formal discrepancy taxonomy and a formal output form, and the system should reproduce both rather than invent new ones — otherwise its output can't be dropped into an actual assessment file.

**Compliance taxonomy (from NABL 219 Assessor Checklists, Issue 02, Amend 02 — 01-Sep-2025):**

| Code | Meaning |
|---|---|
| `++` | Compliance |
| `+` | Compliance with remark |
| `NC` | Non-compliance (further categorized as **Major** or **Minor** per NABL 213) |
| `NA` | Not applicable |
| *(blank)* | Not assessed |

Non-conformities are classified as **Major** (systemic failure, absent clause requirement) or **Minor** (isolated lapse, procedural gap). The classifier should output the NC category when applicable.

**Output schema — NAF-4 ("Assessor's Summary on Non-Conformity"):**

Each flagged item ultimately needs to resolve into a record with these fields, because this is the form a human auditor actually files:

| Field | Source |
|---|---|
| Non-Conformity Statement | Drafted from classifier `rationale` |
| Cl. No. of ISO/IEC 17025:2017 / NABL specific criteria | From `clause_ref` |
| NC Classification (Major / Minor) | Determined by classifier + auditor |
| Acceptance / Non-acceptance | Human-only |
| Correction and/or corrective actions proposed by the CAB | Human/CAB-only |
| Root cause analysis | Human/CAB-only |
| Assessor's comments on corrective action | Human-only |
| Signature & Name of Technical Assessor | Human-only |
| Signature & Name of Lead Assessor | Human-only |
| Acceptance (Signature of CAB representative) | Human/CAB-only |

**Supporting NAF forms in NABL 219:**
- **NAF-1** — Assessment Schedule (lab details, dates, assessor team)
- **NAF-1A** — Attendance Sheet (opening/closing meeting)
- **NAF-3** — Calibration(s) witnessed
- **NAF-3A** — Details of Testing/Re-Testing Witnessed
- **NAF-4** — Assessor's Summary on Non-Conformity (the primary output form)
- **NAF-6** — Summary of Assessment (aggregated NC counts per clause, recommendations)
- **Form 71** — Recommended Authorized Signatories
- **Form 72** — Recommended Scope (Testing)
- **Form 73** — Recommended Scope (Calibration)
- **Form 74** — Declaration of Impartiality & Confidentiality

**Clause granularity:** NABL 219's checklist is indexed at the sub-clause level (e.g. `4.1.1`–`4.1.5`, `6.2.1`–`6.2.6a–f`, `7.1.1a–d`), not just top-level clauses. The system's clause knowledge base has to match this granularity or its citations will be too coarse to act on.

Everything downstream in this doc is built to feed *into* this taxonomy and these forms — not replace them.

---

## 2. Hard constraints

| Constraint | Design implication |
|---|---|
| Zero external API calls | No OpenAI/Anthropic/cloud LLM endpoints anywhere in the inference path. All models served locally. |
| Local-only models | Llama 3 / Mistral / Phi-class models (or fine-tuned smaller variants), served via Ollama or vLLM. |
| No real financial/lab data leaves the environment — ever | Applies at training, fine-tuning, *and* evaluation/inference time. |
| Training/fine-tuning: synthetic data only | Real audit reports may be used for local inference and evaluation, but never harvested into a training or fine-tuning corpus. |
| Decision-support, not autonomous approver | Every flagged discrepancy is a *candidate* until a human auditor accepts or rejects it. No auto-remediation, no auto-filing, no auto-closure. |
| NC Categorization (Major/Minor) | The system flags NCs but does not auto-categorize severity — that is an auditor judgment. |

---

## 3. High-level architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                        AIR-GAPPED / ISOLATED VLAN                    │
│                     (no route to public internet)                    │
│                                                                        │
│  ┌───────────────┐    ┌──────────────────┐    ┌───────────────────┐ │
│  │  Ingestion &   │    │  Clause Knowledge │    │   Local Inference  │ │
│  │  Normalization │───▶│  Base (RAG index) │───▶│   Engine (Ollama/  │ │
│  │  Layer         │    │  17025 + NABL 219 │    │   vLLM, on-prem)   │ │
│  └───────────────┘    └──────────────────┘    └─────────┬─────────┘ │
│         │                                                 │           │
│         │                                                 ▼           │
│         │                                    ┌───────────────────────┐│
│         │                                    │ Discrepancy Classifier ││
│         │                                    │ + Confidence Scoring  ││
│         │                                    └───────────┬───────────┘│
│         ▼                                                 ▼           │
│  ┌───────────────┐                          ┌───────────────────────┐│
│  │  Audit Log /   │◀─────────────────────────│  NAF-4 Draft Generator ││
│  │  Provenance    │                          │  (human review queue)  ││
│  │  Store         │                          └───────────┬───────────┘│
│  └───────────────┘                                        ▼           │
│                                              ┌───────────────────────┐│
│                                              │  Human Auditor Review  ││
│                                              │  UI (accept/reject/    ││
│                                              │  edit before filing)   ││
│                                              └───────────────────────┘│
└─────────────────────────────────────────────────────────────────────┘
```

Nothing in this diagram has an arrow leaving the box. That's the point — the "air-gapped / isolated VLAN" framing isn't decoration, it's the actual deployment requirement.

---

## 4. Component breakdown

### 4.1 Ingestion & Normalization Layer

**Purpose:** Turn heterogeneous lab documents (docx test reports, PDF calibration certificates, scanned records) into a normalized, clause-addressable representation.

- Local parsers only: `pandoc`, `python-docx`, `pdfplumber` / local OCR (e.g. `tesseract`) — no cloud OCR/parsing APIs.
- Output: structured JSON per document — `{document_id, document_type, sections[], extracted_fields{}, raw_text_by_page, nabl_forms_detected[]}`.
- Documents are tagged by type against the NABL 219 report taxonomy: test report vs. calibration certificate vs. sampling report vs. technical record vs. management-system document.
- Clause 7.8 (`Reporting of results`) has different mandatory-field requirements per document type:
  - **7.8.3** — Test reports: title, lab name/address, unique ID, customer name/address, item description, receipt/test dates, method ID, results with units, authorizer name/function/signature
  - **7.8.4** — Calibration certificates: all of 7.8.2 plus measurement conditions, measurement uncertainty, metrological traceability evidence
  - **7.8.5** — Sampling reports: sampling plan/method, location, environmental conditions
  - **7.8.6** — Statements of conformity: requires documented decision rule with risk level
  - **7.8.7** — Opinions and interpretations: must be clearly identified and authorized
  - **7.8.8** — Amendments: changes must be clearly identified with reason

### 4.2 Clause Knowledge Base (RAG index)

**Purpose:** Ground every discrepancy flag in a specific, citable sub-clause.

- Source corpus: full text of IS/ISO/IEC 17025:2017 (clauses 4–8, Annexes A & B) *plus* NABL 219's checklist items.
- NABL 219 contains two checklists: **Checklist 1 (Lead Assessor)** covering clauses 4–8, and **Checklist 2 (Technical Assessor)** with deeper technical sub-clause probes.
- Chunking strategy: **chunk at sub-clause granularity**. A chunk = one numbered sub-clause (e.g. `7.1.3`) plus its NABL 219 checklist line, compliance-code definition, and any NABL-specific criteria (NABL 133, 142, 143, 163).
- Embedding model: local sentence-embedding model (e.g. `bge-small-en-v1.5`, `e5-small-v2`, `all-MiniLM-L6-v2`) via `sentence-transformers`.
- Vector store: local (e.g. `chromadb`, `qdrant` self-hosted, or `faiss` flat index).
- This index is **static reference material** — built once from publicly available standards.

### 4.3 Local Inference Engine

**Purpose:** Run the actual LLM inference — retrieval-augmented classification of "does this extracted section satisfy sub-clause X".

- Serving stack: **Ollama** (simplest ops, single-node) or **vLLM** (batch throughput).
- Candidate models: Llama 3.1 8B (recommended default), Mistral 7B, Phi-3.5-mini (for constrained hardware).
- Model choice is a hardware/latency tradeoff — retrieval quality matters more than raw model size for this bounded classification task.
- **No network egress at inference time** — enforced at infrastructure level (firewall rules / no default route).

### 4.4 Discrepancy Classifier

**Purpose:** For each normalized document section, retrieve relevant sub-clause(s) and classify using the NABL 219 taxonomy.

- Prompt structure: retrieved sub-clause text + document excerpt → structured JSON with `{clause_ref, compliance_code, nc_category (if NC), rationale, cited_excerpt, confidence}`.
- **`blank`/"not assessed" is a first-class output, not an error state.**
- Confidence scoring: 0.0–1.0. Low-confidence flags are visually distinguished in the review queue.
- The classifier never writes back to source documents — only to the review queue (§4.6).
- For each `NC` finding, the classifier should suggest whether it is Major (systemic) or Minor (isolated), but the auditor makes the final determination.

### 4.5 NAF-4 Draft Generator

**Purpose:** Take an *auditor-accepted* discrepancy and pre-populate a draft NAF-4 record.

- Pre-filled from classifier output: Non-Conformity Statement, Clause No., NC category suggestion.
- Left blank for human/CAB: Acceptance/Non-acceptance, corrective actions, root cause analysis, assessor's comments, signatures.
- This generator produces a **draft**, never a filed record.

### 4.6 Human Auditor Review UI / Gate

**Purpose:** The control point enforcing "decision-support, not autonomous approver."

- Every classifier output lands in a review queue.
- Auditor actions: **Accept** (→ NAF-4 draft), **Reject** (→ logged with reason), **Edit then accept**.
- NC-coded items require individual review (no batch-accept).
- Low-confidence `++` flags may support bulk-confirm (open design question).
- **This gate cannot be bypassed** — not by config flag, not by trust mode, not by integration.

### 4.7 Audit Log / Provenance Store

**Purpose:** Record provenance for every classifier output and human decision.

- Local append-only log (Postgres audit table or content-addressed object store).
- Logged per item: input document hash, retrieved clause chunk, model output, confidence, human decision, timestamp, auditor ID.
- Separate from the training pipeline (§5).

---

## 5. Training / fine-tuning data pipeline (synthetic-only)

**Two hard-separated data paths:**

| Path | Data source | Used for | Ever touches training? |
|---|---|---|---|
| **Inference path** | Real lab audit reports, technical records, certificates | Live discrepancy detection at runtime | **No — never.** |
| **Training/eval path** | Synthetically generated audit reports (structurally realistic, no real data) | Fine-tuning + held-out evaluation | Yes — the *only* path allowed. |

**Synthetic generation method:**
- Generate synthetic documents programmatically using clause templates and NABL 219 checklist patterns.
- Cover all 5 outcomes (`++`, `+`, `NC`, `NA`, `blank`) at sub-clause granularity.
- Deliberately include realistic discrepancy shapes: missing decision-rule (§7.8.6), uncalibrated equipment (§6.4.6), incomplete traceability chain (§6.5.1), unauthorized signatory (§7.8.2/o), unresolved amendments (§7.8.8).
- **Structural firewall:** training and inference pipelines run as separate processes with no shared filesystem path.
- Evaluation: held-out synthetic test set for precision/recall per clause family, plus manual auditor review of live inference output.

---

## 6. Data flow boundary diagram

```
REAL DATA (audit reports, certificates, technical records)
        │
        ▼
  [Ingestion] → [RAG retrieval against static clause KB] → [Local LLM inference]
        │                                                         │
        │                                                         ▼
        │                                          [Discrepancy candidates, confidence-scored]
        │                                                         │
        │                                                         ▼
        │                                              [Human review gate — accept/reject/edit]
        │                                                         │
        └──────────────────────────► [Audit/provenance log] ◄─────┘

                              ✕ NO PATH FROM REAL DATA TO:
                              ✕   - training corpus
                              ✕   - fine-tuning dataset
                              ✕   - any external network endpoint
                              ✕   - any auto-filed/auto-approved record
```

---

## 7. Model sizing & deployment notes

- **Ollama** for single-machine, **vLLM** for batch throughput.
- 8B-class model (Llama 3.1 8B, Mistral 7B) with strong RAG layer outperforms larger model with weak retrieval.
- Phi-3.5-mini for constrained GPUs (classification is bounded — compare excerpt to clause, emit structured JSON).
- **QLoRA for prototyping, LoRA for production** — QLoRA (4-bit) enables rapid experimentation on consumer GPUs; standard LoRA (bf16) yields slightly higher quality for the final production run.
- Recommended hyperparameters (see `adapter-strategy.md` for details):
  - Rank `r=16`, alpha `=32`, dropout `0.1`
  - Learning rate `2e-4`, cosine schedule
  - Target modules: all linear layers (`q_proj, k_proj, v_proj, o_proj, gate_proj, up_proj, down_proj`)
  - Epochs: 2–3 (watch validation loss)

---

## 8. Open questions

1. **Bulk-confirm for high-confidence compliant flags** — validate with real auditors.
2. **v1 document scope** — test reports + calibration certs (7.8.3/7.8.4) are the tractable starting point.
3. **Retrieval evaluation baseline** — measure RAG-only pipeline before fine-tuning.
4. **Synthetic data sign-off** — who validates the generator's outputs before they enter the training set.
5. **NC Major/Minor categorization** — should the classifier suggest severity, or leave it entirely to the auditor?
