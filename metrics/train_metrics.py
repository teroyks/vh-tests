"""Print made-up training metrics as Valohai metadata, one JSON line per epoch.

Loss falls and accuracy rises; val_loss bottoms out and rises again (overfitting).
A higher learning rate makes everything happen faster.
"""

import argparse
import json
import math
import random


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--epochs", type=int, default=10)
    parser.add_argument("--learning_rate", type=float, default=0.01)
    parser.add_argument("--seed", type=int, default=42)
    return parser.parse_args()


def epoch_metrics(epoch, epochs, learning_rate, rng):
    progress = epoch / epochs
    decay = math.exp(-(1 + 30 * learning_rate) * 3 * progress)
    overfit = (0.5 + 10 * learning_rate) * progress**2
    return {
        "epoch": epoch,
        "loss": round(0.1 + 2.2 * decay + rng.gauss(0, 0.02), 4),
        "val_loss": round(0.3 + 2.0 * decay + overfit + rng.gauss(0, 0.02), 4),
        "accuracy": round(min(0.99, 0.97 - 0.87 * decay + rng.gauss(0, 0.01)), 4),
    }


def main():
    args = parse_args()
    rng = random.Random(args.seed)
    for epoch in range(1, args.epochs + 1):
        metrics = epoch_metrics(epoch, args.epochs, args.learning_rate, rng)
        if epoch == 1:
            # non-number values, for testing filters that keep numbers only
            metrics.update({"model": "tiny-cnn", "early_stopped": False})
        print(json.dumps(metrics), flush=True)


if __name__ == "__main__":
    main()
