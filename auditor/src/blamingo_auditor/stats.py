"""The interval every rate of the auditor is reported with."""

import math

Z_95 = 1.959963984540054


def wilson(passed: int, total: int) -> tuple[float, float]:
    """Return the low and high end of the 95% Wilson score interval for `passed` of `total`.

    With p = passed / total and z = Z_95:
    centre = (p + z² / (2·total)) / (1 + z² / total)
    half = z · √(p·(1 − p) / total + z² / (4·total²)) / (1 + z² / total)
    and the interval is centre − half to centre + half, kept within 0 and 1.

    Raises ValueError when total is 0, or when passed is below 0 or above total.
    """
    if total <= 0:
        raise ValueError(f"a rate needs a total above 0, got {total}")
    if passed < 0 or passed > total:
        raise ValueError(f"passed must lie between 0 and the total {total}, got {passed}")
    p = passed / total
    z2 = Z_95 * Z_95
    scale = 1 + z2 / total
    centre = (p + z2 / (2 * total)) / scale
    half = Z_95 * math.sqrt(p * (1 - p) / total + z2 / (4 * total * total)) / scale
    return max(0.0, centre - half), min(1.0, centre + half)
