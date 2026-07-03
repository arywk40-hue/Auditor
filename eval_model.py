"""
Evaluate the fine-tuned NABL/17025 classifier.

Tests the adapter against held-out synthetic data, measures accuracy per
compliance code, and runs sample inferences.

Usage:
    # Evaluate a trained adapter
    python eval_model.py --adapter outputs/nabl17025-lora-final

    # Evaluate base model (no adapter) for comparison
    python eval_model.py --model tiny --baseline

    # Quick inference test with a custom clause
    python eval_model.py --adapter outputs/nabl17025-lora-final --interactive
"""

import argparse
import json
import re
import sys
from pathlib import Path

import torch
from datasets import Dataset
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

DEVICE = "mps" if torch.backends.mps.is_available() else "cuda" if torch.cuda.is_available() else "cpu"

MODEL_SHORT_NAMES = {
    "tiny": "TinyLlama/TinyLlama-1.1B-Chat-v1.0",
    "phi": "microsoft/Phi-3.5-mini-instruct",
    "qwen": "Qwen/Qwen2.5-1.5B-Instruct",
}

SYSTEM_PROMPT = (
    "You are a NABL assessment support tool. Classify document excerpts against "
    "ISO/IEC 17025:2017 sub-clauses using the NABL 219 compliance taxonomy.\n\n"
    "Permitted codes:\n"
    "  ++  Compliance\n"
    "  +   Compliance with remark\n"
    "  NC  Non-compliance (specify Major or Minor)\n"
    "  NA  Not applicable\n"
    "  BLANK  Not assessed / insufficient evidence\n\n"
    "Output valid JSON only with this exact schema:\n"
    "{clause_ref, compliance_code, nc_category, rationale, cited_excerpt, confidence}"
)


def load_model_and_tokenizer(model_name: str, adapter_path: str = None):
    print(f"Loading base model: {model_name}")
    if DEVICE == "mps":
        dtype = torch.float16
    elif DEVICE == "cuda":
        dtype = torch.float16
    else:
        dtype = torch.float32

    tokenizer = AutoTokenizer.from_pretrained(model_name, trust_remote_code=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    model = AutoModelForCausalLM.from_pretrained(
        model_name,
        dtype=dtype,
        trust_remote_code=True,
        low_cpu_mem_usage=True,
    )

    if adapter_path:
        print(f"Loading adapter: {adapter_path}")
        if Path(adapter_path).exists():
            model = PeftModel.from_pretrained(model, adapter_path, local_files_only=True)
        else:
            model = PeftModel.from_pretrained(model, adapter_path)

    model = model.to(DEVICE)
    model.eval()
    return model, tokenizer


def classify(model, tokenizer, clause_ref: str, clause_text: str, doc_excerpt: str) -> dict:
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": (
            f"Clause: {clause_ref}\n"
            f"Clause text: {clause_text}\n"
            f"Document excerpt: {doc_excerpt}"
        )},
    ]
    prompt = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)

    inputs = tokenizer(prompt, return_tensors="pt", truncation=True, max_length=2048).to(DEVICE)

    with torch.no_grad():
        outputs = model.generate(
            **inputs,
            max_new_tokens=256,
            temperature=0.15,
            top_p=0.85,
            do_sample=True,
            pad_token_id=tokenizer.pad_token_id,
        )

    full_output = tokenizer.decode(outputs[0], skip_special_tokens=True)
    # Extract the assistant's response (after the last assistant marker)
    response = full_output
    markers = ["<|assistant|>", "<|im_start|>assistant", "[/INST]"]
    for m in markers:
        if m in response:
            response = response.split(m)[-1]

    # Try to parse JSON from the response
    json_match = re.search(r'\{[^{}]*\}', response, re.DOTALL)
    if json_match:
        try:
            return json.loads(json_match.group())
        except json.JSONDecodeError:
            pass

    return {"raw_response": response.strip()}


def load_jsonl(path: str, max_samples: int = None):
    rows = []
    with open(path) as f:
        for line in f:
            rows.append(json.loads(line.strip()))
    if max_samples:
        rows = rows[:max_samples]
    return rows


def evaluate(model, tokenizer, test_data: list[dict]):
    correct = 0
    total = len(test_data)
    per_code_correct = {}
    per_code_total = {}

    print(f"\nEvaluating {total} samples...")
    for i, sample in enumerate(test_data):
        result = classify(
            model, tokenizer,
            sample["clause_ref"],
            sample["retrieved_clause_text"],
            sample["document_excerpt"],
        )

        predicted = result.get("compliance_code")
        actual = sample["compliance_code"]

        code_total = per_code_total.get(actual, 0) + 1
        per_code_total[actual] = code_total

        is_correct = predicted == actual
        if is_correct:
            correct += 1
            code_correct = per_code_correct.get(actual, 0) + 1
            per_code_correct[actual] = code_correct

        if (i + 1) % 20 == 0:
            print(f"  [{i+1}/{total}] acc={correct/(i+1)*100:.1f}%")

    acc = correct / total * 100
    print(f"\n{'='*60}")
    print(f"RESULTS: Overall accuracy: {acc:.1f}% ({correct}/{total})")
    print(f"{'='*60}")

    print(f"\nPer-code accuracy:")
    for code in ["++", "+", "NC", "NA", "BLANK"]:
        total_c = per_code_total.get(code, 0)
        correct_c = per_code_correct.get(code, 0)
        if total_c > 0:
            print(f"  {code}: {correct_c}/{total_c} ({correct_c/total_c*100:.1f}%)")

    return acc


def interactive_mode(model, tokenizer):
    print(f"\n{'='*60}")
    print("INTERACTIVE MODE — type your own clause/document pairs")
    print("Enter blank lines to exit.")
    print(f"{'='*60}\n")

    # Load a few sample clauses from the dataset for quick reference
    try:
        samples = load_jsonl("dataset.jsonl", 5)
        print("Sample format (from dataset.jsonl):")
        for s in samples[:2]:
            print(f"  Clause: {s['clause_ref']}")
            print(f"  Code: {s['compliance_code']}")
            print()
    except FileNotFoundError:
        pass

    while True:
        print("--- New classification ---")
        clause_ref = input("Clause ref (e.g., 7.8.2): ").strip()
        if not clause_ref:
            break
        clause_text = input("Clause text (paste or brief): ").strip()
        doc_excerpt = input("Document excerpt: ").strip()
        if not doc_excerpt:
            break

        print("\nClassifying...")
        result = classify(model, tokenizer, clause_ref, clause_text, doc_excerpt)
        print(f"\nResult:")
        print(json.dumps(result, indent=2))
        print()


def main():
    parser = argparse.ArgumentParser(description="Evaluate NABL/17025 classifier")
    parser.add_argument("--model", default="tiny", choices=["tiny", "phi", "qwen"])
    parser.add_argument("--adapter", default=None, help="Path to trained adapter")
    parser.add_argument("--data", default="dataset.jsonl", help="Test dataset (JSONL)")
    parser.add_argument("--max-samples", type=int, default=50, help="Samples to test")
    parser.add_argument("--baseline", action="store_true", help="Test base model only")
    parser.add_argument("--interactive", action="store_true", help="Interactive mode")
    args = parser.parse_args()

    model_name = MODEL_SHORT_NAMES[args.model]
    adapter = args.adapter if not args.baseline else None

    model, tokenizer = load_model_and_tokenizer(model_name, adapter)
    print(f"Device: {DEVICE}")

    if args.interactive:
        interactive_mode(model, tokenizer)
        return

    test_data = load_jsonl(args.data, args.max_samples)
    evaluate(model, tokenizer, test_data)


if __name__ == "__main__":
    main()
