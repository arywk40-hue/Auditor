"""
MLX-Accelerated Fine-tuning — NABL/17025 Discrepancy Classifier

Uses Apple MLX (optimized for M-series chips) for 5-10x faster training
than PyTorch MPS on Mac.

Usage:
    # Quick train (test):
    python train_mlx.py --model tiny --iters 50

    # Full train:
    python train_mlx.py --model tiny --iters 500

    # To use claude.md after training:
    python -m mlx_lm.generate --model mlx-community/TinyLlama-1.1B-Chat-v1.0-4bit \
        --adapter-path outputs/nabl17025-mlx-adapter

Models (auto-download on first run):
    tiny  : TinyLlama-1.1B-4bit (~1.5GB, fast, fits 8GB) [DEFAULT]
    small : Qwen2.5-0.5B-Instruct-4bit (~0.8GB, fastest)
    medium: Qwen2.5-1.5B-Instruct-4bit (~2.5GB, better accuracy)
    mistral: Mistral-7B-Instruct-v0.3-4bit (~5GB, best accuracy)
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time

MODELS = {
    "tiny": "mlx-community-staging/TinyLlama-1.1B-Chat-v1.0-mlx-4Bit",
    "small": "mlx-community/Qwen2.5-0.5B-Instruct-4bit",
    "medium": "mlx-community/Qwen2.5-1.5B-Instruct-4bit",
    "mistral": "mlx-community/Mistral-7B-Instruct-v0.3-4bit",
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


def build_text(sample: dict) -> str:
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

    return (
        f"<|system|>\n{SYSTEM_PROMPT}</s>\n"
        f"<|user|>\n{user}</s>\n"
        f"<|assistant|>\n{answer}</s>\n"
    )


def prepare_mlx_data(data_path: str, output_dir: str, max_samples: int = None,
                     val_split: float = 0.15):
    os.makedirs(output_dir, exist_ok=True)

    with open(data_path) as f:
        rows = [json.loads(line) for line in f]
    if max_samples:
        rows = rows[:max_samples]

    formatted = [{"text": build_text(r)} for r in rows]
    split = int(len(formatted) * (1 - val_split))
    train, valid = formatted[:split], formatted[split:]

    for name, data in [("train", train), ("valid", valid)]:
        path = os.path.join(output_dir, f"{name}.jsonl")
        with open(path, "w") as f:
            for d in data:
                f.write(json.dumps(d) + "\n")
        print(f"  {name}.jsonl: {len(data)} samples")

    # Stats
    codes = {}
    for r in rows:
        c = r["compliance_code"]
        codes[c] = codes.get(c, 0) + 1
    print(f"\nLoaded {len(rows)} samples total:")
    for c, n in sorted(codes.items()):
        print(f"  {c}: {n} ({n/len(rows)*100:.1f}%)")


def main():
    parser = argparse.ArgumentParser(description="MLX fine-tuning for NABL/17025")
    parser.add_argument("--model", default="tiny",
                        choices=["tiny", "small", "medium", "mistral"])
    parser.add_argument("--data", default="dataset.jsonl")
    parser.add_argument("--iters", type=int, default=200,
                        help="Training iterations (~len(dataset) × epochs)")
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--lr", type=float, default=1e-4,
                        help="Learning rate (best from hypertune)")
    parser.add_argument("--rank", type=int, default=8,
                        help="LoRA rank (default 8, good balance)")
    parser.add_argument("--num-layers", type=int, default=8,
                        help="LoRA layers to train (default 8, -1 for all)")
    parser.add_argument("--max-samples", type=int, default=None)
    parser.add_argument("--output-dir", default="outputs/mlx_data")
    parser.add_argument("--adapter-path", default="outputs/nabl17025-mlx-adapter")
    args = parser.parse_args()

    model = MODELS[args.model]
    print(f"{'='*60}")
    print(f"MLX LoRA Training")
    print(f"  Model:  {model}")
    print(f"  Iters:  {args.iters}")
    print(f"  LR:     {args.lr}")
    print(f"  Rank:   {args.rank}")
    print(f"  Batch:  {args.batch_size}")
    print(f"  Layers: {args.num_layers}")
    print(f"{'='*60}\n")

    # 1. Prepare data into MLX format
    print("Preparing data...")
    prepare_mlx_data(args.data, args.output_dir, args.max_samples)

    # 2. Build mlx-lm command
    cmd = [
        sys.executable, "-m", "mlx_lm.lora",
        "--model", model,
        "--data", args.output_dir,
        "--train",
        "--iters", str(args.iters),
        "--batch-size", str(args.batch_size),
        "--learning-rate", str(args.lr),
        "--num-layers", str(args.num_layers),
        "--adapter-path", args.adapter_path,
        "--steps-per-report", "10",
        "--steps-per-eval", "50",
        "--save-every", "100",
        "--grad-checkpoint",
        "--seed", "42",
    ]

    print(f"\nRunning: {' '.join(cmd)}\n")

    t0 = time.time()
    result = subprocess.run(cmd)
    elapsed = time.time() - t0

    if result.returncode == 0:
        print(f"\n{'='*60}")
        print(f"Training complete in {elapsed:.0f}s ({elapsed/60:.1f} min)")
        print(f"Adapter: {args.adapter_path}/")
        print(f"{'='*60}")
        print(f"\nTo test:")
        print(f"  python -m mlx_lm.generate \\")
        print(f"    --model {model} \\")
        print(f"    --adapter-path {args.adapter_path}")
        print(f"\nTo convert for Ollama:")
        print(f"  See docs/mlx-ollama.md")
    else:
        print(f"\nTraining failed (exit code {result.returncode})")


if __name__ == "__main__":
    main()
