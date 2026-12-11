"""Collects everything a report needs from the database into a plain ReportContext."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Boundary, BoundaryPoint, Computation, Project, Survey
from app.schemas.computation import ComputationMethod
from app.services import computation_store as store
from app.services import progress_calc, progress_store
from app.services.report_render import InputRow, ReportContext
from app.services.surface_model import SurfaceError
from app.services.terrain_raster import TerrainRaster, build_terrain_raster
from app.services.volume_engine import EngineError, engine_params_from_settings

logger = logging.getLogger(__name__)


def _survey_row(db: Session, role: str, survey_id: int | None) -> InputRow:
    survey = db.get(Survey, survey_id) if survey_id is not None else None
    if survey is None:
        return InputRow(role, "-", None, "not set" if survey_id is None else "(deleted since the run)")
    detail = f"{survey.point_count:,} points"
    if survey.source_filename:
        detail = f"{survey.source_filename}, {detail}"
    return InputRow(role, f"#{survey.id}", survey.surveyed_on, detail)


def _boundary_row(db: Session, role: str, boundary_id: int | None) -> InputRow | None:
    if boundary_id is None:
        return None
    boundary = db.get(Boundary, boundary_id)
    if boundary is None:
        return InputRow(role, "-", None, "(deleted since the run)")
    vertices = db.scalar(
        select(func.count()).select_from(BoundaryPoint).where(BoundaryPoint.boundary_id == boundary.id)
    )
    return InputRow(role, f"#{boundary.id}", boundary.recorded_on, f"{vertices} vertices")


def _terrain(
    db: Session, comp: Computation, settings: dict, diagnostics: dict
) -> tuple[TerrainRaster | None, str | None]:
    """Rebuild the computation's surfaces from its stored inputs and sample a display raster.

    Returns (raster, None) or (None, reason). Never raises: a report without figures is
    better than no report.
    """
    # Inputs use ON DELETE SET NULL, so a deleted input shows up as a NULL id.
    missing = [
        label
        for label, value in (
            ("initial survey", comp.initial_survey_id),
            ("progress survey", comp.progress_survey_id),
            ("site boundary", comp.site_boundary_id),
        )
        if value is None
    ]
    # A fill boundary was used (the engine reported its area) but has been deleted since.
    if comp.fill_boundary_id is None and diagnostics.get("fill_boundary_area") is not None:
        missing.append("fill boundary")
    if missing:
        return None, f"the {', '.join(missing)} used by this computation no longer exist"

    initial = store.load_survey_xyz(db, comp.initial_survey_id)
    progress = store.load_survey_xyz(db, comp.progress_survey_id)
    site = store.load_boundary_xy(db, comp.site_boundary_id)
    fill = (
        store.load_boundary_xy(db, comp.fill_boundary_id)
        if comp.fill_boundary_id is not None
        else None
    )
    if len(initial) < 3 or len(progress) < 3 or len(site) < 3:
        return None, "the stored survey or boundary points are no longer complete"

    try:
        raster = build_terrain_raster(
            initial, progress, site, fill, engine_params_from_settings(settings, comp.method)
        )
    except (EngineError, SurfaceError) as exc:
        return None, f"the surfaces could not be rebuilt ({exc})"
    except Exception:  # noqa: BLE001
        logger.exception("terrain raster failed for computation %s", comp.id)
        return None, "the surfaces could not be rebuilt (see server logs)"
    return raster, None


def build_context(db: Session, project: Project, comp: Computation, title: str) -> ReportContext:
    inputs = [
        _survey_row(db, "Initial survey", comp.initial_survey_id),
        _survey_row(db, "Progress survey", comp.progress_survey_id),
        _boundary_row(db, "Site boundary", comp.site_boundary_id),
        _boundary_row(db, "Fill boundary", comp.fill_boundary_id) or InputRow("Fill boundary", "-", None, "none (fill measured over the whole site)"),
    ]

    history = []
    progress = db.get(Survey, comp.progress_survey_id) if comp.progress_survey_id else None
    if progress is not None and comp.method in ("grid", "tin"):
        runs = progress_store.completed_runs(
            db, project.id, method=ComputationMethod(comp.method), date_to=progress.surveyed_on
        )
        history = progress_calc.build_points(runs)

    stored = comp.parameters or {}
    settings = stored.get("resolved") or stored.get("requested") or {}
    diagnostics = stored.get("diagnostics") or {}
    terrain, terrain_note = _terrain(db, comp, settings, diagnostics)

    return ReportContext(
        title=title,
        project_name=project.name,
        project_description=project.description,
        crs=project.crs,
        length_unit=project.unit.value,
        computation_id=comp.id,
        method=comp.method,
        computed_at=comp.completed_at,
        generated_at=datetime.now(timezone.utc),
        site_area=comp.site_area,
        fill_area=comp.fill_area,
        fill_volume=comp.fill_volume,
        cut_volume=comp.cut_volume,
        inputs=inputs,
        settings=settings,
        diagnostics=diagnostics,
        history=history,
        terrain=terrain,
        terrain_note=terrain_note,
    )