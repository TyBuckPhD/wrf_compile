"""D01 external mode of the pre-analysis, horizontally averaged dry column."""

from netCDF4 import Dataset
import numpy as np
from scipy.linalg import eigh

# Additional normal-momentum relaxation gain in the frozen A experiment.
EXTRA = 1.393114804512361
PROFILE = "absorption.dat"


def mode(fg):
    with Dataset(fg) as b:

        def get(key):
            data = b[key][0]
            if np.ma.is_masked(data) or not np.isfinite(data).all():
                raise ValueError(f"Incomplete D01 {key}")
            return np.asarray(data, float)

        if b.GRID_ID != 1:
            raise ValueError("The external mode requires D01")
        mu = (get("MU") + get("MUB")).mean()
        thickness = -get("DNW")
        dp = thickness * (get("C1H") * mu + get("C2H"))
        if dp.shape != (49,) or np.any(dp <= 0) or np.any(thickness <= 0):
            raise ValueError("Expected 49 positive D01 dry-pressure layers")
        ps = dp.sum() + float(get("P_TOP"))
        p = ps - dp.cumsum() + dp / 2
        th = (get("T") + 300).mean((1, 2))
        if np.any(th <= 0) or np.any(p <= 0):
            raise ValueError("Invalid D01 column")
        temperature = th * (p / 1e5) ** (287.0 / 1004.5)
        sigma = -287 * temperature / p * np.gradient(np.log(th), p)
        z = 287 * temperature[0] / ps + np.cumsum(sigma * dp) - 0.5 * sigma * dp
        k = np.arange(len(p))
        val, vec = eigh(z[np.minimum.outer(k, k)] * np.sqrt(np.outer(dp, dp)))
        e = vec[:, -1] / np.sqrt(dp)
        if val[-1] <= 0 or e[0] == 0 or not np.isfinite(e).all():
            raise ValueError("Invalid D01 external mode")
        return np.column_stack((e / e[0], thickness)), float(np.sqrt(val[-1]))


def write_profile(fg, directory):
    profile, speed = mode(fg)
    np.savetxt(directory / PROFILE, profile, header=str(EXTRA), comments="")
    return speed
