"""Pure report renderers: ReportContext -> bytes. No database, no FastAPI."""
from __future__ import annotations

import io
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Sequence
from xml.sax.saxutils import escape

from app.schemas.progress import ProgressPoint

_UNIT_SYMBOLS = {
    "metre": "m", "meter": "m", "metres": "m", "meters": "m", "m": "m",
    "foot": "ft", "feet": "ft", "ft": "ft",
    "us_survey_foot": "ft (US)", "us_foot": "ft (US)",
}

_DIAGNOSTIC_LABELS = [
    ("actual_fill_area", "Actual area in fill", "area"),
    ("fill_boundary_area", "Designated fill-boundary area", "area"),
    ("actual_cut_area", "Actual area in cut", "area"),
    ("integrated_area", "Area included in integration", "area"),
    ("initial_points_used", "Initial survey points used", "int"),
    ("progress_points_used", "Progress survey points used", "int"),
    ("duplicate_points_merged", "Duplicate points merged", "int"),
    ("survey_point_spacing", "Typical point spacing", "len"),
    ("max_fill_depth", "Maximum fill depth", "len"),
    ("max_cut_depth", "Maximum cut depth", "len"),
    ("extrapolated_area_fraction", "Integrated area extrapolated beyond survey", "pct"),
    ("extrapolated_vertex_fraction", "Mesh vertices extrapolated beyond survey", "pct"),
    ("max_extrapolation_distance", "Maximum extrapolation distance", "len"),
]

_METHOD_NOTES = {
    "grid": "Regular grid. Cells crossing a boundary are clipped exactly to the polygon and weighted by the clipped area.",
    "tin": "Both surfaces are evaluated on one common triangulation; triangles are split along the "
    "zero-change line and integrated exactly.",
}


@dataclass(frozen=True)
class InputRow:
    role: str
    ref: str  # e.g. "#12"
    date: date | None
    detail: str


@dataclass(frozen=True)
class ReportContext:
    title: str
    project_name: str
    project_description: str | None
    crs: str | None
    length_unit: str
    computation_id: int
    method: str | None
    computed_at: datetime | None
    generated_at: datetime
    site_area: float
    fill_area: float
    fill_volume: float
    cut_volume: float
    inputs: Sequence[InputRow]
    settings: dict
    diagnostics: dict
    history: Sequence[ProgressPoint] = field(default_factory=tuple)

    @property
    def warnings(self) -> list[str]:
        return list(self.diagnostics.get("warnings", []))

    @property
    def net_volume(self) -> float:
        return self.fill_volume - self.cut_volume
    
    @property
    def actual_fill_area(self) -> float | None:
        value = self.diagnostics.get("actual_fill_area")
        return float(value) if value is not None else None

    @property
    def fill_boundary_area(self) -> float | None:
        value = self.diagnostics.get("fill_boundary_area")
        return float(value) if value is not None else None

    @property
    def actual_cut_area(self) -> float | None:
        value = self.diagnostics.get("actual_cut_area")
        return float(value) if value is not None else None

    @property
    def percent_area(self) -> float | None:
        return round(min(max(self.fill_area / self.site_area * 100, 0), 100), 2) if self.site_area > 0 else None

    @property
    def sym(self) -> str:
        return _UNIT_SYMBOLS.get(self.length_unit.lower(), self.length_unit)


def _rich(text: str) -> str:
    """Escape for reportlab Paragraph and turn unit superscripts into markup
    (the built-in PDF fonts silently drop the characters 2 and 3 in superscript form)."""
    return escape(text).replace("\u00b2", "<super>2</super>").replace("\u00b3", "<super>3</super>")


def _n(v: float | None, d: int = 2) -> str:
    return "-" if v is None else f"{v:,.{d}f}"


def _diag_rows(ctx: ReportContext) -> list[tuple[str, str]]:
    rows = []
    for key, label, kind in _DIAGNOSTIC_LABELS:
        if key not in ctx.diagnostics or ctx.diagnostics[key] is None:
            continue
        v = ctx.diagnostics[key]
        text = {
            "int": f"{int(v):,}",
            "len": f"{_n(v)} {ctx.sym}",
            "area": f"{_n(v)} {ctx.sym}²",
            "pct": f"{v * 100:.1f}%",
        }[kind]
        rows.append((label, text))
    return rows


def _setting_rows(ctx: ReportContext) -> list[tuple[str, str]]:
    rows = []
    for k, v in ctx.settings.items():
        text = "auto / none" if v is None else (f"{v:,.4g}" if isinstance(v, float) else str(v))
        rows.append((k.replace("_", " ").capitalize(), text))
    return rows



def render_pdf(ctx: ReportContext) -> bytes:
    from reportlab.graphics.charts.barcharts import VerticalBarChart
    from reportlab.graphics.shapes import Drawing
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
        PageBreak,
        KeepTogether,
    )

    # ---------------------------------------------------------
    # Brand / report theme
    # ---------------------------------------------------------
    NAVY = colors.HexColor("#142B45")
    BLUE = colors.HexColor("#2463A6")
    LIGHT_BLUE = colors.HexColor("#EDF3F9")
    GREEN = colors.HexColor("#198754")
    LIGHT_GREEN = colors.HexColor("#EAF5EF")
    RED = colors.HexColor("#C74747")
    LIGHT_RED = colors.HexColor("#FBEFEF")
    TEXT = colors.HexColor("#253448")
    MUTED = colors.HexColor("#718096")
    BORDER = colors.HexColor("#DCE3EA")
    PALE = colors.HexColor("#F6F8FA")
    WHITE = colors.white

    PAGE_W, PAGE_H = A4
    LEFT = RIGHT = 17 * mm
    TOP = 19 * mm
    BOTTOM = 19 * mm
    W = PAGE_W - LEFT - RIGHT
    sym = ctx.sym

    # ---------------------------------------------------------
    # Styles
    # ---------------------------------------------------------
    styles = getSampleStyleSheet()

    styles.add(ParagraphStyle(
        name="Eyebrow",
        fontName="Helvetica-Bold",
        fontSize=8,
        leading=10,
        textColor=BLUE,
        spaceAfter=5,
    ))
    styles.add(ParagraphStyle(
        name="ReportTitle",
        fontName="Helvetica-Bold",
        fontSize=23,
        leading=27,
        textColor=NAVY,
        spaceAfter=5,
    ))
    styles.add(ParagraphStyle(
        name="Subtitle",
        fontName="Helvetica",
        fontSize=9,
        leading=13,
        textColor=MUTED,
        spaceAfter=10,
    ))
    styles.add(ParagraphStyle(
        name="Section",
        fontName="Helvetica-Bold",
        fontSize=12,
        leading=15,
        textColor=NAVY,
        spaceBefore=9,
        spaceAfter=6,
        keepWithNext=True,
    ))
    styles.add(ParagraphStyle(
        name="BodyCustom",
        fontName="Helvetica",
        fontSize=8.5,
        leading=12,
        textColor=TEXT,
    ))
    styles.add(ParagraphStyle(
        name="SmallCustom",
        fontName="Helvetica",
        fontSize=7.3,
        leading=10,
        textColor=MUTED,
    ))
    styles.add(ParagraphStyle(
        name="TableHead",
        fontName="Helvetica-Bold",
        fontSize=7.5,
        leading=9,
        textColor=WHITE,
    ))
    styles.add(ParagraphStyle(
        name="TableCell",
        fontName="Helvetica",
        fontSize=7.7,
        leading=10,
        textColor=TEXT,
    ))
    styles.add(ParagraphStyle(
        name="TableCellBold",
        fontName="Helvetica-Bold",
        fontSize=7.7,
        leading=10,
        textColor=NAVY,
    ))
    styles.add(ParagraphStyle(
        name="TableRight",
        fontName="Helvetica",
        fontSize=7.7,
        leading=10,
        textColor=TEXT,
        alignment=TA_RIGHT,
    ))
    styles.add(ParagraphStyle(
        name="WarningCustom",
        fontName="Helvetica",
        fontSize=8,
        leading=11,
        textColor=colors.HexColor("#8A4B08"),
    ))
    styles.add(ParagraphStyle(
        name="CardLabel",
        fontName="Helvetica-Bold",
        fontSize=7,
        leading=9,
        textColor=MUTED,
    ))
    styles.add(ParagraphStyle(
        name="CardValue",
        fontName="Helvetica-Bold",
        fontSize=16,
        leading=19,
        textColor=NAVY,
    ))
    styles.add(ParagraphStyle(
        name="CardUnit",
        fontName="Helvetica",
        fontSize=7,
        leading=9,
        textColor=MUTED,
    ))

    def P(value, style="TableCell"):
        """Safely create a ReportLab paragraph."""
        return Paragraph(_rich(str(value)), styles[style])

    def fmt(value, decimals=2):
        return "-" if value is None else f"{value:,.{decimals}f}"

    def section(title, subtitle=None):
        result = [Paragraph(escape(title.upper()), styles["Section"])]
        if subtitle:
            result.append(Paragraph(escape(subtitle), styles["SmallCustom"]))
            result.append(Spacer(1, 4))
        return result

    # ---------------------------------------------------------
    # Standard engineering table
    # ---------------------------------------------------------
    def report_table(rows, widths, right=(), repeat=True):
        data = []

        for row_index, row in enumerate(rows):
            formatted = []
            for col_index, value in enumerate(row):
                if row_index == 0:
                    style = "TableHead"
                elif col_index in right:
                    style = "TableRight"
                else:
                    style = "TableCell"

                formatted.append(P(value, style))

            data.append(formatted)

        tbl = Table(
            data,
            colWidths=widths,
            repeatRows=1 if repeat else 0,
            hAlign="LEFT",
        )

        tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), NAVY),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("GRID", (0, 0), (-1, -1), 0.35, BORDER),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, PALE]),
            ("LEFTPADDING", (0, 0), (-1, -1), 7),
            ("RIGHTPADDING", (0, 0), (-1, -1), 7),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))

        return tbl

    # ---------------------------------------------------------
    # Executive metric cards
    # ---------------------------------------------------------
    def metric_card(label, value, unit, value_color=NAVY):
        label_p = Paragraph(label.upper(), styles["CardLabel"])

        value_style = ParagraphStyle(
            name=f"MetricValue{label}",
            parent=styles["CardValue"],
            textColor=value_color,
        )
        value_p = Paragraph(value, value_style)
        unit_p = Paragraph(unit, styles["CardUnit"])

        card = Table(
            [[label_p], [value_p], [unit_p]],
            colWidths=[W / 3 - 5],
        )

        card.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), LIGHT_BLUE),
            ("BOX", (0, 0), (-1, -1), 0.6, BORDER),
            ("ROUNDEDCORNERS", [7, 7, 7, 7]),
            ("LEFTPADDING", (0, 0), (-1, -1), 10),
            ("RIGHTPADDING", (0, 0), (-1, -1), 7),
            ("TOPPADDING", (0, 0), (-1, 0), 9),
            ("BOTTOMPADDING", (0, 0), (-1, 0), 3),
            ("TOPPADDING", (0, 1), (-1, 1), 2),
            ("BOTTOMPADDING", (0, 1), (-1, 1), 2),
            ("TOPPADDING", (0, 2), (-1, 2), 2),
            ("BOTTOMPADDING", (0, 2), (-1, 2), 9),
        ]))

        return card

    def metric_grid():
        cards = [
            metric_card("Site area", fmt(ctx.site_area), f"{sym}²"),
            metric_card(
                "Fill volume",
                fmt(ctx.fill_volume),
                f"{sym}³",
                GREEN,
            ),
            metric_card(
                "Cut volume",
                fmt(ctx.cut_volume),
                f"{sym}³",
                RED,
            ),
            metric_card(
                "Net volume",
                fmt(ctx.net_volume),
                f"{sym}³",
                BLUE,
            ),
            metric_card(
                "Actual fill area",
                fmt(ctx.actual_fill_area),
                f"{sym}²",
                GREEN,
            ),
            metric_card(
                "Actual cut area",
                fmt(ctx.actual_cut_area),
                f"{sym}²",
                RED,
            ),
        ]

        rows = [
            cards[0:3],
            cards[3:6],
        ]

        grid = Table(
            rows,
            colWidths=[W / 3] * 3,
            rowHeights=[76, 76],
        )
        grid.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 2),
            ("RIGHTPADDING", (0, 0), (-1, -1), 2),
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]))
        return grid

    # ---------------------------------------------------------
    # Volume chart
    # ---------------------------------------------------------
    def volume_chart():
        values = [
            ctx.fill_volume,
            -ctx.cut_volume,
            ctx.net_volume,
        ]

        drawing = Drawing(W, 112)

        chart = VerticalBarChart()
        chart.x = 45
        chart.y = 24
        chart.width = W - 65
        chart.height = 75
        chart.data = [values]

        chart.categoryAxis.categoryNames = [
            "Fill",
            "Cut",
            "Net",
        ]
        chart.categoryAxis.labels.fontName = "Helvetica"
        chart.categoryAxis.labels.fontSize = 7
        chart.categoryAxis.labels.fillColor = MUTED

        chart.valueAxis.labels.fontName = "Helvetica"
        chart.valueAxis.labels.fontSize = 7
        chart.valueAxis.labels.fillColor = MUTED
        chart.valueAxis.strokeColor = BORDER
        chart.categoryAxis.strokeColor = BORDER

        low = min(values + [0])
        high = max(values + [0])
        padding = max((high - low) * 0.15, 1)

        chart.valueAxis.valueMin = min(0, low - padding)
        chart.valueAxis.valueMax = high + padding

        chart.barWidth = 28
        chart.groupSpacing = 18

        chart.bars[(0, 0)].fillColor = GREEN
        chart.bars[(0, 1)].fillColor = RED
        chart.bars[(0, 2)].fillColor = BLUE

        drawing.add(chart)
        return drawing

    # ---------------------------------------------------------
    # Footer / page numbering
    # ---------------------------------------------------------
    def footer(canvas, doc):
        canvas.saveState()

        canvas.setStrokeColor(BORDER)
        canvas.setLineWidth(0.5)
        canvas.line(LEFT, 14 * mm, PAGE_W - RIGHT, 14 * mm)

        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(MUTED)

        canvas.drawString(
            LEFT,
            9 * mm,
            f"{ctx.project_name} | Computation #{ctx.computation_id}",
        )

        canvas.drawRightString(
            PAGE_W - RIGHT,
            9 * mm,
            f"Page {doc.page}",
        )

        canvas.restoreState()

    # ---------------------------------------------------------
    # Document setup
    # ---------------------------------------------------------
    buf = io.BytesIO()

    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=LEFT,
        rightMargin=RIGHT,
        topMargin=TOP,
        bottomMargin=BOTTOM,
        title=ctx.title,
        author="Earthwork Reporting System",
        subject="Earthwork volume and terrain comparison report",
    )

    story = []

    # =========================================================
    # PAGE 1 - EXECUTIVE SUMMARY
    # =========================================================
    story.append(Paragraph(
        "EARTHWORK / TOPOGRAPHIC REPORT",
        styles["Eyebrow"],
    ))

    story.append(Paragraph(
        escape(ctx.title),
        styles["ReportTitle"],
    ))

    computed_text = (
        ctx.computed_at.strftime("%d %b %Y, %H:%M UTC")
        if ctx.computed_at else "Not available"
    )

    method_text = (ctx.method or "Not specified").upper()

    story.append(Paragraph(
        f"{escape(ctx.project_name)}"
        f" &nbsp; | &nbsp; Computation #{ctx.computation_id}"
        f" &nbsp; | &nbsp; {method_text}"
        f" &nbsp; | &nbsp; {computed_text}",
        styles["Subtitle"],
    ))

    # Project description / summary
    description = (
        ctx.project_description.strip()
        if ctx.project_description
        else (
            "This report presents the earthwork volume comparison "
            "between the initial and progress survey surfaces."
        )
    )

    intro = Table(
        [[Paragraph(
            f"<b>PROJECT SUMMARY</b><br/>{escape(description)}",
            styles["BodyCustom"],
        )]],
        colWidths=[W],
    )
    intro.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), LIGHT_BLUE),
        ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 9),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
    ]))
    story.extend([intro, Spacer(1, 9)])

    story.extend(section("Executive results"))
    story.extend([metric_grid(), Spacer(1, 5)])

    # Fill boundary area is a separate concept from actual fill area.
    if ctx.fill_boundary_area is not None:
        boundary_note = (
            f"Designated fill-boundary area: "
            f"<b>{fmt(ctx.fill_boundary_area)} {sym}²</b>. "
            "This is the clipped boundary region and is not necessarily "
            "the area that experienced positive elevation change."
        )
        story.append(Paragraph(boundary_note, styles["SmallCustom"]))
        story.append(Spacer(1, 5))

    story.extend(section(
        "Volume comparison",
        f"Positive values represent fill; negative values represent cut. "
        f"Net volume = fill volume minus cut volume. Units: {sym}³.",
    ))
    story.append(volume_chart())

    # Sign convention
    story.append(Spacer(1, 4))
    story.append(Paragraph(
        "<b>Sign convention:</b> Elevation difference is calculated as "
        "progress surface minus initial surface. Positive difference "
        "indicates fill; negative difference indicates cut.",
        styles["SmallCustom"],
    ))

    # Compact metadata
    story.extend(section("Project and computation information"))

    metadata = [
        ("Project", ctx.project_name),
        ("Computation ID", f"#{ctx.computation_id}"),
        ("Computation method", method_text),
        ("Coordinate reference system", ctx.crs or "Not specified"),
        ("Length unit", ctx.length_unit),
        ("Computed at", computed_text),
        (
            "Report generated",
            ctx.generated_at.strftime("%d %b %Y, %H:%M UTC"),
        ),
    ]

    if ctx.project_description:
        metadata.insert(1, ("Description", ctx.project_description))

    meta_rows = [("Property", "Value")] + metadata

    story.append(report_table(
        meta_rows,
        [W * 0.30, W * 0.70],
    ))

    # =========================================================
    # PAGE 2 - TECHNICAL DETAILS
    # =========================================================
    story.append(PageBreak())

    story.append(Paragraph(
        "TECHNICAL REPORT",
        styles["Eyebrow"],
    ))
    story.append(Paragraph(
        "Methodology & Data Quality",
        styles["ReportTitle"],
    ))
    story.append(Paragraph(
        "Computation inputs, processing configuration and "
        "available quality-control diagnostics.",
        styles["Subtitle"],
    ))

    # Method explanation
    story.extend(section("Computation methodology"))

    method_note = _METHOD_NOTES.get(
        (ctx.method or "").lower(),
        "Method description was not available for this computation.",
    )

    story.append(Paragraph(
        escape(method_note),
        styles["BodyCustom"],
    ))
    story.append(Spacer(1, 5))

    story.append(Paragraph(
        "<b>Volume interpretation:</b> Fill volume is the integrated "
        "positive elevation difference. Cut volume is the magnitude of "
        "the integrated negative elevation difference. Net volume is "
        "fill minus cut.",
        styles["BodyCustom"],
    ))

    # Inputs
    story.extend(section("Survey and boundary inputs"))

    input_rows = [("Input", "Reference", "Date", "Details")]

    for item in ctx.inputs:
        input_rows.append((
            item.role,
            item.ref,
            item.date.isoformat() if item.date else "-",
            item.detail,
        ))

    if len(input_rows) == 1:
        input_rows.append(("-", "-", "-", "No input records available"))

    story.append(report_table(
        input_rows,
        [
            W * 0.22,
            W * 0.13,
            W * 0.17,
            W * 0.48,
        ],
    ))

    # Parameters
    story.extend(section("Resolved computation parameters"))

    settings = _setting_rows(ctx)
    parameter_rows = [("Parameter", "Value")] + settings

    if not settings:
        parameter_rows.append(("-", "No parameter details available"))

    story.append(report_table(
        parameter_rows,
        [W * 0.45, W * 0.55],
    ))

    # Diagnostics
    diagnostics = _diag_rows(ctx)

    if diagnostics:
        story.extend(section(
            "Data quality and computation diagnostics",
            "Values reported by the completed computation.",
        ))

        diagnostic_rows = [("Diagnostic", "Result")] + diagnostics

        story.append(report_table(
            diagnostic_rows,
            [W * 0.60, W * 0.40],
            right={1},
        ))

    # Warnings
    if ctx.warnings:
        story.extend(section("Warnings and observations"))

        for warning in ctx.warnings:
            warning_box = Table(
                [[Paragraph(
                    f"<b>!</b> &nbsp; {escape(str(warning))}",
                    styles["WarningCustom"],
                )]],
                colWidths=[W],
            )
            warning_box.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FFF7E8")),
                ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#EBCB91")),
                ("LEFTPADDING", (0, 0), (-1, -1), 9),
                ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]))
            story.extend([warning_box, Spacer(1, 4)])

    # Explicitly avoid presenting unavailable terrain graphics as real.
    story.extend(section("Terrain visualization"))

    story.append(Paragraph(
        "A terrain surface, cut/fill distribution map and cross-section "
        "are not included in this report because the report context does "
        "not currently provide the actual computation surfaces or mesh. "
        "These figures should be added only when they can be generated "
        "from the same stored surfaces and configuration used by the "
        "completed computation.",
        styles["SmallCustom"],
    ))

    # =========================================================
    # PROGRESS HISTORY - only when available
    # =========================================================
    if ctx.history:
        story.append(PageBreak())

        story.append(Paragraph(
            "PROJECT MONITORING",
            styles["Eyebrow"],
        ))
        story.append(Paragraph(
            "Progress History",
            styles["ReportTitle"],
        ))
        story.append(Paragraph(
            "Historical earthwork quantities recorded from completed "
            "survey comparisons.",
            styles["Subtitle"],
        ))

        history_rows = [[
            "Survey date",
            f"Fill volume ({sym}³)",
            f"Cut volume ({sym}³)",
            f"Fill area ({sym}²)",
            "Historical area ratio (%)",
        ]]

        for point in ctx.history:
            history_rows.append((
                point.date.isoformat(),
                fmt(point.fill_volume),
                fmt(point.cut_volume),
                fmt(point.fill_area),
                fmt(point.percent_complete_area, 1),
            ))

        story.append(report_table(
            history_rows,
            [
                W * 0.19,
                W * 0.20,
                W * 0.20,
                W * 0.20,
                W * 0.21,
            ],
            right={1, 2, 3, 4},
        ))

        story.append(Spacer(1, 8))

        story.append(Paragraph(
            "The historical area ratio is retained as a historical "
            "indicator from the progress records. It is not a verified "
            "project completion percentage or a measure of remaining "
            "earthwork quantity.",
            styles["SmallCustom"],
        ))

    # ---------------------------------------------------------
    # Build PDF
    # ---------------------------------------------------------
    doc.build(
        story,
        onFirstPage=footer,
        onLaterPages=footer,
    )

    return buf.getvalue()

# ------------------------------------------------------------------------------ XLSX
def render_xlsx(ctx: ReportContext) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    head_fill = PatternFill("solid", fgColor="1F4E79")
    sym = ctx.sym

    def sheet(ws, rows, header_row=1, number_cols=()):
        for r in rows:
            ws.append(list(r))
        for c in ws[header_row]:
            c.font, c.fill = Font(bold=True, color="FFFFFF"), head_fill
        for col in number_cols:
            for c in ws[get_column_letter(col)][header_row:]:
                c.number_format = "#,##0.00"
                c.alignment = Alignment(horizontal="right")
        for i, col in enumerate(ws.columns, 1):
            ws.column_dimensions[get_column_letter(i)].width = min(60, max(12, max(len(str(c.value or "")) for c in col) + 2))

    ws = wb.active
    ws.title = "Summary"
    
    rows = [
        ("Metric", "Value", "Unit"),
        ("Site area", ctx.site_area, f"{sym}²"),
        ("Actual area in fill", ctx.actual_fill_area, f"{sym}²"),
    ]

    if ctx.fill_boundary_area is not None:
        rows.append((
            "Designated fill-boundary area",
            ctx.fill_boundary_area,
            f"{sym}²",
        ))

    rows.extend([
        ("Actual area in cut", ctx.actual_cut_area, f"{sym}²"),
        ("Fill volume", ctx.fill_volume, f"{sym}³"),
        ("Cut volume", ctx.cut_volume, f"{sym}³"),
        ("Net volume (fill - cut)", ctx.net_volume, f"{sym}³"),
    ])

    sheet(ws, rows, number_cols=(2,))
    ws.append([])
    for k, v in [("Project", ctx.project_name), ("Report", ctx.title), ("Computation", f"#{ctx.computation_id}"),
                 ("Method", ctx.method or "-"), ("CRS", ctx.crs or "not set"), ("Length unit", ctx.length_unit),
                 ("Generated", f"{ctx.generated_at:%Y-%m-%d %H:%M UTC}")]:
        ws.append([k, v])
    for w in ctx.warnings:
        ws.append(["Warning", w])

    sheet(wb.create_sheet("Inputs"), [("Input", "ID", "Date", "Details")] +
          [(i.role, i.ref, i.date.isoformat() if i.date else "-", i.detail) for i in ctx.inputs])
    sheet(wb.create_sheet("Parameters"), [("Parameter", "Value")] + _setting_rows(ctx))
    drows = _diag_rows(ctx)
    if drows:
        sheet(wb.create_sheet("Data quality"), [("Check", "Value")] + drows)
    if ctx.history:
        sheet(wb.create_sheet("Progress"),
              [("Survey date", f"Fill volume ({sym}³)", f"Cut volume ({sym}³)", f"Fill area ({sym}²)", "% by area")] +
              [(p.date, p.fill_volume, p.cut_volume, p.fill_area, p.percent_complete_area) for p in ctx.history],
              number_cols=(2, 3, 4, 5))

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


RENDERERS = {"pdf": render_pdf, "xlsx": render_xlsx}
MEDIA_TYPES = {
    "pdf": "application/pdf",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}