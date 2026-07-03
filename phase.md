# Implementation Phases — Local NABL/ISO/IEC 17025 Audit Discrepancy-Detection System

## Phase 1: Foundation — Knowledge Base & Ingestion

**Goal:** Build the static retrieval infrastructure and document ingestion pipeline.

**Tasks:**
- Parse `IOE17025.pdf` (ISO/IEC 17025:2017, clauses 4–8, Annexes A & B) into sub-clause chunks
- Parse `202509020341-NABL-219-doc.pdf` into checklist items per sub-clause (Lead Assessor + Technical Assessor checklists)
- Build the RAG index: embed chunks via `bge-small-en-v1.5` (384-dim), store in ChromaDB
- Implement Ingestion Layer: extract structured JSON from PDF/docx reports via `pdfplumber`, `python-docx`, `tesseract`
- Tag documents by type: test report, calibration cert, sampling report, technical record, management document
- Classify text at sub-clause granularity with chunk overlap of 10%

**Hardware:** 16 GB RAM, multi-core CPU for parsing; no GPU required

**Deliverable:** A queryable clause knowledge base (~500–800 sub-clause chunks) + ingestion pipeline that turns raw report → structured sections.

**Milestone criteria:**
- [ ] All 17025 sub-clauses in clauses 4–8 parsed and chunked
- [ ] NABL 219 checklists (Lead + Technical) cross-referenced to 17025 clauses
- [ ] RAG retrieval returns correct sub-clause for query in top-3 with ≥ 90% recall
- [ ] Ingestion pipeline successfully parses test report and calibration cert PDFs

**Files:** `architecture.md` (§4.1, §4.2)

---

## Phase 2: Core — Local Inference & Discrepancy Classification

**Goal:** Run the classifier that maps a document excerpt to a NABL 219 compliance code.

**Tasks:**
- Deploy Ollama with `llama3.1:8b-instruct-q4_K_M`
- Implement the classifier prompt chain: retrieve sub-clause → format prompt → emit `{clause_ref, compliance_code, nc_category, rationale, cited_excerpt, confidence}`
- Enforce NABL 219 taxonomy with BLANK as first-class "insufficient evidence" output (not an error state)
- Wire confidence scoring (0.0–1.0); surface low-confidence flags distinctly in queue
- Enforce no external API calls at network layer (firewall rules / no default route)

**Hardware:** 8–16 GB VRAM GPU (single consumer GPU); or CPU-only with Phi-3.5-mini

**Deliverable:** Running classifier that takes document section + retrieved clause and returns structured, confidence-scored discrepancy candidate.

**Milestone criteria:**
- [ ] Base model (no fine-tune) achieves ≥ 70% accuracy on synthetic eval set
- [ ] Format compliance ≥ 95% (valid JSON output)
- [ ] Inference latency ≤ 5 seconds per classification on target hardware
- [ ] BLANK output correctly triggered for designed insufficient-evidence cases

**Files:** `architecture.md` (§4.3, §4.4), `modelfile-config.md`

---

## Phase 3: Workflow — Human Review & NAF-4 Drafting

**Goal:** Build the human-in-the-loop gate that turns candidates into actionable findings.

**Tasks:**
- Implement NAF-4 Draft Generator: pre-fill Non-Conformity Statement and Clause No. from classifier output; leave Acceptance, corrective actions, root cause, signatures blank
- Build Human Auditor Review UI: queue with accept/reject/edit flows
- Enforce architectural boundary: no candidate becomes a filed record without explicit human sign-off
- Implement Audit Log / Provenance Store: append-only log of (document_hash, clause_chunk, model_output, confidence, human_decision, timestamp, auditor_id)
- Implement NC category (Major/Minor) presentation in UI

**Hardware:** Same as Phase 2; additional storage for audit log

**Deliverable:** Complete decision-support loop from raw report → candidate → human review → NAF-4 draft + audit trail.

**Milestone criteria:**
- [ ] Auditor can review, accept, reject, and edit candidates in UI
- [ ] NAF-4 draft correctly pre-fills finding and clause fields
- [ ] Every human decision is logged with full provenance
- [ ] No path exists to bypass the human review gate

**Files:** `architecture.md` (§4.5, §4.6, §4.7), `review-flow.md`

---

## Phase 4: Data — Synthetic Dataset & Fine-tuning

**Goal:** Train a task-specific LoRA adapter without ever touching real lab data.

**Tasks:**
- Build synthetic data generation pipeline: parameterized templates + multi-sample prompting
- Cover all 5 outcomes (`++`, `+`, `NC`, `NA`, `BLANK`) at sub-clause granularity
- Target: ~1,500–2,000 high-quality JSONL examples covering clauses 4–8
- Fine-tune LoRA adapter via Unsloth / Axolotl with r=16, alpha=32, lr=2e-4, all-linear targets, 2–3 epochs
- QLoRA (4-bit) for prototyping; LoRA (bf16) for final production run
- Register adapter with Ollama via Modelfile (temperature 0.15, top_p 0.85, seed 42)
- Held-out synthetic eval set for precision/recall per clause family
- Structural firewall: inference path and training path run as separate processes with no shared filesystem

**Hardware:** 12–24 GB VRAM GPU for QLoRA; 24+ GB VRAM for LoRA (bf16)

**Deliverable:** Fine-tuned adapter registered in Ollama, evaluated against held-out synthetic test sets, with zero real data in the training pipeline.

**Milestone criteria:**
- [ ] Synthetic dataset of ≥ 1,500 examples with verified labels
- [ ] Fine-tuned adapter achieves ≥ 85% accuracy on held-out test set
- [ ] Precision ≥ 80% per compliance code
- [ ] Format compliance ≥ 98%
- [ ] Zero real data in training pipeline (verified audit)
- [ ] No regression on non-fine-tuned capabilities (general instruction following preserved)

**Files:** `dataset-guide.md`, `modelfile-config.md`, `adapter-strategy.md`

---

## Phase 5: Scale — Multi-adapter Routing & Broader Scope

**Goal:** Optimize precision and expand clause coverage beyond v1.

**Tasks:**
- Evaluate held-out metrics per clause family; compare single adapter vs per-family performance
- If splitting: implement per-clause-family adapters (e.g., 7.8 reporting, 6.2 personnel, 8.x management)
- If needed: migrate serving from Ollama to vLLM for efficient multi-LoRA batching
- Expand v1 scope (test reports + calibration certs) to cover: sampling reports, technical records, management system documentation
- Revisit open questions: bulk-confirm workflow, retrieval eval baseline, synthetic data sign-off process
- Implement NC Major/Minor auto-categorization (if research supports it)

**Hardware:** 24+ GB VRAM GPU for multi-adapter serving

**Deliverable:** Production-grade system with per-clause-family adapter routing, broader document-type coverage, and validated precision/recall.

**Milestone criteria:**
- [ ] Per-clause-family adapters achieve ≥ 5% precision improvement over single adapter (or keep single if not)
- [ ] Additional document types (sampling, technical records) supported
- [ ] System handles batch processing of 10+ documents with acceptable throughput
- [ ] All open questions resolved with documented decisions

**Files:** `adapter-strategy.md`, `architecture.md` (§7, §8)
