"""
Synthetic Data Generator for NABL/17025 Discrepancy Classifier

Generates a JSONL dataset of synthetic audit document excerpts labeled with
NABL 219 compliance codes (++/+/NC/NA/BLANK) at sub-clause granularity.

Usage:
    python generate_synthetic_data.py --output dataset.jsonl --num-samples 100
"""

import argparse
import json
import random
import hashlib
from dataclasses import dataclass, field, asdict
from typing import Optional

random.seed(42)

# ---------------------------------------------------------------------------
# Clause definitions — ISO/IEC 17025:2017 sub-clauses relevant to v1 scope
# ---------------------------------------------------------------------------

@dataclass
class ClauseTemplate:
    ref: str
    title: str
    text: str
    document_types: list[str]
    applicability: str  # "all" | "testing" | "calibration" | "both"

CLAUSE_TEMPLATES: list[ClauseTemplate] = [
    # --- 7.8 Reporting of results ---
    ClauseTemplate("7.8.2", "Common requirements for reports",
        "Each report shall include: title, name and address of the laboratory, "
        "unique identification number, name and address of customer, description of item, "
        "date of receipt and date of testing/calibration, identification of method used, "
        "results with units of measurement, name/function/signature of authorizer, date of issue.",
        ["test_report", "calibration_certificate"], "both"),
    ClauseTemplate("7.8.3", "Specific requirements for test reports",
        "In addition to 7.8.2, test reports shall include: information on specific test conditions, "
        "statement of conformity when relevant, measurement uncertainty where applicable, "
        "opinions and interpretations where appropriate, information required by specific methods.",
        ["test_report"], "testing"),
    ClauseTemplate("7.8.4", "Specific requirements for calibration certificates",
        "In addition to 7.8.2, calibration certificates shall include: measurement conditions, "
        "measurement uncertainty and its evaluation, metrological traceability evidence, "
        "statement of conformity when relevant, information about environmental conditions.",
        ["calibration_certificate"], "calibration"),
    ClauseTemplate("7.8.6", "Reporting statements of conformity",
        "When a statement of conformity is provided, the laboratory shall document the decision rule "
        "employed, taking into account the level of risk (false accept, false reject). "
        "The statement shall identify which results it applies to and which specifications are met or not met.",
        ["test_report", "calibration_certificate"], "both"),
    ClauseTemplate("7.8.8", "Amendments to reports",
        "When an issued report needs to be changed or re-issued, any change of information "
        "shall be clearly identified and, where appropriate, the reason for the change shall be included.",
        ["test_report", "calibration_certificate"], "both"),

    # --- 6.2 Personnel ---
    ClauseTemplate("6.2.2", "Personnel competence",
        "The laboratory shall document the competence requirements for each function influencing "
        "laboratory activities. Personnel shall be competent to perform laboratory activities "
        "for which they are responsible.",
        ["test_report", "calibration_certificate"], "both"),
    ClauseTemplate("6.2.5", "Personnel authorization",
        "The laboratory shall authorize personnel to perform specific laboratory activities, "
        "including but not limited to: development of methods, verification of methods, "
        "reporting of results, and signing of reports.",
        ["test_report", "calibration_certificate"], "both"),
    ClauseTemplate("6.2.6", "Personnel records",
        "The laboratory shall maintain records of personnel, including: name and job title, "
        "description of duties, records of competence, authorization records, training records, "
        "and dates of competence assessments.",
        ["test_report", "calibration_certificate"], "both"),

    # --- 6.4 Equipment ---
    ClauseTemplate("6.4.6", "Equipment calibration",
        "The laboratory shall establish a calibration program for equipment that significantly "
        "affects the validity of results. Equipment shall be calibrated before use and at "
        "specified intervals. Equipment shall be labeled with calibration status and due date.",
        ["test_report", "calibration_certificate"], "both"),
    ClauseTemplate("6.4.13", "Equipment records",
        "Records of equipment shall include: identity, manufacturer, model, serial number, "
        "location, calibration dates, maintenance records, damage or malfunction records, "
        "and verification records.",
        ["test_report", "calibration_certificate"], "both"),

    # --- 7.7 Quality assurance ---
    ClauseTemplate("7.7.1", "Monitoring validity of results",
        "The laboratory shall monitor its performance by comparison with results of other laboratories "
        "where available and appropriate. This includes participation in proficiency testing (PT) "
        "and interlaboratory comparisons (ILC). The laboratory shall plan and review such activities.",
        ["test_report", "calibration_certificate"], "both"),

    # --- 8.8 Internal audits ---
    ClauseTemplate("8.8.1", "Internal audit requirements",
        "The laboratory shall conduct internal audits at planned intervals to ensure that its "
        "operations continue to comply with the management system and ISO/IEC 17025. "
        "An audit program shall be planned and documented.",
        ["management_record"], "all"),
    ClauseTemplate("8.8.2", "Internal audit records",
        "The internal audit records shall include: audit plan, audit checklist, "
        "non-conformities identified, corrective actions taken, and audit report.",
        ["management_record"], "all"),

    # --- 7.1 Contract review ---
    ClauseTemplate("7.1.1", "Contract review requirements",
        "The laboratory shall review requests, tenders and contracts to ensure that: "
        "requirements are adequately defined; the laboratory has the capability to meet them; "
        "and appropriate methods are selected.",
        ["test_report", "calibration_certificate"], "both"),
    ClauseTemplate("7.1.3", "Decision rule in contracts",
        "When the customer requests a statement of conformity, the decision rule shall be "
        "clearly defined and communicated to and agreed with the customer.",
        ["test_report", "calibration_certificate"], "both"),

    # --- 7.5 Technical records ---
    ClauseTemplate("7.5.1", "Technical record content",
        "Technical records shall contain sufficient information to enable the repetition of "
        "laboratory activities under conditions as close as possible to the original. "
        "Records shall include the identity of personnel performing the work.",
        ["test_report", "calibration_certificate"], "both"),
    ClauseTemplate("7.5.2", "Technical record amendments",
        "Amendments to technical records shall be traceable to previous versions or to "
        "original observations. Both original and amended data shall be retained.",
        ["test_report", "calibration_certificate"], "both"),

    # --- 7.10 Nonconforming work ---
    ClauseTemplate("7.10.1", "Nonconforming work management",
        "The laboratory shall have a documented procedure for managing nonconforming work. "
        "Actions shall include: identification, documentation, evaluation, segregation, "
        "notification to customer, and authorization to resume work.",
        ["management_record"], "all"),
]

# ---------------------------------------------------------------------------
# Synthetic lab names, equipment, personnel
# ---------------------------------------------------------------------------

LAB_NAMES = [
    "Apex Analytical Labs", "Precision Test House", "AccuCal Laboratories",
    "Veritas Testing Services", "Benchmark Calibration Centre", "MetroLab Solutions",
    "Sterling Analytical", "Quantum Testing Labs", "Pinnacle Calibration Services",
    "Vigilant Test House", "Elite Analytical Services", "Prime Calibration Centre",
]

EQUIPMENT_TYPES = [
    "Digital Balance", "Thermometer", "pH Meter", "Spectrophotometer",
    "Micropipette", "Analytical Balance", "Oven", "Centrifuge",
    "Pressure Gauge", "Multimeter", "Viscometer", "Conductivity Meter",
]

PERSONNEL_NAMES = [
    "Dr. A. Sharma", "Dr. P. Verma", "Mr. R. Kumar", "Ms. S. Patel",
    "Mr. M. Singh", "Dr. L. Nair", "Ms. K. Joshi", "Mr. D. Gupta",
]

AUTHORIZED_SIGNATORIES = [
    "Dr. A. Sharma (Technical Manager)", "Mr. R. Kumar (Quality Manager)",
    "Dr. P. Verma (Laboratory Manager)", "Ms. S. Patel (Authorized Signatory)",
]

# ---------------------------------------------------------------------------
# Document generators
# ---------------------------------------------------------------------------

def gen_lab_name() -> str:
    return random.choice(LAB_NAMES)

def gen_equipment() -> str:
    return f"{random.choice(EQUIPMENT_TYPES)} (SN: {random.randint(1000,9999)})"

def gen_personnel() -> str:
    return random.choice(PERSONNEL_NAMES)

def gen_authorizer() -> str:
    return random.choice(AUTHORIZED_SIGNATORIES)

def gen_report_id() -> str:
    return f"TR-{random.randint(20000,99999)}"

def gen_cert_id() -> str:
    return f"CC-{random.randint(10000,19999)}"

def gen_date() -> str:
    m = random.randint(1, 12)
    d = random.randint(1, 28)
    y = random.choice([2024, 2025, 2026])
    return f"{y:04d}-{m:02d}-{d:02d}"

def gen_test_report() -> str:
    return (
        f"LABORATORY: {gen_lab_name()}\n"
        f"REPORT NO: {gen_report_id()}\n"
        f"CUSTOMER: {random.choice(['ABC Industries', 'XYZ Pharma', 'PQR Engineering', 'MNP Chemicals', 'Delta Materials', 'Omega Analytical', 'Sigma Instruments', 'Gamma Labs'])}\n"
        f"ITEM: {random.choice(['Water Sample', 'Steel Plate', 'Pharmaceutical Raw Material', 'Soil Sample'])}\n"
        f"DATE OF RECEIPT: {gen_date()}\n"
        f"DATE OF TEST: {gen_date()}\n"
        f"METHOD: {random.choice(['IS 3025', 'ASTM E18', 'USP <795>', 'IS 2062'])}\n"
        f"RESULTS: {random.uniform(10, 100):.2f} {random.choice(['ppm', 'mg/L', 'N/mm2', '%'])}\n"
        f"AUTHORIZER: {gen_authorizer()}\n"
        f"DATE OF ISSUE: {gen_date()}\n"
    )

def gen_calibration_cert() -> str:
    return (
        f"CALIBRATION CERTIFICATE\n"
        f"LABORATORY: {gen_lab_name()}\n"
        f"CERTIFICATE NO: {gen_cert_id()}\n"
        f"CUSTOMER: {random.choice(['ABC Industries', 'XYZ Pharma', 'PQR Engineering', 'MNP Chemicals', 'Delta Materials', 'Omega Analytical', 'Sigma Instruments', 'Gamma Labs'])}\n"
        f"EQUIPMENT: {gen_equipment()}\n"
        f"DATE OF CALIBRATION: {gen_date()}\n"
        f"CALIBRATION METHOD: {random.choice(['In-house method CL-01', 'ISO 8655', 'NABL 141', 'EURAMET cg-18'])}\n"
        f"MEASUREMENT UNCERTAINTY: ±{random.uniform(0.1, 2.0):.2f} {random.choice(['mg', '°C', 'μm', 'mbar'])}\n"
        f"TRACEABILITY: {random.choice(['NPL India', 'NIST', 'PTB Germany'])}\n"
        f"ENVIRONMENT: {random.choice(['23.0±1°C, 45±5% RH', '20.0±2°C, 50±10% RH', '25.0±1°C, 40±5% RH'])}\n"
        f"AUTHORIZER: {gen_authorizer()}\n"
        f"DATE OF ISSUE: {gen_date()}\n"
    )

def gen_management_record() -> str:
    return (
        f"INTERNAL AUDIT RECORD\n"
        f"LABORATORY: {gen_lab_name()}\n"
        f"AUDIT DATE: {gen_date()}\n"
        f"AUDITOR: {gen_personnel()}\n"
        f"CLAUSES AUDITED: {random.choice(['4-8', '6.2, 6.4, 7.8', '8.8, 8.9', 'All technical clauses'])}\n"
        f"AUDIT TYPE: {random.choice(['Planned', 'For-cause', 'Follow-up'])}\n"
    )

DOCUMENT_GENERATORS = {
    "test_report": gen_test_report,
    "calibration_certificate": gen_calibration_cert,
    "management_record": gen_management_record,
}

# ---------------------------------------------------------------------------
# Discrepancy application
# ---------------------------------------------------------------------------

def apply_discrepancy(doc_text: str, clause: ClauseTemplate, code: str) -> tuple[str, str, Optional[str], float]:
    """
    Modify doc_text to create a specific compliance scenario.
    Returns (modified_text, rationale, cited_excerpt, confidence).
    """
    lines = doc_text.split("\n")
    original_lines = list(lines)

    if code == "++":
        return (doc_text,
                f"The document satisfies {clause.ref} — all required elements are present.",
                random.choice([l for l in lines if l.strip()]) if any(l.strip() for l in lines) else "",
                0.90 + random.random() * 0.10)

    elif code == "+":
        # Minor observation: all present but one element is borderline
        remark = random.choice([
            "signature area slightly smudged but legible",
            "method reference uses abbreviated form",
            "date format inconsistent with lab SOP",
            "unit notation uses non-preferred symbol",
        ])
        cited = random.choice([l for l in lines if l.strip()]) if any(l.strip() for l in lines) else ""
        return (doc_text,
                f"The document satisfies {clause.ref} with a minor observation ({remark}).",
                cited,
                0.80 + random.random() * 0.15)

    elif code == "NC":
        # Systematic removal of a required element
        nc_type = random.choice(["Major", "Minor"])

        if clause.ref == "7.8.2" or clause.ref == "7.8.3" or clause.ref == "7.8.4":
            # Remove authorizer line
            modified = "\n".join(l for l in lines if "AUTHORIZER" not in l)
            cited = "Missing authorizer/signature"
            rationale = f"{clause.ref} requires name/function/signature of authorizer — not present in document."

        elif clause.ref == "7.8.6":
            # Remove or obfuscate decision rule
            modified = doc_text + "\nStatement of conformity: N/A\n"
            cited = "Statement of conformity: N/A"
            rationale = f"{clause.ref} requires a documented decision rule with risk level — none provided."

        elif clause.ref == "6.2.5" or clause.ref == "6.2.6":
            modified = doc_text
            cited = "No authorization records found"
            rationale = f"{clause.ref} requires documented authorization of personnel — no records available."

        elif clause.ref == "6.4.6":
            modified = doc_text.replace("CALIBRATION METHOD", "VERIFICATION METHOD")
            cited = "Equipment calibration due date not specified"
            rationale = f"{clause.ref} requires a calibration program with specified intervals — intervals not documented."

        elif clause.ref == "7.7.1":
            modified = doc_text
            cited = "No PT/ILC participation recorded"
            rationale = f"{clause.ref} requires PT/ILC participation — no evidence found."

        elif clause.ref == "7.5.2":
            modified = doc_text
            cited = "Amendments not traceable to original"
            rationale = f"{clause.ref} requires amendments to be traceable to original records — not the case."

        elif clause.ref == "7.10.1":
            modified = doc_text
            cited = "No NC management procedure"
            rationale = f"{clause.ref} requires a documented procedure for nonconforming work — none exists."

        elif clause.ref == "8.8.1" or clause.ref == "8.8.2":
            modified = doc_text.replace("AUDIT TYPE", "AUDIT TYPE: Not yet scheduled")
            cited = "No internal audit conducted"
            rationale = f"{clause.ref} requires planned internal audits — no audit records found."

        elif clause.ref == "7.1.1":
            modified = doc_text
            cited = "Contract review not documented"
            rationale = f"{clause.ref} requires documented contract review — no evidence found."

        else:
            modified = doc_text
            cited = "Required evidence absent"
            rationale = f"{clause.ref} requirements not fully met — evidence insufficient."

        if nc_type == "Major":
            confidence = 0.85 + random.random() * 0.12
        else:
            confidence = 0.75 + random.random() * 0.15

        return (modified, rationale, cited, confidence)

    elif code == "NA":
        # Mark the document as mismatched type — clause doesn't apply to this document
        doc_type_tag = clause.document_types[0] if clause.document_types else "this document"
        if clause.ref.startswith("7.8.4") or clause.ref.startswith("7.8.6"):
            prefix = f"[NA — Document type mismatch: this is a Test Report, but {clause.ref} applies to Calibration Certificates]\n"
        elif clause.ref.startswith("7.8.3") and "calibration" in doc_text:
            prefix = f"[NA — Document type mismatch: this is a Calibration Certificate, but {clause.ref} applies to Test Reports]\n"
        elif clause.ref in ("8.8.1", "8.8.2", "7.10.1"):
            prefix = f"[NA — Document type mismatch: this is a routine Test Report, but {clause.ref} applies to Management Records]\n"
        else:
            prefix = f"[NA — {clause.ref} is not applicable to this document type]\n"
        modified = prefix + doc_text
        return (modified,
                f"{clause.ref} is not applicable to this document type — no relevant evidence expected.",
                prefix.strip(),
                0.95 + random.random() * 0.05)

    elif code == "BLANK":
        # Truncate document to show it's incomplete — insufficient evidence
        lines = doc_text.split("\n")
        n_keep = random.randint(1, max(1, len(lines) // 3))
        truncated = lines[:n_keep]
        truncated.append("[EXCERPT ENDS — Document incomplete, further pages required]")
        modified = "\n".join(truncated)
        cited = "Insufficient evidence to determine compliance"
        rationale = f"{clause.ref} cannot be assessed from the provided document excerpt — evidence is incomplete."
        return (modified, rationale, cited, 0.30 + random.random() * 0.25)

    return (doc_text, "", "", 0.0)

# ---------------------------------------------------------------------------
# Main generation
# ---------------------------------------------------------------------------

def generate_sample(clause: ClauseTemplate, code: str, variant_id: int = 1) -> dict:
    doc_type = random.choice(clause.document_types)
    generator = DOCUMENT_GENERATORS.get(doc_type, gen_test_report)

    doc_text = generator()
    modified_text, rationale, cited, confidence = apply_discrepancy(doc_text, clause, code)

    naf4_statement = None
    if code == "NC":
        naf4_statement = f"Non-conformity against {clause.ref}: {rationale}"

    return {
        "document_type": doc_type,
        "clause_ref": clause.ref,
        "retrieved_clause_text": clause.text,
        "document_excerpt": modified_text,
        "compliance_code": code,
        "nc_category": code == "NC" and random.choice(["Major", "Minor"]) or None,
        "rationale": rationale,
        "cited_excerpt": cited,
        "confidence": round(confidence, 3),
        "naf4_non_conformity_statement": naf4_statement,
        "naf4_clause_no": clause.ref,
        "generation_seed": random.randint(0, 999999),
        "variant_id": variant_id,
    }

def generate_dataset(num_samples: int, output_path: str) -> None:
    # Distribute codes
    code_distribution = {
        "++": 0.25,
        "+": 0.18,
        "NC": 0.22,
        "NA": 0.20,
        "BLANK": 0.15,
    }

    samples = []
    samples_per_clause = max(1, num_samples // len(CLAUSE_TEMPLATES))

    for clause in CLAUSE_TEMPLATES:
        n = samples_per_clause
        codes_for_clause = list(code_distribution.keys())
        code_counts = {c: max(1, int(n * p)) for c, p in code_distribution.items()}
        # Fill remaining
        remaining = n - sum(code_counts.values())
        for c in codes_for_clause:
            if remaining <= 0:
                break
            code_counts[c] += 1
            remaining -= 1

        for code in codes_for_clause:
            for variant in range(code_counts[code]):
                sample = generate_sample(clause, code, variant_id=variant + 1)
                samples.append(sample)

    # Trim to exact count
    random.shuffle(samples)
    samples = samples[:num_samples]

    # Write JSONL
    with open(output_path, "w") as f:
        for s in samples:
            f.write(json.dumps(s, ensure_ascii=False) + "\n")

    print(f"Generated {len(samples)} samples → {output_path}")

    # Summary
    from collections import Counter
    codes = Counter(s["compliance_code"] for s in samples)
    print(f"\nDistribution:")
    for code, count in sorted(codes.items()):
        print(f"  {code}: {count} ({count/len(samples)*100:.1f}%)")
    print(f"\nClauses covered: {len(set(s['clause_ref'] for s in samples))}")
    print(f"Document types: {set(s['document_type'] for s in samples)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate synthetic NABL/17025 training data")
    parser.add_argument("--output", default="dataset.jsonl", help="Output JSONL path")
    parser.add_argument("--num-samples", type=int, default=500, help="Number of samples to generate")
    args = parser.parse_args()

    generate_dataset(args.num_samples, args.output)
