"""Inheritance of a parent increment on aligned fixed hybrid-eta nests."""

from shutil import copyfile
from netCDF4 import Dataset
import numpy as np

from suite.assimilation.solver import ArwState
from suite.assimilation.state import (
    HYDROMETEORS,
    balanced_thermodynamics,
    hydrostatic_faces,
    hydrostatic_midpoints,
)
from suite.runners.outputs import file_times


class Nest:
    """Transfer anomalies between the two aligned Lambert grids at fixed eta."""

    def __init__(self, parent, child):
        if (parent.GRID_ID, child.GRID_ID, child.PARENT_ID) != (1, 2, 1):
            raise ValueError("Require the direct D01 → D02 pair")
        for attr in (
            "MAP_PROJ",
            "STAND_LON",
            "TRUELAT1",
            "TRUELAT2",
            "HYBRID_OPT",
            "USE_THETA_M",
            "HYPSOMETRIC_OPT",
        ):
            if getattr(parent, attr) != getattr(child, attr):
                raise ValueError(attr)
        if (child.MAP_PROJ, child.HYBRID_OPT, child.USE_THETA_M, child.HYPSOMETRIC_OPT) != (
            1,
            2,
            1,
            2,
        ):
            raise ValueError("Unsupported grid or state")
        for k in (
            "P_TOP",
            "ZNW",
            "ZNU",
            "C1F",
            "C2F",
            "C3F",
            "C4F",
            "C1H",
            "C2H",
            "C3H",
            "C4H",
            "DNW",
        ):
            np.testing.assert_array_equal(parent[k][:], child[k][:])
        self.r = int(child.PARENT_GRID_RATIO)
        self.origins = (int(child.J_PARENT_START) - 1, int(child.I_PARENT_START) - 1)
        self.shape = child["MU"].shape[-2:]
        self.parent_shape = parent["MU"].shape[-2:]
        if (
            self.r <= 1
            or any(n % self.r for n in self.shape)
            or parent.DX != self.r * child.DX
            or parent.DY != self.r * child.DY
        ):
            raise ValueError("Nonconforming grids")
        # For this odd ratio, centre fine cells coincide with parent centres.
        if self.r % 2 != 1:
            raise ValueError("Expected odd refinement")
        for k in ("XLAT", "XLONG"):
            coarse = self.footprint(parent[k][0])
            centres = child[k][0, self.r // 2 :: self.r, self.r // 2 :: self.r]
            # Require a sub-cell position match; the projection metadata has float32 precision.
            if np.max(abs(coarse - centres)) * np.pi / 180 * 6370000 >= min(child.DX, child.DY) / 2:
                raise ValueError("Parent and nest misregistered")

    def footprint(self, field):
        slices = tuple(
            slice(start, start + n // self.r) for start, n in zip(self.origins, self.shape)
        )
        return field[(..., *slices)]

    def project(self, field, stagger=""):
        if stagger not in ("", "U", "V"):
            raise ValueError(stagger)
        result = np.asarray(field, dtype=float)
        for axis, kind in ((0, "V"), (1, "U")):
            face = kind == stagger
            if field.shape[axis - 2] != self.parent_shape[axis] + face:
                raise ValueError("Incorrect C-grid staggering")
            offset = 0.0 if face else 0.5
            pos = (
                self.origins[axis] + (np.arange(self.shape[axis] + face) + offset) / self.r - offset
            )
            lo = np.floor(pos).astype(int)
            if lo.min() < 0 or lo.max() + 1 >= field.shape[axis - 2]:
                raise ValueError("Insufficient parent halo")
            weight = (pos - lo).reshape((-1, 1) if axis == 0 else (-1,))
            left = np.take(result, lo, axis=axis - 2)
            right = np.take(result, lo + 1, axis=axis - 2)
            result = left + weight * (right - left)
        return result


def inherit(parent_bg, parent_da, child_bg, output):
    if output.exists():
        raise FileExistsError(output)
    if file_times(parent_bg) != file_times(parent_da) or file_times(parent_bg) != file_times(
        child_bg
    ):
        raise ValueError("Mismatched time")
    with Dataset(parent_bg) as p, Dataset(parent_da) as a, Dataset(child_bg) as c:
        nest = Nest(p, c)
        for n in ("XLAT", "XLONG", "ZNW", "MUB", "PB", "PHB", "P_TOP"):
            np.testing.assert_array_equal(p[n][:], a[n][:])
        b, x, y = map(ArwState, (p, a, c))

        def change(k):
            return nest.project(x.field(k) - b.field(k), k if k in ("U", "V") else "")

        if np.any(b.field("QVAPOR") <= 0) or np.any(x.field("QVAPOR") <= 0):
            raise ValueError("Cannot transfer nonpositive vapour as a ratio")
        log_ratio = nest.project(np.log(x.field("QVAPOR") / b.field("QVAPOR")))
        # Perturb the child's column, preserving the original QV saturation
        # allowance and the existing nonhydrostatic residual on this terrain.
        values = balanced_thermodynamics(y.field, True, change("T"), log_ratio, change("MU"))
        for k in ("U", "V"):
            values[k] = y.field(k) + change(k)
        species = [k for k in HYDROMETEORS if k in c.variables]
        old_faces = hydrostatic_faces(y.field, species)
        copyfile(child_bg, output)
        with Dataset(output, "r+") as dst:
            for n, v in values.items():
                if not np.isfinite(v).all():
                    raise ValueError(n)
                dst[n][0] = v
            new = ArwState(dst)
            faces = hydrostatic_faces(new.field, species)
            # Keep the original residual between PSFC and integrated column weight.
            dst["PSFC"][0] = y.field("PSFC") + (faces[0] - old_faces[0])
            dst["P_HYD"][0] = y.field("P_HYD") + hydrostatic_midpoints(faces - old_faces)
            if np.any(np.diff(new.field("PH") + new.field("PHB"), axis=0) <= 0):
                raise ValueError("Invalid layer")
            if np.any(np.diff(new.field("P") + new.field("PB"), axis=0) >= 0):
                raise ValueError("Invalid pressure")
            return dict(
                max_column_residual_pa=float(
                    np.max(
                        np.abs((new.field("PSFC") - y.field("PSFC")) - (faces[0] - old_faces[0]))
                    )
                ),
                capped=int(np.sum(values["QVAPOR"] < y.field("QVAPOR") * np.exp(log_ratio))),
            )
