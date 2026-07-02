# Implementation Phases — Local NABL/ISO/IEC 17025 Audit Discrepancy-Detection System

## Phase 1: Foundation — Knowledge Base & Ingestion

**Goal:** Build the static retrieval infrastructure and document ingestion pipeline.

- Parse `IOE17025.pdf` (ISO/IEC 17025:2017) into sub-clause chunks (clauses 4–8, Annexes A & B)
- Parse `202509020341-NABL-219-doc.pdf` into checklist items per sub-clause
- Build the RAG index: embed chunks via a local sentence transformer (`bge-small-en` / `e5-small`), store in ChromaDB / FAISS
- Implement the Ingestion & Normalization Layer: extract structured JSON from PDF/docx reports via `pdfplumber`, `python-docx`, `tesseract`
- Tag documents by type (test report vs calibration cert vs technical record) per NABL 219 taxonomy

**Deliverable:** A queryable clause knowledge base + ingestion pipeline that turns a raw report into structured sections.

**Files:** `architecture.md` (§4.1, §4.2)

---

## Phase 2: Core — Local Inference & Discrepancy Classification

**Goal:** Run the classifier that maps a document excerpt to a NABL 219 compliance code.

- Deploy local inference engine: Ollama with `llama3:8b-instruct-q4_K_M` (quantized for single GPU)
- Implement the Discrepancy Classifier prompt chain: retrieve relevant sub-clause → compare excerpt → emit `{clause_ref, compliance_code, rationale, cited_excerpt, confidence}`
- Enforce NABL 219 taxonomy: `++`, `+`, `NC`, `NA`, `BLANK` (blank = first-class "insufficient evidence" output)
- Wire confidence scoring and surface low-confidence flags distinctly
- No external API calls — enforce at network layer

**Deliverable:** A running classifier that takes a document section + retrieved clause and returns a structured, confidence-scored discrepancy candidate.

**Files:** `architecture.md` (§4.3, §4.4), `modelfile-config.md`

---

## Phase 3: Workflow — Human Review & NAF-4 Drafting

**Goal:** Build the human-in-the-loop gate that turns candidates into actionable findings.

- Implement the NAF-4 Draft Generator: pre-fill Non-Conformity Statement and Clause No. from classifier output; leave Acceptance, corrective actions, root cause blank for human
- Build the Human Auditor Review UI: queue of candidates with accept/reject/edit flows
- Enforce the architectural boundary: no candidate becomes a filed record without explicit human sign-off
- Implement Audit Log / Provenance Store: append-only log of input hash, clause chunk, model output, confidence, human decision, timestamp, auditor ID

**Deliverable:** A complete decision-support loop from raw report → candidate → human review → NAF-4 draft + audit trail.

**Files:** `architecture.md` (§4.5, §4.6, §4.7), `review-flow.md`

---

## Phase 4: Data — Synthetic Dataset & Fine-tuning

**Goal:** Train a task-specific adapter without ever touching real lab data.

- Build the synthetic data generation pipeline: generate synthetic audit reports from clause templates + NABL 219 checklist patterns
- Cover all 5 outcomes (`++`, `+`, `NC`, `NA`, `BLANK`) at sub-clause granularity
- Structure as JSONL with fields: `document_type`, `clause_ref`, `retrieved_clause_text`, `document_excerpt`, `compliance_code`, `rationale`, `cited_excerpt`, `confidence`, `naf4_*`
- Fine-tune a LoRA/QLoRA adapter via Axolotl / Unsloth / llama.cpp on synthetic data only
- Register adapter with Ollama via Modelfile (`temperature 0.15`, `top_p 0.85`, fixed seed)
- Held-out synthetic eval set for precision/recall per clause family
- Structural firewall: inference path and training path run as separate processes with no shared filesystem

**Deliverable:** A fine-tuned adapter registered in Ollama, evaluated against held-out synthetic test sets, with zero real data in the training pipeline.

**Files:** `dataset-guide.md`, `modelfile-config.md`, `adapter-strategy.md`

---

## Phase 5: Scale — Multi-adapter Routing & Broader Scope

**Goal:** Optimize precision and expand clause coverage beyond v1 scope.

- Evaluate held-out metrics per clause family; decide if adapter split is warranted
- If splitting: implement per-clause-family adapters (e.g., one for 7.8 reporting, one for 6.2 personnel, one for 8.x management system)
- Migrate serving from Ollama to vLLM for efficient multi-LoRA batching (if needed)
- Expand v1 scope (test reports + calibration certs) to cover additional document types: sampling reports, management system documentation
- Revisit open questions: bulk-confirm workflow for high-confidence compliant flags, retrieval eval baseline

**Deliverable:** A production-grade system with per-clause-family adapter routing, broader document-type coverage, and validated precision/recall.

**Files:** `adapter-strategy.md`, `architecture.md` (§7, §8)
