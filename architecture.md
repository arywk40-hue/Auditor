# Auditor
# Local ISO/IEC 17025 Audit Discrepancy-Detection System — Architecture & Design Doc

**Scope:** A decision-support tool that reads real NABL-style audit/assessment records (test reports, calibration certificates, technical records, management-system documentation) and flags candidate discrepancies against IS/ISO/IEC 17025:2017, for human auditor review. Every component below runs on local infrastructure — no discrepancy detection, embedding, or scoring step calls an external API.

---

## 1. Grounding: what "discrepancy" means in this domain

This isn't a generic "LLM reads a PDF" problem. NABL already has a formal discrepancy taxonomy and a formal output form, and the system should reproduce both rather than invent new ones — otherwise its output can't be dropped into an actual assessment file.

**Compliance taxonomy (from NABL 219 Assessor Checklist – 2, Technical Assessor):**

| Code | Meaning |
|---|---|
| `++` | Compliance |
| `+` | Compliance with remark |
| `NC` | Non-compliance |
| `NA` | Not applicable |
| *(blank)* | Not assessed |

**Output schema (from NABL 219, NAF-4 — "Assessor's Summary on Non-Conformity"):**

Each flagged item ultimately needs to resolve into a record with these fields, because this is the form a human auditor actually files:

- Non-Conformity Statement
- Cl. No. of ISO/IEC 17025:2017 / NABL specific criteria (if applicable)
- Acceptance / Non-acceptance
- Correction and/or corrective actions proposed by the CAB
- Root cause analysis
- Assessor's comments on corrective action

**Clause granularity:** NABL 219's checklist is indexed at the sub-clause level (e.g. `4.1.1`–`4.1.5`, `6.2.1`–`6.2.6a–f`, `7.1.1a–d`), not just top-level clauses. The system's clause knowledge base has to match this granularity or its citations will be too coarse to act on.

Everything downstream in this doc is built to feed *into* this taxonomy and this form — not replace them.

---

## 2. Hard constraints (from your brief)

| Constraint | Design implication |
|---|---|
| Zero external API calls | No OpenAI/Anthropic/cloud LLM endpoints anywhere in the inference path. All models served locally. |
| Local-only models | Llama 3 / Mistral / Phi-class models (or fine-tuned smaller variants), served via Ollama or vLLM. |
| No real financial/lab data leaves the environment — ever | Applies at training, fine-tuning, *and* evaluation/inference time. |
| Training/fine-tuning: synthetic data only | Real audit reports may be used for local inference and evaluation, but never harvested into a training or fine-tuning corpus. |
| Decision-support, not autonomous approver | Every flagged discrepancy is a *candidate* until a human auditor accepts or rejects it. No auto-remediation, no auto-filing, no auto-closure. |

These four constraints shape almost every design decision below, so I'll flag which constraint drives each choice as we go.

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

Nothing in this diagram has an arrow leaving the box. That's the point — the "air-gapped / isolated VLAN" framing isn't decoration, it's the actual deployment requirement given "zero external API calls" + "no real data leaves the environment."

---

## 4. Component breakdown

### 4.1 Ingestion & Normalization Layer

**Purpose:** Turn heterogeneous lab documents (docx test reports, PDF calibration certificates, scanned records) into a normalized, clause-addressable representation.

- Local parsers only: `pandoc`, `python-docx`, `pdfplumber` / local OCR (e.g. `tesseract`) — no cloud OCR/parsing APIs.
- Output: structured JSON per document — `{document_id, document_type, sections[], extracted_fields{}, raw_text_by_page}`.
- Documents are tagged by type against the NABL 219 report taxonomy where possible (test report vs. calibration certificate vs. sampling report vs. technical record vs. management-system document), since clause 7.8 (`Reporting of results`) has different mandatory-field requirements for each (7.8.3 test reports, 7.8.4 calibration certificates, 7.8.5 sampling reports).
- **Constraint link:** this layer never calls out — everything above must run against on-box or LAN-local parsing libraries. If OCR is needed for scanned documents, it must be a local model (e.g. Tesseract, or a local vision-language model), not a cloud OCR API.

### 4.2 Clause Knowledge Base (RAG index)

**Purpose:** Ground every discrepancy flag in a specific, citable sub-clause — not a vague "seems non-compliant."

- Source corpus: the full text of IS/ISO/IEC 17025:2017 (clauses 4–8, Annexes A & B) *plus* NABL 219's checklist items, since the checklist is where the standard's prose gets turned into assessable line items (e.g. 17025 §6.2.5 becomes six separately-checkable sub-items a–f in NABL 219).
- Chunking strategy: **chunk at sub-clause granularity**, not paragraph or page granularity. A chunk = one numbered sub-clause (e.g. `7.1.3`) plus its associated NABL 219 checklist line and compliance-code definition. This matches the granularity auditors actually cite against.
- Embedding model: local sentence-embedding model (e.g. `bge-small-en`, `e5-small`, or similar — run via `sentence-transformers` locally, no embedding API calls).
- Vector store: local (e.g. `chromadb`, `qdrant` self-hosted, or `faiss` flat index) — persisted on-disk within the isolated environment.
- This index is **static reference material**, not something derived from real audit reports. It's built once from the standard + checklist text (both of which are non-sensitive, publicly available documents) and doesn't need to be rebuilt per-lab.

### 4.3 Local Inference Engine

**Purpose:** Run the actual LLM inference — retrieval-augmented classification of "does this extracted section satisfy sub-clause X" — entirely on local compute.

- Serving stack: **Ollama** (simplest ops, good for single-node) or **vLLM** (better throughput if batch-processing many reports).
- Candidate models: Llama 3 (8B or 70B depending on available GPU), Mistral (7B or a Mixture-of-Experts variant), or Phi (3/3.5) for lower-resource deployments. Model choice is a hardware/latency tradeoff, not a correctness one — see §7.
- **No model in this stack should have any network egress capability at inference time.** This is enforced at the infrastructure level (firewall rules / no default route), not just by "the code doesn't call an API" — because a compromised dependency calling home is a real failure mode you want blocked at the network layer, not just the application layer.
- Fine-tuning (optional, see §5): if you fine-tune a smaller local model for this task, the base model is still open-weight and locally hosted; only the *training data* changes per the synthetic-data constraint below.

### 4.4 Discrepancy Classifier

**Purpose:** For each normalized document section, retrieve the relevant sub-clause(s), and classify: compliant / compliant-with-remark / non-compliant / not-applicable / insufficient-evidence-to-assess — i.e., reproduce the NABL 219 `++/+/NC/NA/blank` taxonomy, not a bespoke one.

- Prompt structure: retrieved sub-clause text + relevant document excerpt → structured output (JSON) with `{clause_ref, compliance_code, rationale, cited_excerpt, confidence}`.
- **`insufficient-evidence-to-assess` maps to NABL's blank/"not assessed" code and is a first-class output, not an error state.** A system that forces every item into compliant/non-compliant when the source document genuinely doesn't contain enough information to judge is worse than one that honestly flags "couldn't determine — needs auditor's direct inspection," because the former erodes auditor trust the first time it's caught confabulating.
- Confidence scoring: since this is decision support, every flagged discrepancy carries a confidence score, and low-confidence flags should be visually distinguished (not hidden) in the review queue — the auditor decides what "low enough to double-check personally" means, the system doesn't decide for them.
- **This component never writes back to the source document or any downstream system.** It only writes to the review queue described in §4.6.

### 4.5 NAF-4 Draft Generator

**Purpose:** Take an *auditor-accepted* discrepancy and pre-populate a draft NAF-4 (Assessor's Summary on Non-Conformity) record, in NABL's actual field structure, so the auditor is editing/finalizing rather than starting from a blank form.

- Fields pre-filled from the classifier output: Non-Conformity Statement (drafted from `rationale`), Clause No. (from `clause_ref`).
- Fields left blank for the human: Acceptance/Non-acceptance, corrective actions proposed by the CAB, root cause analysis, assessor's comments — because these require judgment, lab-side input, or authority the system doesn't have and shouldn't simulate.
- **This generator produces a draft, never a filed record.** It has no write access to whatever system of record holds finalized NAF-4s; that boundary is enforced by the human-in-the-loop gate in §4.6, not by convention.

### 4.6 Human Auditor Review UI / Gate

**Purpose:** This is the actual control point for the "decision-support tool, not autonomous approver" requirement — everything upstream produces *candidates*, and nothing becomes an actual finding, report edit, or filed record without passing through here.

- Every classifier output lands in a review queue, never directly in an output report or NC log.
- Auditor actions per item: **Accept** (→ becomes an editable NAF-4 draft per §4.5), **Reject** (→ logged with optional reason, removed from active queue), **Edit then accept** (→ auditor-modified version becomes the draft).
- No batch "accept all" for NC-coded items — high-severity flags should require individual review, even if low-confidence "compliant" flags might reasonably support a lighter-touch bulk-confirm workflow. (This is a judgment call the actual deployment team should validate with real assessors — flagging it here as an open design question rather than a settled default.)
- **This is the single most important architectural boundary in the whole system.** Every other design decision is secondary to making sure this gate can't be bypassed — not by a config flag, not by a "trusted mode," not by an integration that writes past it.

### 4.7 Audit Log / Provenance Store

**Purpose:** Record, for every classifier output and every human decision, enough provenance to answer "why did the system flag this" and "who accepted/rejected it and when" — both for auditor trust and because an audit-support tool that can't itself be audited is a liability.

- Local append-only log (e.g. local Postgres with an audit table, or a local object store with content-addressed records) — again, no external logging/telemetry service.
- Logged per item: input document hash, retrieved clause chunk(s), model output, confidence score, human decision, timestamp, reviewing auditor ID.
- This store never contains model *weights* or *training* data — it's operational logging, separate from §5.

---

## 5. Training / fine-tuning data pipeline (synthetic-only)

This is worth its own section because "real audit reports may be used for local inference/evaluation but never for training data extraction or fine-tuning corpora" is a distinction that's easy to blur in practice if the pipeline isn't structurally separated.

**Two hard-separated data paths:**

| Path | Data source | Used for | Ever touches training? |
|---|---|---|---|
| **Inference path** | Real lab audit reports, technical records, certificates | Live discrepancy detection at runtime | **No — never.** |
| **Training/eval path** | Synthetically generated audit reports (structurally realistic, no real lab/customer/personnel data) | Fine-tuning + held-out evaluation of the local model | Yes — this is the *only* path allowed to touch training. |

**How synthetic training data gets generated**, since it needs to be realistic enough to be useful without being (or containing) real data:

- Generate synthetic "audit report" documents programmatically or via the local LLM itself, using the clause structure and NABL 219 checklist as templates — e.g. generate a synthetic calibration certificate missing a required field from §7.8.4, or a synthetic technical record with an unresolved amendment-tracking gap (§7.5.2), and label it with the correct NC code.
- Synthetic data generation should deliberately cover the *shape* of realistic discrepancies (missing decision-rule statement, uncalibrated-equipment-in-use, incomplete traceability chain, unauthorized personnel signing a report) without any of it being lifted from or derived from a real report. This is a generation task, not an extraction task — the synthetic-data generator should never take a real report as input.
- **Structural firewall, not just a policy statement:** the synthetic-data generation pipeline and the real-document inference pipeline should run as genuinely separate services/processes with no shared filesystem path, so "never for training" is enforced by the system's file permissions and process boundaries, not only by a written rule someone has to remember to follow.
- Evaluation: held-out synthetic test set for automated metrics (precision/recall per clause category), *plus* a periodic manual evaluation where auditors review live inference-path output on real reports — but that manual evaluation loop feeds back into *prompt engineering / retrieval tuning*, not into a training corpus. If someone later wants to fine-tune on patterns observed in real-world auditor corrections, that would need a separate, explicit privacy/legal review before any real data crosses into a training pipeline — it's out of scope for this design as constrained.

---

## 6. Data flow, restated as a boundary diagram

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

Practical guidance, not a hard requirement — the constraints in §2 are model-agnostic as long as inference stays local:

- **Ollama** is the simpler starting point for a single-machine or small-team deployment (easy model management, good for Llama 3 8B / Mistral 7B / Phi-3).
- **vLLM** is worth the extra ops complexity if you need to batch-process many reports concurrently or need higher throughput — it's built for that, Ollama isn't.
- For a first working system, an 8B-class model (Llama 3 8B, or a similarly-sized Mistral variant) with a solid RAG layer will likely outperform a larger model with weak retrieval, since the task is fundamentally "find the right sub-clause and compare it carefully to a short excerpt" rather than open-ended reasoning. Retrieval quality (§4.2's chunking granularity) probably matters more than raw model size here.
- If GPU resources are constrained, Phi-3/3.5-class models are worth evaluating for the classification step specifically, since it's a fairly bounded task (compare excerpt to clause, emit structured output) rather than long-form generation.

---

## 8. Open questions worth resolving before build

Flagging these explicitly rather than silently picking defaults, since they affect real workflow and are better decided with the assessors who'll actually use this:

1. **Bulk-confirm for high-confidence compliant flags** (§4.6) — reasonable efficiency gain, but worth validating with real auditors before deciding it's safe, especially given how easy it is for "high confidence" to be miscalibrated on an out-of-distribution report.
2. **Which document types are in scope for v1** — test reports and calibration certificates (clause 7.8.3/7.8.4) are probably the highest-value, most tractable starting point; management-system documentation (clause 8) involves more organizational/procedural judgment and may be a harder v2 target.
3. **Retrieval evaluation baseline** — before fine-tuning anything, it's worth measuring how far a strong RAG-only pipeline (no fine-tuning) gets, since that's a much lower-risk starting point given the synthetic-data-only constraint on fine-tuning.
4. **Who signs off on the synthetic-data generator's outputs before they enter the training set** — since it's the one place where "structurally realistic but not real" is a judgment call rather than a mechanical rule.