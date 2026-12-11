"""Display raster of the initial and progress surfaces for reports. Pure numpy/shapely.

The raster is sampled from the *same* SurfaceModels the volume engine integrated
(``volume_engine.prepare_surfaces`` with the computation's stored parameters), so the
maps in a report can never disagree with its volumes. It is for display only: volumes
are always taken from the engine, never from this raster.

The raster covers the engine's work region (the site, or the fill boundary when
cut_scope="fill_boundary"), because outside it the surveys are not guaranteed to
cover the ground and evaluating there could demand unchecked extrapolation.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import shapely

from .volume_engine import EngineError, EngineParams, prepare_surfaces

DEFAULT_MAX_SIDE = 300  # cells along the longer side of the region's bounding box


@dataclass(frozen=True)
class TerrainRaster:
    x: np.ndarray  # (nx,) cell-centre eastings
    y: np.ndarray  # (ny,) cell-centre northings
    z_initial: np.ndarray  # (ny, nx), NaN outside the region
    z_progress: np.ndarray  # (ny, nx), NaN outside the region
    extrapolated: np.ndarray  # (ny, nx) bool: outside the hull of either survey
    site_rings: tuple[np.ndarray, ...]  # (k, 2) exterior and hole rings of the site
    fill_rings: tuple[np.ndarray, ...]  # same for the clipped fill region (may be empty)
    cell: float
    dz_tolerance: float
    region: str  # "site" or "fill_boundary"

    @property
    def dz(self) -> np.ndarray:
        """progress - initial (fill > 0, cut < 0), NaN outside the region."""
        return self.z_progress - self.z_initial

    @property
    def valid(self) -> np.ndarray:
        return np.isfinite(self.z_initial) & np.isfinite(self.z_progress)

    @property
    def extent(self) -> tuple[float, float, float, float]:
        h = self.cell / 2
        return (self.x[0] - h, self.x[-1] + h, self.y[0] - h, self.y[-1] + h)


def _rings(geom: shapely.Geometry | None) -> tuple[np.ndarray, ...]:
    if geom is None or geom.is_empty:
        return ()
    out: list[np.ndarray] = []
    for part in shapely.get_parts(geom):
        if part.geom_type != "Polygon":
            continue
        out.append(np.asarray(part.exterior.coords))
        out.extend(np.asarray(r.coords) for r in part.interiors)
    return tuple(out)


def build_terrain_raster(
    initial_xyz: np.ndarray,
    progress_xyz: np.ndarray,
    site_xy: np.ndarray,
    fill_xy: np.ndarray | None,
    params: EngineParams,
    max_side: int = DEFAULT_MAX_SIDE,
) -> TerrainRaster:
    prep = prepare_surfaces(initial_xyz, progress_xyz, site_xy, fill_xy, params)
    work = prep.work
    shapely.prepare(work)

    x0, y0, x1, y1 = work.bounds
    cell = max(x1 - x0, y1 - y0) / max_side
    nx = max(2, math.ceil((x1 - x0) / cell))
    ny = max(2, math.ceil((y1 - y0) / cell))
    xs = x0 + (np.arange(nx) + 0.5) * cell
    ys = y0 + (np.arange(ny) + 0.5) * cell
    gx, gy = np.meshgrid(xs, ys)
    fx, fy = gx.ravel(), gy.ravel()

    inside = shapely.contains_xy(work, fx, fy)
    if not inside.any():
        raise EngineError("region is too small to draw at display resolution")

    z0 = np.full(fx.size, np.nan)
    z1 = np.full(fx.size, np.nan)
    ext = np.zeros(fx.size, dtype=bool)
    q = np.column_stack([fx[inside], fy[inside]])
    e0, e1 = prep.m0.evaluate(q), prep.m1.evaluate(q)
    z0[inside], z1[inside] = e0.z, e1.z
    ext[inside] = e0.extrapolated | e1.extrapolated

    shape = (ny, nx)
    return TerrainRaster(
        x=xs,
        y=ys,
        z_initial=z0.reshape(shape),
        z_progress=z1.reshape(shape),
        extrapolated=ext.reshape(shape),
        site_rings=_rings(prep.site),
        fill_rings=_rings(prep.fill_region),
        cell=cell,
        dz_tolerance=params.dz_tolerance,
        region="fill_boundary" if prep.only_fill else "site",
    )