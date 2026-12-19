"""Known-answer check on synthetic runs: a planted effect and no effect, the full design against each cheaper design.

Run: python3 -I known_answer.py SEED SIMS > out.json. The development seed was 1; the frozen check uses seed 20261117.
"""

import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from designs import (ADAPTIVE, BASE, DESIGNS, FIX, FULL, SEQUENTIAL, accepts, curtailed_labels,  # noqa: E402
                     full_labels)
from blamingo_engine.prove import never_to_always, varying_rise  # noqa: E402

TASKS = 30
AREA_SIZES = [12, 8, 6, 4]
# Share of tasks that never pass and that always pass; the rest pass with a share drawn from 0.15 to 0.85.
MIXES = {"MostlyFixed": (0.35, 0.35), "MostlyVarying": (0.2, 0.2)}
EFFECTS = {"None": lambda shares: list(shares), "NeverToAlways": never_to_always, "VaryingRise": varying_rise}


def base_shares(rng: random.Random, never: float, always: float) -> list[float]:
    out = []
    for _ in range(TASKS):
        u = rng.random()
        out.append(0.0 if u < never else 1.0 if u < never + always else rng.uniform(0.15, 0.85))
    return out


def draw(rng: random.Random, share: float, rounds: int) -> list:
    return [("P" if rng.random() < share else "F", 1.0) for _ in range(rounds)]


def scenario(seed: int, sims: int, mix: str, effect: str, rounds: int) -> dict:
    rng = random.Random(f"{seed}-{mix}-{effect}-{rounds}")
    area_of = {f"t{i:03d}": f"area{a}" for i, a in enumerate(a for a, size in enumerate(AREA_SIZES) for _ in range(size))}
    accepted = {name: 0 for name in DESIGNS}
    attempts = {name: 0 for name in DESIGNS}
    only_full = {name: 0 for name in DESIGNS}
    only_this = {name: 0 for name in DESIGNS}
    labels_same = labels_checked = 0
    for _ in range(sims):
        shares = base_shares(rng, *MIXES[mix])
        with_fix = EFFECTS[effect](shares)
        tasks = [{"id": f"t{i:03d}", BASE: draw(rng, b, rounds), FIX: draw(rng, f, rounds)}
                 for i, (b, f) in enumerate(zip(shares, with_fix))]
        got = {}
        for name, design in DESIGNS.items():
            d = design(tasks, rounds)
            got[name] = accepts(d)
            accepted[name] += got[name]
            ran = d["run"]
            if name != FULL:
                every = {t["id"]: list(range(1, rounds + 1)) for t in tasks}
                for arm in [BASE] + ([FIX] if got[name] else []):
                    labels, ran = curtailed_labels(tasks, arm, area_of, ran)
                    labels_checked += 1
                    labels_same += labels == full_labels(tasks, arm, area_of, every)
            attempts[name] += len(ran) if name != FULL else 2 * TASKS * rounds
        for name in DESIGNS:
            only_full[name] += got[FULL] and not got[name]
            only_this[name] += got[name] and not got[FULL]
    full_attempts = 2 * TASKS * rounds * sims

    def paired_se(name: str) -> float:
        """Standard error of (accept rate of the design - accept rate of the full design) over paired runs."""
        a, b = only_this[name], only_full[name]
        return (a + b - (a - b) ** 2 / sims) ** 0.5 / sims

    return {
        "mix": mix, "effect": effect, "rounds": rounds, "tasks": TASKS, "sims": sims,
        "accept_rate": {name: accepted[name] / sims for name in DESIGNS},
        "accepted_by_full_only": only_full, "accepted_by_design_only": only_this,
        "paired_se": {name: round(paired_se(name), 4) for name in DESIGNS},
        "attempts_share_of_full": {name: round(attempts[name] / full_attempts, 4) for name in DESIGNS},
        "labels_same_as_full": f"{labels_same}/{labels_checked}",
    }


def main() -> None:
    seed, sims = int(sys.argv[1]), int(sys.argv[2])
    rows = [scenario(seed, sims, mix, effect, rounds)
            for rounds in (3, 2) for mix in MIXES for effect in EFFECTS]
    planted = [r for r in rows if r["effect"] != "None"]
    none = [r for r in rows if r["effect"] == "None"]
    checks = {}
    for name in (ADAPTIVE, SEQUENTIAL):
        # The sequential design needs 3 rounds; at 2 it is the full design.
        mine = [r for r in planted if name == ADAPTIVE or r["rounds"] == 3]
        checks[name] = {
            "false_accept_at_most_0.05": all(r["accept_rate"][name] <= 0.05 for r in none),
            # "At least as often", read with the noise of the simulation: not lower by more than 2 paired standard errors.
            "accepts_planted_at_least_as_often_as_full": all(
                r["accept_rate"][name] >= r["accept_rate"][FULL] - 2 * r["paired_se"][name] for r in mine),
            "failed_rows": [f"{r['mix']}/{r['effect']}/R={r['rounds']}" for r in mine
                            if r["accept_rate"][name] < r["accept_rate"][FULL] - 2 * r["paired_se"][name]]
                           + [f"{r['mix']}/None/R={r['rounds']}" for r in none if r["accept_rate"][name] > 0.05],
        }
    print(json.dumps({"seed": seed, "sims": sims, "checks": checks, "rows": rows}, indent=1))


if __name__ == "__main__":
    main()
