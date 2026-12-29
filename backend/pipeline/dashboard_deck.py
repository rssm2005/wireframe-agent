"""Draws the dashboard currently on screen as one slide with native, editable charts.

The browser sends the figures it already shows, so slide and screen always agree.
"""
import io
from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE as T, XL_LABEL_POSITION as POS, XL_LEGEND_POSITION as LP
from pptx.oxml import parse_xml
from pptx.oxml.ns import nsdecls, qn
from pptx.util import Inches as I, Pt

from pipeline.pptx_render import (
    BG, BLUE, DARK, GREEN, GREY, LIGHT, LINE, NAVY, ORANGE, PALE, RED, WHITE, badge, rect, text,
)

DONUT = [DARK, BLUE, LIGHT, NAVY, RGBColor.from_string("5B9BD5"), RGBColor.from_string("B8D9F5")]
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


class ChartTile(BaseModel):
    title: str = Text
    note: str = Text
    kind: Literal["trend", "ranked", "columns", "donut", "combo", "empty"]
    style: Literal["line", "column", "column_line"] = "column"
    message: str = Text
    categories: List[str] = Field(default_factory=list, max_length=200)
    series: List[Series] = Field(default_factory=list, max_length=4)
    growth: List[Growth] = Field(default_factory=list, max_length=200)


class DashboardView(BaseModel):
    title: str = Text
    model: str = Text
    currency: str = Text
    tabs: List[str] = Field(default_factory=list, max_length=12)
    active_tab: int = 0
    filters: List[FilterChip] = Field(default_factory=list, max_length=18)
    kpis: List[KpiTile] = Field(default_factory=list, max_length=7)
    charts: List[ChartTile] = Field(default_factory=list, max_length=5)
    notes: List[str] = Field(default_factory=list, max_length=5)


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


def _growth_column(slide, growth: List[Growth], x, y, h):
    """YoY % beside each bar, lined up with the plot area set in _fix_plot_area."""
    text(slide, x, y - 0.17, 0.55, 0.16, "YoY", 7, GREY, align=2)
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


def _donut(slide, tile: ChartTile, x, y, w, h):
    values = [v or 0 for v in tile.series[0].values]
    total = sum(values)
    data = CategoryChartData()
    data.categories = tile.categories
    data.add_series(tile.series[0].name, values)
    size = min(h - 0.4, w * 0.44)
    chart = slide.shapes.add_chart(T.DOUGHNUT, I(x + 0.08), I(y + 0.36), I(size), I(size), data).chart
    chart.has_title = chart.has_legend = False
    hole = chart.plots[0]._element.find(qn("c:holeSize"))
    if hole is not None:
        hole.set("val", "58")
    for i in range(len(values)):
        fill = chart.plots[0].series[0].points[i].format.fill
        fill.solid()
        fill.fore_color.rgb = DONUT[i % len(DONUT)]
    text(slide, x + 0.08, y + 0.36, size, size, _compact(total), 11, DARK, True, 2)
    left, step = x + size + 0.2, min(0.42, (h - 0.42) / max(1, len(values)))
    width = x + w - left - 0.1
    top = y + 0.36 + max(0, (h - 0.42 - step * len(values)) / 2)
    for i, (name, value) in enumerate(zip(tile.categories, values)):
        yy = top + i * step
        rect(slide, left, yy + step / 2 - 0.06, 0.12, 0.12, DONUT[i % len(DONUT)])
        text(slide, left + 0.18, yy, width - 0.75, step / 2, _short(name, width - 0.75, 8), 8)
        text(slide, left + 0.18, yy + step / 2 - 0.02, width - 0.75, step / 2,
             f"{value / total:.1%} | {_compact(value)}" if total else "", 7, GREY)
        growth = tile.growth[i] if i < len(tile.growth) else Growth()
        text(slide, left + width - 0.6, yy, 0.55, step, growth.label, 8, _tone(growth.status), True, 3)


def _compact(v: float) -> str:
    for limit, unit in ((1e6, " M"), (1e3, " K")):
        if abs(v) >= limit:
            return f"{v / limit:.2f}{unit}" if limit == 1e6 else f"{v / limit:.1f}{unit}"
    return f"{v:,.0f}"


def _chart(slide, tile: ChartTile, x, y, w, h, number):
    rect(slide, x, y, w, h, border=LINE)
    note_width = min(w * 0.45, len(tile.note) * 0.06 + 0.08)
    text(slide, x + 0.12, y + 0.06, w - note_width - 0.5, 0.26, _short(tile.title, w - note_width - 0.5, 10.5), 10.5, DARK, True)
    text(slide, x + w - note_width - (0.4 if number else 0.1), y + 0.06, note_width, 0.26, _short(tile.note, note_width, 7.5), 7.5, GREY, align=3)
    if number:
        badge(slide, x + w - 0.33, y + 0.07, number)
    points = [v for s in tile.series for v in s.values if v is not None]
    if tile.kind == "empty" or not tile.categories or not points:
        text(slide, x + 0.2, y + 0.4, w - 0.4, h - 0.5, tile.message or "No data for the selected filters", 9, GREY, align=2)
        return
    if tile.kind == "donut":
        return _donut(slide, tile, x, y, w, h)

    series = [s.model_copy(update={"values": (s.values + [None] * len(tile.categories))[: len(tile.categories)]}) for s in tile.series]
    line_all = tile.kind == "trend" and tile.style == "line"
    prior_line = len(series) > 1 and (tile.kind == "combo" or (tile.kind == "trend" and tile.style == "column_line"))
    if tile.kind == "columns" or (tile.kind == "trend" and tile.style == "column"):
        series = series[::-1]  # prior year first, as in the template
    data = CategoryChartData()
    labels = [_short(c, 1.3 if tile.kind == "ranked" else 1.1, 8) for c in tile.categories]
    if tile.kind == "columns" and any(g.label for g in tile.growth):
        labels = [f"{c}\n{g.label}" for c, g in zip(labels, tile.growth)]
    data.categories = labels
    for s in series:
        data.add_series(s.name, s.values)
    kind = T.LINE_MARKERS if line_all else T.BAR_CLUSTERED if tile.kind == "ranked" else T.COLUMN_CLUSTERED
    ranked_growth = tile.kind == "ranked" and any(g.label for g in tile.growth)
    cx, cy, cw, ch = x + 0.05, y + 0.32, w - 0.1 - (0.6 if ranked_growth else 0), h - 0.36
    chart = slide.shapes.add_chart(kind, I(cx), I(cy), I(cw), I(ch), data).chart
    chart.font.size, chart.font.name, chart.font.color.rgb = Pt(8), "Arial", GREY
    chart.has_title, chart.has_legend = False, len(series) > 1
    if chart.has_legend:
        chart.legend.position = LP.BOTTOM if tile.kind == "ranked" else LP.TOP
        chart.legend.include_in_layout = False
    fmt = _number_format(series)
    _plain_axis(chart, fmt, visible=tile.kind != "ranked")

    colors = {s.name: c for s, c in zip(tile.series, (BLUE, LIGHT, NAVY, ORANGE))}
    if line_all and len(tile.series) > 1:
        colors[tile.series[1].name] = NAVY
    for s in chart.plots[0].series:
        _paint(s, colors.get(s.name, BLUE), as_line=line_all)
    if not line_all:
        chart.plots[0].gap_width, chart.plots[0].overlap = 55, 0
    if tile.kind == "ranked":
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
            _growth_column(slide, tile.growth[: len(tile.categories)], x + w - 0.62, cy + top * ch, height * ch)
    if prior_line:
        _move_to_line(chart, 1, ORANGE if tile.kind == "combo" else NAVY)


def render_view(view: DashboardView) -> bytes:
    prs = Presentation()
    prs.slide_width, prs.slide_height = I(13.333), I(7.5)
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    rect(slide, 0, 0, 13.333, 7.5, BG)

    rect(slide, 0, 0, 13.333, 0.42, NAVY)
    text(slide, 0.2, 0, 2.2, 0.42, "SAP Analytics Cloud", 13, WHITE, True)
    text(slide, 2.45, 0, 7, 0.42, _short(view.title, 7, 11), 11, PALE)
    text(slide, 9.5, 0, 3.65, 0.42, "  |  ".join(filter(None, ["Wireframe", "S/4HANA CDS", view.currency])), 9, PALE, align=3)

    tabs = view.tabs or [view.title]
    rect(slide, 0, 0.42, 13.333, 0.36)
    tab_width = min(3.2, 10.6 / len(tabs))
    for i, name in enumerate(tabs):
        on = i == view.active_tab
        text(slide, 0.2 + i * tab_width, 0.44, tab_width - 0.1, 0.3, _short(name, tab_width - 0.1), 9, DARK if on else GREY, on, 2)
        if on:
            rect(slide, 0.2 + i * tab_width, 0.74, tab_width - 0.1, 0.04, BLUE)
    text(slide, 10.9, 0.44, 2.25, 0.3, f"Updated {datetime.now():%d %b %Y, %H:%M}", 8, GREY, align=3)

    rows = 2 if len(view.filters) > 9 else 1
    band = 0.42 if rows == 1 else 0.74
    rect(slide, 0, 0.78, 13.333, band, PALE)
    if view.filters:
        badge(slide, 0.08, 0.78 + band / 2 - 0.125, 1)
        per_row = max(6, -(-len(view.filters) // rows))
        fw = 12.75 / per_row
        for i, f in enumerate(view.filters):
            fx, fy = 0.42 + (i % per_row) * fw, 0.85 + (i // per_row) * 0.33
            box = rect(slide, fx, fy, fw - 0.08, 0.28, border=BLUE if f.highlighted else LIGHT, shape=5)
            if f.highlighted:
                box.line.width = Pt(1.5)
            text(slide, fx + 0.08, fy, fw - 0.35, 0.28, _short(f"{f.label}: {f.value}", fw - 0.35, 8), 8, DARK, f.highlighted)
            text(slide, fx + fw - 0.24, fy, 0.12, 0.28, "v", 8, DARK)

    y = 0.78 + band + 0.1
    if view.kpis:
        kw = 12.99 / len(view.kpis)
        for i, k in enumerate(view.kpis):
            x = 0.17 + i * kw
            rect(slide, x, y, kw - 0.1, 0.95, border=LINE)
            rect(slide, x, y, 0.06, 0.95, BLUE)
            text(slide, x + 0.15, y + 0.04, kw - 0.3, 0.24, _short(k.title, kw - 0.3), 9, NAVY, True)
            text(slide, x + 0.15, y + 0.3, kw - 0.75, 0.36, k.value, 20 if len(k.value) < 9 else 15, DARK, True)
            text(slide, x + kw - 0.7, y + 0.34, 0.5, 0.3, k.unit, 8, GREY, align=3)
            text(slide, x + 0.15, y + 0.69, kw - 1, 0.2, _short(k.prior, kw - 1, 8), 8, GREY)
            text(slide, x + kw - 0.95, y + 0.69, 0.75, 0.2, k.growth, 9.5, _tone(k.status), True, 3)
        badge(slide, 0.05, y - 0.1, 4)
        y += 1.05

    bottom = 6.9
    if view.charts:
        first, second = view.charts[:2], view.charts[2:]
        top_h = (bottom - y - 0.1) * (0.54 if second else 1)
        widths = [8.0, 4.89] if len(first) == 2 else [12.99]
        x = 0.17
        for i, (tile, w) in enumerate(zip(first, widths)):
            _chart(slide, tile, x, y, w, top_h, 2 if i == 0 else None)
            x += w + 0.1
        if second:
            w = (12.99 - 0.1 * (len(second) - 1)) / len(second)
            for i, tile in enumerate(second):
                _chart(slide, tile, 0.17 + i * (w + 0.1), y + top_h + 0.1, w, bottom - y - top_h - 0.1, 3 if i == 0 else None)

    rect(slide, 0, 6.95, 13.333, 0.29)
    x, share = 0.2, 12.9 / max(1, sum(len(n) + 7 for n in view.notes))
    for i, note in enumerate(view.notes):
        nw = share * (len(note) + 7)
        badge(slide, x, 6.995, i + 1, 0.2)
        text(slide, x + 0.26, 6.95, nw - 0.3, 0.29, _short(note, nw - 0.3, 7.5), 7.5)
        x += nw
    text(slide, 0.2, 7.26, 8, 0.2, "Illustrative sample data - not actual business figures", 8, GREY)
    text(slide, 10, 7.26, 3.15, 0.2, f"YASH Technologies  |  {view.active_tab + 1}", 8, GREY, align=3)

    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()
