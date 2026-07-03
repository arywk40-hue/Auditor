"""
Hyperparameter tuning — NABL/17025 LoRA classifier.

Usage:
    python hypertune.py --trials 4
"""

import json
import os
import re
import subprocess
import sys
import time
import itertools

MODEL_REPO = "mlx-community-staging/TinyLlama-1.1B-Chat-v1.0-mlx-4Bit"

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


def prepare_shared_split(data_path, data_dir, max_samples=None, val_split=0.15):
    os.makedirs(data_dir, exist_ok=True)
    with open(data_path) as f:
        rows = [json.loads(line) for line in f]
    if max_samples:
        rows = rows[:max_samples]
    formatted = [{"text": build_text(r)} for r in rows]
    split = int(len(formatted) * (1 - val_split))
    train, valid = formatted[:split], formatted[split:]
    for name, data in [("train", train), ("valid", valid)]:
        with open(os.path.join(data_dir, f"{name}.jsonl"), "w") as f:
            for d in data:
                f.write(json.dumps(d) + "\n")
    codes = {}
    for r in rows:
        c = r["compliance_code"]
        codes[c] = codes.get(c, 0) + 1
    print(f"  Split: {len(train)} train / {len(valid)} valid")
    for c, n in sorted(codes.items()):
        print(f"    {c}: {n} ({n/len(rows)*100:.1f}%)")
    return len(train), len(valid)


def run_trial(lr, rank, batch_size, num_layers, iters, data_dir, trial_dir):
    os.makedirs(trial_dir, exist_ok=True)
    log_path = os.path.join(trial_dir, "trial.log")
    label = f"LR={lr:.0e} rank={rank} batch={batch_size}"

    cmd = [
        sys.executable, "-m", "mlx_lm.lora",
        "--model", MODEL_REPO,
        "--data", data_dir,
        "--train",
        "--iters", str(iters),
        "--batch-size", str(batch_size),
        "--learning-rate", str(lr),
        "--num-layers", str(num_layers),
        "--adapter-path", trial_dir,
        "--steps-per-report", "10",
        "--steps-per-eval", str(iters),
        "--save-every", str(iters),
        "--grad-checkpoint",
        "--seed", "42",
    ]

    print(f"\n  Trial {label}...")
    t0 = time.time()

    with open(log_path, "w") as log:
        result = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, timeout=1200)

    elapsed = time.time() - t0

    if result.returncode != 0:
        print(f"    FAILED (exit={result.returncode})")
        with open(log_path) as f:
            lines = f.readlines()[-10:]
            for l in lines:
                print(f"    | {l.rstrip()}")
        return float("inf")

    with open(log_path) as f:
        output = f.read()

    val_losses = re.findall(r"Iter \d+: Val loss ([\d.]+)", output)
    train_losses = re.findall(r"Iter \d+: Train loss ([\d.]+)", output)
    final_val = float(val_losses[-1]) if val_losses else None
    final_train = float(train_losses[-1]) if train_losses else None

    if final_val is not None:
        print(f"    Train: {final_train:.4f} | Val: {final_val:.4f} | {elapsed:.0f}s ({elapsed/60:.1f}min)")
    else:
        print(f"    FAILED — no val loss in {elapsed:.0f}s")
        final_val = float("inf")

    return final_val


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--trials", type=int, default=4)
    parser.add_argument("--data", default="dataset.jsonl")
    parser.add_argument("--max-samples", type=int, default=200)
    parser.add_argument("--trial-iters", type=int, default=40)
    args = parser.parse_args()

    configs = list(itertools.product(
        [1e-4, 2e-4],
        [8, 16],
        [4],
    ))[:args.trials]

    print(f"HYPERPARAMETER SWEEP")
    print(f"  Configs: {len(configs)}")
    print(f"  Iters/trial: {args.trial_iters}")
    print(f"  Samples: {args.max_samples}\n")

    data_dir = "outputs/hypertune_data"
    prepare_shared_split(args.data, data_dir, args.max_samples)

    # Clean any partial adapters from previous runs
    for d in os.listdir("outputs"):
        if d.startswith("hypertune_trials"):
            import shutil
            shutil.rmtree(os.path.join("outputs", d), ignore_errors=True)

    base_dir = "outputs/hypertune_trials"
    os.makedirs(base_dir, exist_ok=True)

    results = []
    for i, (lr, rank, batch_size) in enumerate(configs):
        trial_dir = os.path.join(base_dir, f"trial_{i}")
        val_loss = run_trial(
            lr, rank, batch_size, num_layers=8,
            iters=args.trial_iters,
            data_dir=data_dir,
            trial_dir=trial_dir,
        )
        results.append({"lr": lr, "rank": rank, "batch_size": batch_size, "val_loss": val_loss})

    print(f"\n{'='*60}")
    print("RESULTS (sorted by val loss)")
    print(f"{'='*60}")
    best = min(results, key=lambda r: r["val_loss"])
    for r in sorted(results, key=lambda r: r["val_loss"]):
        star = " ★" if r == best else ""
        print(f"  LR={r['lr']:.0e} rank={r['rank']} batch={r['batch_size']}  "
              f"→ val={r['val_loss']:.4f}{star}")

    print(f"\nBest: LR={best['lr']} rank={best['rank']} batch={best['batch_size']}")

    # Full training
    print(f"\n{'='*60}")
    print("FULL TRAINING WITH BEST CONFIG")
    print(f"{'='*60}")

    full_data_dir = "outputs/fulltrain_data"
    train_count, val_count = prepare_shared_split(args.data, full_data_dir, max_samples=None)
    iters_per_epoch = max(1, train_count // best["batch_size"])
    total_iters = iters_per_epoch * 3
    print(f"  Train samples: {train_count} | ({train_count + val_count} total)")
    print(f"  Batch: {best['batch_size']} | Iters/epoch: {iters_per_epoch} | Total: {total_iters}")

    final_adapter = "outputs/nabl17025-hypertuned"
    os.makedirs(final_adapter, exist_ok=True)

    cmd = [
        sys.executable, "-m", "mlx_lm.lora",
        "--model", MODEL_REPO,
        "--data", full_data_dir,
        "--train",
        "--iters", str(total_iters),
        "--batch-size", str(best["batch_size"]),
        "--learning-rate", str(best["lr"]),
        "--num-layers", "8",
        "--adapter-path", final_adapter,
        "--steps-per-report", "20",
        "--steps-per-eval", str(max(50, iters_per_epoch)),
        "--save-every", str(max(100, iters_per_epoch * 2)),
        "--grad-checkpoint",
        "--seed", "42",
        "--val-batches", "50",
    ]

    print(f"\nRunning: {' '.join(cmd)}\n")

    t0 = time.time()
    with open(os.path.join(final_adapter, "train.log"), "w") as log:
        result = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT)
    elapsed = time.time() - t0

    if result.returncode == 0:
        print(f"✓ Full training: {elapsed:.0f}s ({elapsed/60:.1f} min)")
        print(f"  Adapter: {final_adapter}/")

        import shutil
        dest = "outputs/nabl17025-mlx-adapter"
        if os.path.exists(dest):
            shutil.rmtree(dest)
        shutil.copytree(final_adapter, dest)
        print(f"  Also at: {dest}/")

        print(f"\nTo test:")
        print(f"  python -m mlx_lm.generate \\")
        print(f"    --model {MODEL_REPO} \\")
        print(f"    --adapter-path {final_adapter}")
    else:
        print(f"✗ Full training failed (exit {result.returncode})")


if __name__ == "__main__":
    main()
