"""Draws the dashboard currently on screen as one slide with native, editable charts.

The browser sends the figures it already shows, so slide and screen always agree.
"""
import io
import re
import textwrap
from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field
from pptx import Presentation
from pptx.chart.data import CategoryChartData, XyChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE as T, XL_LABEL_POSITION as POS, XL_LEGEND_POSITION as LP, XL_MARKER_STYLE, XL_TICK_LABEL_POSITION as TICK
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml import parse_xml
from pptx.oxml.ns import nsdecls, qn
from pptx.util import Inches as I, Pt

from pipeline.pptx_render import (
    GREY, WHITE, rect, text,
)

# Same colours as the dashboard on screen (comparisonChartOptions.js, sacDashboard.css).
_rgb = RGBColor.from_string
BG, LINE, NAVY, PALE = _rgb("F1F4F8"), _rgb("E0E7EF"), _rgb("0F2747"), _rgb("B9CCE2")
BLUE, LIGHT, SLATE, ORANGE = _rgb("1264B8"), _rgb("A9B8CB"), _rgb("7C8FA8"), _rgb("D9822B")
GREEN, RED, DARK = _rgb("16865B"), _rgb("C93545"), NAVY
DONUT = [_rgb(c) for c in ("1264B8", "0E9AA7", "7A5BC4", "D9822B", "4F9BE0", "5E8C3A")]
Text = Field(default="", max_length=300)


class Growth(BaseModel):
    label: str = Field(default="", max_length=20)
    status: str = Field(default="", max_length=20)


class FilterChip(BaseModel):
    label: str = Text
    value: str = Text
    highlighted: bool = False


class KpiTile(BaseModel):
    title: str = Text
    value: str = Text
    unit: str = Text
    prior: str = Text
    growth: str = Field(default="", max_length=20)
    status: str = Field(default="", max_length=20)


class Series(BaseModel):
    name: str = Text
    values: List[Optional[float]] = Field(default_factory=list, max_length=200)


class Cell(BaseModel):
    """One heat map field with the colours it has on screen."""
    text: str = Field(default="", max_length=20)
    color: str = Field(default="#F6F8FB", pattern=r"^#[0-9A-Fa-f]{6}$")
    ink: str = Field(default="#0F2747", pattern=r"^#[0-9A-Fa-f]{6}$")


class ChartTile(BaseModel):
    title: str = Text
    note: str = Text
    kind: Literal["trend", "ranked", "columns", "donut", "combo", "heatmap", "waterfall", "stacked", "scatter", "bullet", "empty"]
    style: Literal["line", "column", "column_line", "side", "stack", "pie"] = "column"
    message: str = Text
    categories: List[str] = Field(default_factory=list, max_length=200)
    series: List[Series] = Field(default_factory=list, max_length=8)
    growth: List[Growth] = Field(default_factory=list, max_length=200)
    colors: List[str] = Field(default_factory=list, max_length=12)
    cells: List[List[Cell]] = Field(default_factory=list, max_length=12)
    axis_min: float = 0
    color: str = Field(default="#1264B8", pattern=r"^#[0-9A-Fa-f]{6}$")  # of the current year, or of the first measure


class DashboardView(BaseModel):
    title: str = Text
    currency: str = Text
    filters: List[FilterChip] = Field(default_factory=list, max_length=18)
    kpis: List[KpiTile] = Field(default_factory=list, max_length=7)
    charts: List[ChartTile] = Field(default_factory=list, max_length=12)
    primary_count: int = Field(default=2, ge=0, le=2)
    subtitle: str = Text
    insight: str = Field(default="", max_length=600)
    data_label: str = Field(default="Synthetic sample data, not actual business figures", max_length=120)


def _short(value: str, width: float, size: float = 9) -> str:
    """Cut a one line text to what fits in `width` inches."""
    limit = max(4, int(width * 133 / size))
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _tone(status: str):
    return GREEN if status == "favorable" else RED if status == "unfavorable" else GREY


def _number_format(series: List[Series]) -> str:
    top = max((abs(v) for s in series for v in s.values if v is not None), default=0)
    return '#,##0.0,,"M"' if top >= 1e6 else '#,##0,"K"' if top >= 1e4 else "#,##0"


def _plain_axis(chart, number_format: str, visible: bool = True):
    axis = chart.value_axis
    axis.tick_labels.number_format, axis.tick_labels.number_format_is_linked = number_format, False
    axis.format.line.fill.background()
    axis.has_major_gridlines = visible
    if visible:
        axis.major_gridlines.format.line.color.rgb = LINE
    axis.visible = visible
    chart.category_axis.format.line.color.rgb = GREY
    # Without this PowerPoint leaves out names when labels get tight.
    cat = chart.category_axis._element
    skip = parse_xml(f'<c:tickLblSkip {nsdecls("c")} val="1"/>')
    after = cat.find(qn("c:noMultiLvlLbl"))
    cat.append(skip) if after is None else after.addprevious(skip)


def _paint(series, color, as_line=False):
    if as_line:
        series.smooth = False
        series.format.line.color.rgb, series.format.line.width = color, Pt(2)
        series.marker.format.fill.solid()
        series.marker.format.fill.fore_color.rgb = color
        series.marker.format.line.color.rgb = color
        series.marker.size = 5
    else:
        series.format.fill.solid()
        series.format.fill.fore_color.rgb = color


def _move_to_line(chart, index: int, color):
    """Turn one column series into a line on the same axes (python-pptx has no combo charts)."""
    plot = chart._chartSpace.find(".//" + qn("c:plotArea"))
    columns = plot.find(qn("c:barChart"))
    ser = columns.findall(qn("c:ser"))[index]
    columns.remove(ser)
    for el in ser.findall(qn("c:invertIfNegative")):  # not allowed in a line series
        ser.remove(el)
    line = parse_xml(f'<c:lineChart {nsdecls("c")}><c:grouping val="standard"/><c:varyColors val="0"/></c:lineChart>')
    line.append(ser)
    line.append(parse_xml(f'<c:marker {nsdecls("c")} val="1"/>'))
    for ax in columns.findall(qn("c:axId")):
        line.append(parse_xml(f'<c:axId {nsdecls("c")} val="{ax.get("val")}"/>'))
    columns.addnext(line)
    _paint(chart.plots[1].series[0], color, as_line=True)


def _growth_column(slide, growth: List[Growth], x, y, h, title="YoY"):
    """YoY % (or share of target) beside each bar, lined up with the plot area set in _fix_plot_area."""
    text(slide, x, y - 0.17, 0.55, 0.16, title, 7, GREY, align=2)
    step = h / max(1, len(growth))
    for i, g in enumerate(growth):
        text(slide, x, y + i * step, 0.55, step, g.label or "–", 8, _tone(g.status), True, 2)


def _fix_plot_area(chart, x, y, w, h):
    """Pin the inner plot area (fractions of the chart frame) so text beside it stays aligned."""
    plot = chart._chartSpace.find(".//" + qn("c:plotArea"))
    old = plot.find(qn("c:layout"))
    if old is not None:
        plot.remove(old)
    parts = "".join(f'<c:{k} val="{v:.4f}"/>' for k, v in (("x", x), ("y", y), ("w", w), ("h", h)))
    plot.insert(0, parse_xml(
        f'<c:layout {nsdecls("c")}><c:manualLayout><c:layoutTarget val="inner"/>'
        f'<c:xMode val="edge"/><c:yMode val="edge"/>{parts}</c:manualLayout></c:layout>'))


def _colors(tile: ChartTile):
    return [_rgb(c.lstrip("#")) for c in tile.colors if re.fullmatch(r"#[0-9A-Fa-f]{6}", c)] or DONUT


def _donut(slide, tile: ChartTile, x, y, w, h):
    colors = _colors(tile)
    pie = tile.style == "pie"
    values = [v or 0 for v in tile.series[0].values]
    total = sum(values)
    data = CategoryChartData()
    data.categories = tile.categories
    data.add_series(tile.series[0].name, values)
    size = min(h - 0.4, w * 0.44)
    chart = slide.shapes.add_chart(T.PIE if pie else T.DOUGHNUT, I(x + 0.08), I(y + 0.36), I(size), I(size), data).chart
    chart.has_title = chart.has_legend = False
    hole = chart.plots[0]._element.find(qn("c:holeSize"))
    if hole is not None:
        hole.set("val", "58")
    for i in range(len(values)):
        fill = chart.plots[0].series[0].points[i].format.fill
        fill.solid()
        fill.fore_color.rgb = colors[i % len(colors)]
    if not pie:
        text(slide, x + 0.08, y + 0.36, size, size, _compact(total), 11, DARK, True, 2)
    left, step = x + size + 0.2, min(0.42, (h - 0.42) / max(1, len(values)))
    width = x + w - left - 0.1
    top = y + 0.36 + max(0, (h - 0.42 - step * len(values)) / 2)
    for i, (name, value) in enumerate(zip(tile.categories, values)):
        yy = top + i * step
        rect(slide, left, yy + step / 2 - 0.06, 0.12, 0.12, colors[i % len(colors)])
        text(slide, left + 0.18, yy, width - 0.75, step / 2, _short(name, width - 0.75, 8), 8)
        text(slide, left + 0.18, yy + step / 2 - 0.02, width - 0.75, step / 2,
             f"{value / total:.1%} | {_compact(value)}" if total else "", 7, GREY)
        growth = tile.growth[i] if i < len(tile.growth) else Growth()
        text(slide, left + width - 0.6, yy, 0.55, step, growth.label, 8, _tone(growth.status), True, 3)


def _heatmap(slide, tile: ChartTile, x, y, w, h):
    """A native table: one row per member of the first dimension, darker cells are higher."""
    rows, cols = len(tile.cells), len(tile.categories)
    name_width = min(1.5, w * 0.28)
    top, height = y + 0.5, h - 0.58
    shape = slide.shapes.add_table(rows + 1, cols + 1, I(x + 0.1), I(top), I(w - 0.2), I(height))
    table = shape.table
    table.first_row = table.horz_banding = False
    cell_width = (w - 0.2 - name_width) / cols
    table.columns[0].width = I(name_width)
    for c in range(cols):
        table.columns[c + 1].width = I(cell_width)
    for row in table.rows:
        row.height = I(height / (rows + 1))

    def put(r, c, value, ink, fill, align, bold=False):
        cell = table.cell(r, c)
        cell.margin_left = cell.margin_right = I(0.03)
        cell.margin_top = cell.margin_bottom = 0
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        cell.fill.solid()
        cell.fill.fore_color.rgb = fill
        paragraph = cell.text_frame.paragraphs[0]
        paragraph.alignment = align
        run = paragraph.add_run()
        run.text = value or "\u00a0"  # an empty cell would take the height of 18 pt text
        run.font.size, run.font.name, run.font.bold, run.font.color.rgb = Pt(7.5), "Arial", bold, ink

    put(0, 0, "", GREY, WHITE, PP_ALIGN.LEFT)
    for c, name in enumerate(tile.categories):
        put(0, c + 1, " ".join(textwrap.wrap(name, max(4, int(cell_width * 14)), max_lines=2, placeholder="…")), GREY, WHITE, PP_ALIGN.CENTER)
    for r, cells in enumerate(tile.cells):
        put(r + 1, 0, _short(tile.series[r].name if r < len(tile.series) else "", name_width - 0.06, 8), DARK, WHITE, PP_ALIGN.LEFT)
        for c, cell in enumerate((cells + [Cell()] * cols)[:cols]):
            put(r + 1, c + 1, cell.text, _rgb(cell.ink[1:]), _rgb(cell.color[1:]), PP_ALIGN.CENTER, True)


def _scatter(slide, tile: ChartTile, x, y, w, h):
    """Each category as a named point: first measure to the right, second one up."""
    first, second = tile.series[:2]
    points = [(n, a, b) for n, a, b in zip(tile.categories, first.values, second.values) if a is not None and b is not None]
    data = XyChartData()
    ser = data.add_series(second.name)
    for _, a, b in points:
        ser.add_data_point(a, b)
    chart = slide.shapes.add_chart(T.XY_SCATTER, I(x + 0.05), I(y + 0.32), I(w - 0.1), I(h - 0.36), data).chart
    chart.has_title = chart.has_legend = False
    chart.font.size, chart.font.name, chart.font.color.rgb = Pt(8), "Arial", GREY
    for axis, s in ((chart.category_axis, first), (chart.value_axis, second)):
        axis.has_title = True
        axis.axis_title.text_frame.text = s.name
        axis.axis_title.text_frame.paragraphs[0].runs[0].font.size = Pt(8)
        axis.tick_labels.number_format, axis.tick_labels.number_format_is_linked = _number_format([s]), False
        axis.has_major_gridlines = True
        axis.major_gridlines.format.line.color.rgb = LINE
        axis.format.line.fill.background()
    drawn = chart.plots[0].series[0]
    drawn.format.line.fill.background()
    drawn.marker.style, drawn.marker.size = XL_MARKER_STYLE.CIRCLE, 9
    drawn.marker.format.fill.solid()
    drawn.marker.format.fill.fore_color.rgb = _rgb(tile.color[1:])
    named = []
    spans = [max(p[k] for p in points) - min(p[k] for p in points) or 1 for k in (1, 2)]
    for i, (name, a, b) in enumerate(points):
        if any(abs(a - x0) < spans[0] * 0.24 and abs(b - y0) < spans[1] * 0.3 for x0, y0 in named):
            continue  # names would lie on top of each other
        named.append((a, b))
        label = drawn.points[i].data_label
        label.position = POS.ABOVE
        label.text_frame.text = _short(name, 1.3, 8)
        run = label.text_frame.paragraphs[0].runs[0]
        run.font.size, run.font.color.rgb = Pt(7.5), DARK


def _bridge_parts(tile: ChartTile) -> List[Series]:
    """Floating bars as stacked columns: an invisible base below the visible part. Works across zero as well."""
    base, above, below = [], [], []
    for a, b in zip(tile.series[0].values, tile.series[1].values):
        low, high = sorted((a or 0, b or 0))
        base.append(low if low > 0 else high if high < 0 else 0)
        above.append(high - max(low, 0) if high > 0 else 0)
        below.append(low - min(high, 0) if low < 0 else 0)
    return [Series(name="Base", values=base), Series(name="Value", values=above), Series(name="Below zero", values=below)]


def _compact(v: float) -> str:
    for limit, unit in ((1e6, " M"), (1e3, " K")):
        if abs(v) >= limit:
            return f"{v / limit:.2f}{unit}" if limit == 1e6 else f"{v / limit:.1f}{unit}"
    return f"{v:,.0f}"


def _chart(slide, tile: ChartTile, x, y, w, h):
    rect(slide, x, y, w, h, border=LINE)
    # The note of these charts goes under the title, as on screen, so the title keeps the full width.
    under = tile.kind in ("donut", "heatmap", "waterfall") and bool(tile.note)
    note_width = 0 if under else min(w * 0.45, len(tile.note) * 0.06 + 0.08)
    text(slide, x + 0.12, y + 0.06, w - note_width - 0.5, 0.26, _short(tile.title, w - note_width - 0.5, 10.5), 10.5, DARK, True)
    if under:
        text(slide, x + 0.12, y + 0.28, w - 0.24, 0.2, tile.note, 7.5, GREY, align=2)
    else:
        text(slide, x + w - note_width - 0.1, y + 0.06, note_width, 0.26, _short(tile.note, note_width, 7.5), 7.5, GREY, align=3)
    points = [v for s in tile.series for v in s.values if v is not None]
    if tile.kind == "empty" or not tile.categories or not points:
        text(slide, x + 0.2, y + 0.4, w - 0.4, h - 0.5, tile.message or "No data for the selected filters", 9, GREY, align=2)
        return
    if tile.kind == "donut":
        return _donut(slide, tile, x, y, w, h)
    if tile.kind == "heatmap" and tile.cells:
        return _heatmap(slide, tile, x, y, w, h)
    if tile.kind == "scatter" and len(tile.series) > 1:
        return _scatter(slide, tile, x, y, w, h)
    bridge = tile.kind == "waterfall" and len(tile.series) > 1
    if bridge:
        tile = tile.model_copy(update={"series": _bridge_parts(tile)})
    ranked = tile.kind in ("ranked", "bullet")
    stacked = bridge or tile.kind == "stacked" or tile.style == "stack"

    series = [s.model_copy(update={"values": (s.values + [None] * len(tile.categories))[: len(tile.categories)]}) for s in tile.series]
    line_all = tile.kind == "trend" and tile.style == "line"
    prior_line = len(series) > 1 and ((tile.kind == "combo" and tile.style not in ("side", "stack")) or (tile.kind == "trend" and tile.style == "column_line"))
    if tile.kind == "columns" or (tile.kind == "trend" and tile.style == "column"):
        series = series[::-1]  # prior year first, as in the template
    data = CategoryChartData()
    if ranked:  # one line each: two-line names do not fit beside thin bars
        labels = [textwrap.shorten(c, 34, placeholder="…") for c in tile.categories]
    else:
        chars = max(9, int(w * 15 / len(tile.categories)))
        labels = ["\n".join(textwrap.wrap(c, chars, max_lines=2, placeholder="…")) or c for c in tile.categories]
    if tile.kind in ("columns", "waterfall") and any(g.label for g in tile.growth):
        labels = [f"{c}\n{g.label}" for c, g in zip(labels, tile.growth)]
    data.categories = labels
    for s in series:
        data.add_series(s.name, s.values)
    kind = T.LINE_MARKERS if line_all else T.BAR_CLUSTERED if ranked else T.AREA_STACKED if tile.kind == "stacked" and tile.style == "line" else T.COLUMN_STACKED if stacked else T.COLUMN_CLUSTERED
    ranked_growth = ranked and any(g.label for g in tile.growth)
    cx, cy, cw, ch = x + 0.05, y + 0.32, w - 0.1 - (0.6 if ranked_growth else 0), h - 0.36
    if under:
        cy, ch = cy + 0.14, ch - 0.14
    chart = slide.shapes.add_chart(kind, I(cx), I(cy), I(cw), I(ch), data).chart
    chart.font.size, chart.font.name, chart.font.color.rgb = Pt(8), "Arial", GREY
    chart.has_title, chart.has_legend = False, len(series) > 1 and not bridge
    if chart.has_legend:
        chart.legend.position = LP.BOTTOM if ranked else LP.TOP
        chart.legend.include_in_layout = False
    if ranked and max(map(len, labels)) > 18:
        chart.category_axis.tick_labels.font.size = Pt(6.5)
    fmt = _number_format(series)
    _plain_axis(chart, fmt, visible=not ranked)
    if not line_all and min(points) >= 0:
        chart.value_axis.minimum_scale = max(0, tile.axis_min)  # PowerPoint starts bars of similar size near their value
    chart.category_axis.tick_label_position = TICK.LOW  # below the plot, also with negative values

    colors = {s.name: c for s, c in zip(tile.series, (_rgb(tile.color[1:]), LIGHT, NAVY, ORANGE))}
    if line_all and len(tile.series) > 1:
        colors[tile.series[1].name] = SLATE
    if tile.kind == "bullet" and len(tile.series) > 1:
        colors[tile.series[1].name] = NAVY
    if tile.kind == "stacked":
        colors = {s.name: _colors(tile)[i % len(_colors(tile))] for i, s in enumerate(tile.series)}
    if tile.kind == "combo" and len(tile.series) > 1:
        colors[tile.series[1].name] = ORANGE
    for s in chart.plots[0].series:
        _paint(s, colors.get(s.name, BLUE), as_line=line_all)
    if bridge:
        invisible, *visible = chart.plots[0].series
        invisible.format.fill.background()
        for s in visible:
            for i in range(len(tile.categories)):
                fill = s.points[i].format.fill
                fill.solid()
                fill.fore_color.rgb = _colors(tile)[i % len(_colors(tile))]
    if not line_all and kind != T.AREA_STACKED:
        chart.plots[0].gap_width, chart.plots[0].overlap = 55, 100 if stacked else 0
    if ranked:
        chart.category_axis.reverse_order = True
        for s in chart.plots[0].series:
            labels_ = s.data_labels
            labels_.show_value, labels_.position = True, POS.OUTSIDE_END
            labels_.number_format, labels_.number_format_is_linked = fmt.replace('0,"K"', '0.0,"K"'), False
            labels_.font.size = Pt(7)
        top, height = 0.05 if ranked_growth else 0.02, 0.80
        name_width = min(0.36, 1.35 / cw)
        _fix_plot_area(chart, name_width, top, 0.98 - name_width, height)
        if ranked_growth:
            _growth_column(slide, tile.growth[: len(tile.categories)], x + w - 0.62, cy + top * ch, height * ch, "" if tile.kind == "bullet" else "YoY")
    if prior_line:
        _move_to_line(chart, 1, ORANGE if tile.kind == "combo" else SLATE)


def _grid(count: int, primary: int) -> List[List[float]]:
    """Relative chart widths per row, as on screen: row 1 for the primary charts, then rows of up to three."""
    primary = min(primary, count)
    rows = [[1.0] * primary] if primary else []
    rest = count - primary
    per_row = 2 if rest == 4 else 3
    while rest > 0:
        rows.append([1.0] * min(per_row, rest))
        rest -= per_row
    return rows


def render_view(view: DashboardView) -> bytes:
    prs = Presentation()
    prs.slide_width, prs.slide_height = I(13.333), I(7.5)
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    rect(slide, 0, 0, 13.333, 7.5, BG)

    rect(slide, 0, 0, 13.333, 0.62, NAVY)
    head = 0.34 if view.subtitle else 0.62
    text(slide, 0.2, 0.03 if view.subtitle else 0, 8.6, head, _short(view.title, 8.6, 15), 15, WHITE, True)
    if view.subtitle:
        text(slide, 0.2, 0.35, 8.6, 0.2, _short(view.subtitle, 8.6, 9), 9, PALE)
    right = "  |  ".join(filter(None, [f"All values in {view.currency}" if view.currency else "", f"{datetime.now():%d %b %Y}"]))
    text(slide, 9.0, 0, 4.15, 0.62, right, 9, PALE, align=3)

    y = 0.72
    if view.filters:
        per_row = min(6, max(4, len(view.filters)))
        fw = 12.99 / min(per_row, len(view.filters))
        for i, f in enumerate(view.filters):
            fx, fy = 0.17 + (i % per_row) * fw, y + (i // per_row) * 0.35
            rect(slide, fx, fy, fw - 0.1, 0.28, border=LINE)
            text(slide, fx + 0.08, fy, fw - 0.3, 0.28, _short(f"{f.label}: {f.value}", fw - 0.3, 8), 8, DARK, f.highlighted)
        y += -(-len(view.filters) // per_row) * 0.35 + 0.02

    if view.kpis:
        kw = 12.99 / len(view.kpis)
        for i, k in enumerate(view.kpis):
            x = 0.17 + i * kw
            rect(slide, x, y, kw - 0.1, 0.95, border=LINE)
            rect(slide, x, y, kw - 0.1, 0.045, BLUE)
            text(slide, x + 0.13, y + 0.08, kw - 0.3, 0.22, _short(k.title, kw - 0.3), 9, GREY, True)
            text(slide, x + 0.13, y + 0.32, kw - 0.7, 0.36, k.value, 20 if len(k.value) < 9 else 15, DARK, True)
            size = 20 if len(k.value) < 9 else 15
            beside = 0.21 + len(k.value) * size * 0.0078  # growth directly after the value
            text(slide, x + beside, y + 0.36, 0.8, 0.3, k.growth, 9.5, _tone(k.status), True)
            if k.unit != view.currency:
                text(slide, x + kw - 0.7, y + 0.69, 0.48, 0.2, k.unit, 8, GREY, align=3)
            text(slide, x + 0.13, y + 0.69, kw - 1, 0.2, _short(k.prior, kw - 1, 8), 8, GREY)
        y += 1.05

    bottom = 6.78 if view.insight else 7.12
    rows = _grid(len(view.charts), view.primary_count)
    tiles = iter(view.charts)
    if rows:
        height = (bottom - y - 0.1 * (len(rows) - 1)) / len(rows)
        for widths in rows:
            unit, x = (12.89 - 0.1 * (len(widths) - 1)) / sum(widths), 0.17
            for w in widths:
                _chart(slide, next(tiles), x, y, w * unit, height)
                x += w * unit + 0.1
            y += height + 0.1

    if view.insight:
        rect(slide, 0.17, 6.86, 12.89, 0.28, border=LINE)
        rect(slide, 0.17, 6.86, 0.05, 0.28, BLUE)
        text(slide, 0.3, 6.86, 1.0, 0.28, "KEY INSIGHT", 7.5, BLUE, True)
        text(slide, 1.25, 6.86, 11.7, 0.28, _short(view.insight, 11.7, 9), 9, DARK)
    text(slide, 0.2, 7.22, 8, 0.2, view.data_label, 8, GREY)
    text(slide, 10, 7.22, 3.05, 0.2, "YASH Technologies", 8, GREY, align=3)

    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()
