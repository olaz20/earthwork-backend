"""Terrain figures for reports: TerrainRaster -> PNG bytes. Pure matplotlib, no pyplot.

Figures are built on standalone ``Figure`` objects with the Agg canvas, so nothing touches
pyplot's global state and rendering is safe inside a web worker or a Celery task.

* plan     2D hillshaded elevation of the initial and progress surfaces, side by side,
           shared colour scale and contour interval, site / fill boundaries on top.
* change   2D cut/fill map of dz = progress - initial on a symmetric diverging scale,
           dz = 0 line, dz-tolerance band neutral, extrapolated area hatched.
* view3d   3D views of both surfaces, same z-range and the same vertical exaggeration.
"""
from __future__ import annotations

import io
import math
from dataclasses import dataclass

import numpy as np

from .terrain_raster import TerrainRaster

NAVY = "#142B45"
GREEN = "#198754"
RED = "#C74747"
MUTED = "#718096"
NEUTRAL = "#F4F4F2"

_WIDTH_IN = 7.0  # ~ the PDF text width (176 mm)
_MAX_3D_SIDE = 90  # 3D mesh resolution (cells along the longer side)
_NICE = (1, 2, 2.5, 5, 10)


@dataclass(frozen=True)
class TerrainFigures:
    plan: bytes
    change: bytes
    view3d: bytes
    contour_interval: float
    vertical_exaggeration: float
    extrapolated_fraction: float


# ------------------------------------------------------------------------------ helpers
def _nice_step(span: float, target: int = 10) -> float:
    if not np.isfinite(span) or span <= 0:
        return 1.0
    raw = span / target
    mag = 10 ** math.floor(math.log10(raw))
    for m in _NICE:
        if raw <= m * mag:
            return m * mag
    return 10 * mag


def _png(fig, dpi: int) -> bytes:
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    FigureCanvasAgg(fig)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=dpi, facecolor="white")
    return buf.getvalue()


def _elevation_cmap():
    from matplotlib import colormaps
    from matplotlib.colors import ListedColormap

    return ListedColormap(colormaps["gist_earth"](np.linspace(0.22, 0.88, 256)))


def _cutfill_cmap():
    from matplotlib.colors import LinearSegmentedColormap

    return LinearSegmentedColormap.from_list("cutfill", [RED, NEUTRAL, GREEN])


def _style_plan_axes(ax, r: TerrainRaster) -> None:
    from matplotlib.ticker import MaxNLocator

    x0, x1, y0, y1 = r.extent
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_aspect("equal")
    ax.ticklabel_format(useOffset=False, style="plain")
    ax.xaxis.set_major_locator(MaxNLocator(4))
    ax.yaxis.set_major_locator(MaxNLocator(4))
    ax.tick_params(labelsize=5.5, colors=MUTED, length=2)
    for lbl in ax.get_yticklabels():
        lbl.set_rotation(90)
        lbl.set_va("center")
    for spine in ax.spines.values():
        spine.set_color("#DCE3EA")
    ax.annotate(
        "N", xy=(0.96, 0.95), xytext=(0.96, 0.80), xycoords="axes fraction",
        ha="center", va="center", fontsize=7, fontweight="bold", color=NAVY,
        arrowprops=dict(arrowstyle="-|>", color=NAVY, lw=0.8),
    )


def _outlines(ax, r: TerrainRaster) -> None:
    for ring in r.site_rings:
        ax.plot(ring[:, 0], ring[:, 1], color=NAVY, lw=0.9)
    for ring in r.fill_rings:
        ax.plot(ring[:, 0], ring[:, 1], color=NAVY, lw=0.8, ls=(0, (4, 2)))


def _panel_height(r: TerrainRaster, panel_w: float, lo: float, hi: float) -> float:
    x0, x1, y0, y1 = r.extent
    return float(np.clip(panel_w * (y1 - y0) / max(x1 - x0, 1e-9), lo, hi))


def _z_range(r: TerrainRaster) -> tuple[float, float]:
    z = np.concatenate([r.z_initial[r.valid], r.z_progress[r.valid]])
    lo, hi = float(z.min()), float(z.max())
    if hi - lo < 1e-9:
        lo, hi = lo - 0.5, hi + 0.5
    return lo, hi


# ---------------------------------------------------------------------------- 2D plan
def _plan_figure(r: TerrainRaster, sym: str, dpi: int) -> tuple[bytes, float]:
    from matplotlib.cm import ScalarMappable
    from matplotlib.colors import LightSource, Normalize
    from matplotlib.figure import Figure

    zmin, zmax = _z_range(r)
    norm = Normalize(zmin, zmax)
    cmap = _elevation_cmap()
    step = _nice_step(zmax - zmin)
    levels = np.arange(math.floor(zmin / step) * step, zmax + step, step)
    span = max(r.extent[1] - r.extent[0], r.extent[3] - r.extent[2])
    shade_exag = float(np.clip(0.15 * span / (zmax - zmin), 1, 30))
    ls = LightSource(azdeg=315, altdeg=45)

    panel_w = 2.95
    h = _panel_height(r, panel_w, 1.7, 4.3) + 0.55
    fig = Figure(figsize=(_WIDTH_IN, h), layout="constrained")
    axes = fig.subplots(1, 2, sharex=True, sharey=True)
    X, Y = np.meshgrid(r.x, r.y)

    for ax, z, title in (
        (axes[0], r.z_initial, "Initial surface"),
        (axes[1], r.z_progress, "Progress surface"),
    ):
        ok = np.isfinite(z)
        filled = np.where(ok, z, np.nanmean(z))
        rgb = ls.shade(filled, cmap=cmap, norm=norm, blend_mode="soft",
                       vert_exag=shade_exag, dx=r.cell, dy=r.cell)
        rgb[~ok] = (1, 1, 1, 0)
        ax.imshow(rgb, origin="lower", extent=r.extent, interpolation="bilinear")
        zm = np.ma.masked_invalid(z)
        major = levels[np.isclose(np.mod(levels / step, 5), 0)]
        ax.contour(X, Y, zm, levels=levels, colors="k", linewidths=0.25, alpha=0.45)
        if len(major):
            cs = ax.contour(X, Y, zm, levels=major, colors="k", linewidths=0.6, alpha=0.7)
            ax.clabel(cs, fontsize=4.5, fmt=lambda v: f"{v:g}")
        _outlines(ax, r)
        _style_plan_axes(ax, r)
        ax.set_title(title, fontsize=8, color=NAVY, fontweight="bold", loc="left")

    cb = fig.colorbar(ScalarMappable(norm, cmap), ax=list(axes), shrink=0.85, pad=0.02)
    cb.set_label(f"Elevation ({sym})", fontsize=6.5, color=MUTED)
    cb.ax.tick_params(labelsize=5.5, colors=MUTED)
    return _png(fig, dpi), step


# ----------------------------------------------------------------------- 2D cut / fill
def _change_figure(r: TerrainRaster, sym: str, dpi: int) -> bytes:
    import matplotlib as mpl
    from matplotlib.colors import Normalize
    from matplotlib.figure import Figure
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch

    dz = r.dz
    ok = np.isfinite(dz)
    lim = float(np.nanmax(np.abs(dz))) if ok.any() else 0.0
    lim = max(lim, r.dz_tolerance * 2, 1e-6)
    norm = Normalize(-lim, lim)
    shown = np.where(np.abs(dz) <= r.dz_tolerance, 0.0, dz)  # tolerance band is neutral

    panel_w = 5.6
    h = _panel_height(r, panel_w, 2.2, 5.2) + 0.8
    fig = Figure(figsize=(_WIDTH_IN, h), layout="constrained")
    ax = fig.subplots()
    X, Y = np.meshgrid(r.x, r.y)

    im = ax.imshow(np.ma.masked_invalid(shown), origin="lower", extent=r.extent,
                   cmap=_cutfill_cmap(), norm=norm, interpolation="nearest")
    # Outline the zones of real change. A bare dz = 0 contour traces survey noise on
    # undisturbed ground, so outline at the tolerance (or 2 % of the range if larger).
    thr = max(r.dz_tolerance, 0.02 * lim)
    dzm = np.ma.masked_invalid(dz)
    if np.nanmax(np.abs(dz)) > thr:
        ax.contour(X, Y, dzm, levels=[-thr, thr], colors=NAVY, linewidths=0.5)

    handles = [
        Patch(facecolor=GREEN, label="Fill (raised)"),
        Patch(facecolor=RED, label="Cut (lowered)"),
        Line2D([], [], color=NAVY, lw=0.5, label=f"Change outline (|dz| = {thr:.2g} {sym})"),
        Line2D([], [], color=NAVY, lw=0.9, label="Site boundary"),
    ]
    if r.fill_rings:
        handles.append(Line2D([], [], color=NAVY, lw=0.8, ls=(0, (4, 2)), label="Fill boundary"))
    ext = r.extrapolated & ok
    if ext.any():
        with mpl.rc_context({"hatch.color": "#4A5568", "hatch.linewidth": 0.4}):
            ax.contourf(X, Y, np.ma.masked_where(~ok, ext.astype(float)), levels=[0.5, 1.5],
                        colors="none", hatches=["//////"])
        handles.append(Patch(facecolor="white", edgecolor="#4A5568", hatch="//////",
                             label="Extrapolated beyond survey"))
    _outlines(ax, r)
    _style_plan_axes(ax, r)

    cb = fig.colorbar(im, ax=ax, shrink=0.9, pad=0.02)
    cb.set_label(f"Elevation change, progress - initial ({sym})", fontsize=6.5, color=MUTED)
    cb.ax.tick_params(labelsize=5.5, colors=MUTED)
    fig.legend(handles=handles, loc="outside lower center", ncol=min(len(handles), 3),
               fontsize=6, frameon=False)
    return _png(fig, dpi)


# ---------------------------------------------------------------------------------- 3D
def _grid_triangles(valid: np.ndarray) -> np.ndarray:
    ny, nx = valid.shape
    idx = np.arange(ny * nx).reshape(ny, nx)
    a, b, c, d = idx[:-1, :-1], idx[:-1, 1:], idx[1:, :-1], idx[1:, 1:]
    q = valid[:-1, :-1] & valid[:-1, 1:] & valid[1:, :-1] & valid[1:, 1:]
    return np.vstack([
        np.column_stack([a[q], b[q], d[q]]),
        np.column_stack([a[q], d[q], c[q]]),
    ])


def _vertical_exaggeration(horizontal: float, relief: float) -> float:
    raw = 0.25 * horizontal / max(relief, 1e-9)
    if raw <= 1:
        return 1.0
    candidates = [m * 10 ** e for e in range(0, 4) for m in (1, 2, 5)]
    return float(max(c for c in candidates if c <= raw))


def _view3d_figure(r: TerrainRaster, sym: str, dpi: int) -> tuple[bytes, float]:
    from matplotlib.cm import ScalarMappable
    from matplotlib.colors import Normalize
    from matplotlib.figure import Figure
    from matplotlib.ticker import MaxNLocator
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection  # registers the 3d projection

    s = max(1, math.ceil(max(r.z_initial.shape) / _MAX_3D_SIDE))
    xs, ys = r.x[::s], r.y[::s]
    ox, oy = r.extent[0], r.extent[2]
    X, Y = np.meshgrid(xs - ox, ys - oy)
    valid = r.valid[::s, ::s]
    tris = _grid_triangles(valid)

    zmin, zmax = _z_range(r)
    dx, dy = r.extent[1] - ox, r.extent[3] - oy
    ve = _vertical_exaggeration(max(dx, dy), zmax - zmin)
    norm = Normalize(zmin, zmax)
    cmap = _elevation_cmap()
    light = np.array([-1.0, 1.0, 1.4])
    light /= np.linalg.norm(light)

    fig = Figure(figsize=(_WIDTH_IN, 2.8), layout="constrained")
    for i, (z, title) in enumerate(((r.z_initial, "Initial surface"), (r.z_progress, "Progress surface"))):
        ax = fig.add_subplot(1, 2, i + 1, projection="3d")
        Z = z[::s, ::s]
        if len(tris):
            P = np.stack([X.ravel(), Y.ravel(), Z.ravel()], axis=1)[tris]  # (T, 3, 3)
            e = P.copy()
            e[..., 2] *= ve  # shade what the viewer sees
            n = np.cross(e[:, 1] - e[:, 0], e[:, 2] - e[:, 0])
            n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-12
            n[n[:, 2] < 0] *= -1
            shade = 0.45 + 0.55 * np.clip(n @ light, 0, 1)
            rgb = cmap(norm(P[..., 2].mean(axis=1)))[:, :3] * shade[:, None]
            ax.add_collection3d(Poly3DCollection(P, facecolors=rgb, edgecolors=rgb, linewidths=0.15))  # edges hide seams
        for ring in r.site_rings:
            ax.plot(ring[:, 0] - ox, ring[:, 1] - oy, zmin, color=NAVY, lw=0.6)
        ax.set_xlim(0, dx)
        ax.set_ylim(0, dy)
        ax.set_zlim(zmin, zmax)
        ax.set_box_aspect((dx, dy, (zmax - zmin) * ve), zoom=1.3)
        ax.view_init(elev=32, azim=-58)
        ax.set_title(title, fontsize=8, color=NAVY, fontweight="bold", loc="left", y=0.92)
        ax.tick_params(labelsize=5, colors=MUTED, pad=0)
        ax.zaxis.set_major_locator(MaxNLocator(3))
        ax.set_xlabel(f"E - {ox:,.0f} ({sym})", fontsize=5.5, color=MUTED, labelpad=-4)
        ax.set_ylabel(f"N - {oy:,.0f} ({sym})", fontsize=5.5, color=MUTED, labelpad=-4)
        ax.set_zlabel(f"Elev. ({sym})", fontsize=5.5, color=MUTED, labelpad=-4)
        for axis in (ax.xaxis, ax.yaxis, ax.zaxis):
            axis.set_pane_color((1, 1, 1, 0))
            axis._axinfo["grid"]["color"] = (0.86, 0.89, 0.92, 1)
            axis._axinfo["grid"]["linewidth"] = 0.3
    cb = fig.colorbar(ScalarMappable(norm, cmap), ax=fig.axes, shrink=0.6, pad=0.02)
    cb.set_label(f"Elevation ({sym})", fontsize=6.5, color=MUTED)
    cb.ax.tick_params(labelsize=5.5, colors=MUTED)
    return _png(fig, dpi), ve


# ----------------------------------------------------------------------------- public
def render_terrain_figures(r: TerrainRaster, sym: str, dpi: int = 200) -> TerrainFigures:
    if not r.valid.any():
        raise ValueError("terrain raster has no valid cells")
    plan, step = _plan_figure(r, sym, dpi)
    change = _change_figure(r, sym, dpi)
    view3d, ve = _view3d_figure(r, sym, dpi)
    v = r.valid
    return TerrainFigures(
        plan=plan,
        change=change,
        view3d=view3d,
        contour_interval=step,
        vertical_exaggeration=ve,
        extrapolated_fraction=float(r.extrapolated[v].mean()),
    )