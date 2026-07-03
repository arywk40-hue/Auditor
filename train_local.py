"""
Local Fine-tuning Script — NABL/17025 Discrepancy Classifier

Trains a LoRA adapter on synthetic data using Apple MPS (Metal) acceleration.
Designed for consumer hardware (8GB M1 Mac).

Usage:
    python train_local.py --model tiny --epochs 3

Models:
    --model tiny  : TinyLlama-1.1B-Chat (1.1B, lightweight, works on 8GB)
    --model phi   : Phi-3.5-mini-instruct (3.8B, needs ~12GB)
    --model qwen  : Qwen2.5-1.5B-Instruct (1.5B, mid-range)

First run loads & caches the model (~1-2 min). Training takes ~5-15 min.
"""

import argparse
import json
import math
import os
import subprocess
import sys
import time

import torch
from datasets import Dataset
from peft import LoraConfig, get_peft_model
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    TrainingArguments,
    Trainer,
    DataCollatorForSeq2Seq,
)

# --- Device ---
def get_device():
    if torch.cuda.is_available():
        return "cuda"
    elif torch.backends.mps.is_available():
        return "mps"
    return "cpu"

DEVICE = get_device()

# --- Model registry ---
MODEL_CONFIGS = {
    "tiny": {
        "name": "TinyLlama/TinyLlama-1.1B-Chat-v1.0",
        "params": "1.1B",
        "mem_gb": 2.2,
    },
    "phi": {
        "name": "microsoft/Phi-3.5-mini-instruct",
        "params": "3.8B",
        "mem_gb": 7.6,
    },
    "qwen": {
        "name": "Qwen/Qwen2.5-1.5B-Instruct",
        "params": "1.5B",
        "mem_gb": 3.0,
    },
}

# --- System prompt (shared across all models) ---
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

def build_messages(sample: dict) -> list:
    user = (
        f"Clause: {sample['clause_ref']}\n"
        f"Clause text: {sample['retrieved_clause_text']}\n"
        f"Document excerpt: {sample['document_excerpt']}"
    )
    nc = sample.get("nc_category") or None
    answer = json.dumps({
        "clause_ref": sample["clause_ref"],
        "compliance_code": sample["compliance_code"],
        "nc_category": nc,
        "rationale": sample["rationale"],
        "cited_excerpt": sample.get("cited_excerpt", ""),
        "confidence": sample["confidence"],
    }, ensure_ascii=False)
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user},
        {"role": "assistant", "content": answer},
    ]

# --- Dataset ---
def load_jsonl(path: str, max_samples: int = None):
    rows = []
    with open(path) as f:
        for line in f:
            rows.append(json.loads(line.strip()))
    if max_samples:
        rows = rows[:max_samples]
    return rows

def prepare_dataset(tokenizer, data_path: str, max_samples: int = None) -> Dataset:
    rows = load_jsonl(data_path, max_samples)
    texts = []
    for r in rows:
        msgs = build_messages(r)
        text = tokenizer.apply_chat_template(msgs, tokenize=False)
        texts.append({"text": text})

    codes = {}
    for r in rows:
        c = r["compliance_code"]
        codes[c] = codes.get(c, 0) + 1
    print(f"\nLoaded {len(rows)} samples:")
    for c, n in sorted(codes.items()):
        print(f"  {c}: {n} ({n/len(rows)*100:.1f}%)")

    return Dataset.from_list(texts)

# --- Model ---
def load_model(model_key: str):
    cfg = MODEL_CONFIGS[model_key]
    print(f"Loading {cfg['name']} ({cfg['params']})...")

    tokenizer = AutoTokenizer.from_pretrained(cfg["name"], trust_remote_code=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    dtype = torch.float16 if DEVICE in ("mps", "cuda") else torch.float32
    model = AutoModelForCausalLM.from_pretrained(
        cfg["name"],
        dtype=dtype,
        trust_remote_code=True,
        low_cpu_mem_usage=True,
    )

    total_mem = get_total_mem_gb()
    if total_mem and cfg["mem_gb"] > total_mem * 0.6:
        print(f"  WARNING: {model_key} (~{cfg['mem_gb']}GB) may exceed {total_mem:.0f}GB RAM")
        print(f"  Use --model tiny (1.1B) instead")

    model.gradient_checkpointing_enable()
    return model, tokenizer

def get_total_mem_gb() -> float | None:
    try:
        if sys.platform == "darwin":
            out = subprocess.run(["sysctl", "-n", "hw.memsize"],
                                 capture_output=True, text=True)
            return int(out.stdout.strip()) / (1024**3)
        return None
    except Exception:
        return None

# --- LoRA ---
def apply_lora(model, rank: int = 8):
    config = LoraConfig(
        r=rank,
        lora_alpha=rank * 2,
        target_modules=["q_proj", "v_proj", "k_proj", "o_proj",
                        "gate_proj", "up_proj", "down_proj"],
        lora_dropout=0.1,
        bias="none",
        task_type="CAUSAL_LM",
    )
    model = get_peft_model(model, config)
    model.print_trainable_parameters()
    return model

# --- Tokenization ---
def tokenize_fn(tokenizer, max_length: int = 1024):
    def _fn(examples):
        tok = tokenizer(
            examples["text"],
            truncation=True,
            padding="max_length",
            max_length=max_length,
        )
        tok["labels"] = tok["input_ids"].copy()
        return tok
    return _fn

# --- Training ---
def train(args):
    print(f"Device: {DEVICE}")

    model, tokenizer = load_model(args.model)
    model = apply_lora(model, args.rank)

    dataset = prepare_dataset(tokenizer, args.data, args.max_samples)
    split = dataset.train_test_split(test_size=0.15, seed=42)

    tok_fn = tokenize_fn(tokenizer, args.max_length)
    train_tok = split["train"].map(tok_fn, batched=True, remove_columns=["text"])
    val_tok = split["test"].map(tok_fn, batched=True, remove_columns=["text"])

    collator = DataCollatorForSeq2Seq(tokenizer, pad_to_multiple_of=8)
    model = model.to(DEVICE)

    os.makedirs(args.output_dir, exist_ok=True)

    total_steps = len(train_tok) * args.epochs
    warmup = max(1, int(total_steps * 0.05))

    training_args = TrainingArguments(
        output_dir=args.output_dir,
        num_train_epochs=args.epochs,
        per_device_train_batch_size=args.batch_size,
        per_device_eval_batch_size=args.batch_size,
        gradient_accumulation_steps=args.grad_accum,
        gradient_checkpointing=True,
        learning_rate=args.lr,
        warmup_steps=warmup,
        logging_steps=max(1, total_steps // 20),
        eval_strategy="steps",
        eval_steps=max(1, total_steps // 10),
        save_strategy="steps",
        save_steps=max(1, total_steps // 10),
        save_total_limit=2,
        load_best_model_at_end=True,
        metric_for_best_model="eval_loss",
        greater_is_better=False,
        fp16=(DEVICE in ("mps", "cuda")),
        bf16=False,
        report_to="none",
        remove_unused_columns=False,
        dataloader_pin_memory=False,
        ddp_find_unused_parameters=False,
        optim="adamw_torch",
    )

    trainer = Trainer(
        model=model,
        args=training_args,
        train_dataset=train_tok,
        eval_dataset=val_tok,
        data_collator=collator,
    )

    eff = args.batch_size * args.grad_accum
    print(f"\n{'='*60}")
    print(f"Training {args.model} | LoRA r={args.rank}")
    print(f"  {len(train_tok)} train / {len(val_tok)} val | batch={eff} | lr={args.lr}")
    print(f"{'='*60}\n")

    trainer.train()

    final = os.path.join(args.output_dir, "nabl17025-lora-final")
    trainer.model.save_pretrained(final)
    tokenizer.save_pretrained(final)
    print(f"\nAdapter saved: {final}/")

    results = trainer.evaluate()
    ppl = math.exp(results["eval_loss"])
    print(f"\nFinal eval loss: {results['eval_loss']:.4f} | perplexity: {ppl:.2f}")

    print(f"\n{'='*60}")
    print("NEXT STEPS:")
    print(f"  1. Test: python eval_model.py --adapter {final}")
    print(f"  2. To use adapter with base model:")
    print(f"     from peft import PeftModel")
    print(f"     model = PeftModel.from_pretrained(base_model, '{final}')")
    print(f"{'='*60}")

    return trainer

# --- CLI ---
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Fine-tune NABL/17025 classifier locally")
    parser.add_argument("--data", default="dataset.jsonl")
    parser.add_argument("--model", default="tiny", choices=["tiny", "phi", "qwen"],
                        help="tiny (1.1B, works on 8GB) | phi (3.8B) | qwen (1.5B)")
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--grad-accum", type=int, default=8)
    parser.add_argument("--lr", type=float, default=2e-4)
    parser.add_argument("--rank", type=int, default=8)
    parser.add_argument("--max-length", type=int, default=1024)
    parser.add_argument("--max-samples", type=int, default=None)
    parser.add_argument("--output-dir", default="outputs")
    args = parser.parse_args()

    total = get_total_mem_gb()
    model_gb = MODEL_CONFIGS[args.model]["mem_gb"]

    print(f"{'='*60}")
    print(f"NABL/17025 Local Fine-tuner")
    print(f"  Model: {args.model} ({MODEL_CONFIGS[args.model]['params']})")
    print(f"  System RAM: {total:.1f}GB" if total else "")
    print(f"  Model est:  {model_gb:.1f}GB")
    print(f"  Epochs: {args.epochs} | Batch: {args.batch_size}x{args.grad_accum} | LR: {args.lr}")
    print(f"{'='*60}\n")

    train(args)
