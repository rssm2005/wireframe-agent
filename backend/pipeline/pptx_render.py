"""Blueprint -> dashboard slides in SAP blue style with native, editable charts."""
import io, random
from datetime import datetime
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.oxml.ns import qn
from pptx.enum.chart import XL_CHART_TYPE as T, XL_LEGEND_POSITION as LP
from pptx.util import Inches as I, Pt

H = RGBColor.from_string
NAVY, BLUE, DARK, LIGHT, WHITE = H("354A5F"), H("0A6ED1"), H("0854A0"), H("91C8F6"), H("FFFFFF")
BG, PALE, LINE, GREY = H("F5F6F7"), H("EBF5FE"), H("D9D9D9"), H("6A6D70")
GREEN, RED, ORANGE = H("107E3E"), H("BB0000"), H("E9730C")
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov".split()

def rect(s, x, y, w, h, fill=WHITE, border=None, shape=1):
    b = s.shapes.add_shape(shape, I(x), I(y), I(w), I(h))
    b.shadow.inherit = False
    b.fill.solid(); b.fill.fore_color.rgb = fill
    if border is None: b.line.fill.background()
    else: b.line.color.rgb, b.line.width = border, Pt(.75)
    style = b._element.find(qn('p:style'))
    if style is not None: b._element.remove(style)
    return b

def text(s, x, y, w, h, value, size=9, color=NAVY, bold=False, align=1):
    tf = s.shapes.add_textbox(I(x), I(y), I(w), I(h)).text_frame
    tf.word_wrap, tf.vertical_anchor = True, 3
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    p = tf.paragraphs[0]; p.text, p.alignment = str(value), align
    p.font.size, p.font.bold, p.font.color.rgb, p.font.name = Pt(size), bold, color, "Arial"

def badge(s, x, y, n, size=.25):
    b = rect(s, x, y, size, size, ORANGE, shape=9)
    b.text_frame.margin_left = b.text_frame.margin_right = 0
    p = b.text_frame.paragraphs[0]; p.text, p.alignment = str(n), 2
    p.font.size, p.font.bold, p.font.color.rgb = Pt(8), True, WHITE

def get(row, name):
    return next((v for k, v in row.items() if k.upper() == name.upper()), None)

def num(v):
    s = str(v).strip().replace(",", "")
    try: return -float(s[:-1]) if s.endswith("-") else float(s)
    except ValueError: return None

def mixed(rows, field):
    return bool(field) and len({get(r, field) for r in rows} - {None, ""}) > 1

def agg(values, how):
    return sum(values) / (len(values) if how == "AVG" else 1) if values else 0

def fmt(v):
    for d, u in ((1e9, " B"), (1e6, " M"), (1e3, " K")):
        if abs(v) >= d: return f"{v / d:.2f}{u}"
    return f"{v:,.1f}".removesuffix(".0")

def demo_data(bp, time):
    """Invented current and prior year rows for a presentation wireframe."""
    rnd = random.Random(bp["page"]["cdsView"])
    widgets = bp["widgets"]
    dims = {d for w in widgets for d in w.get("dimensions", [])} - time
    labels = {f["dimension"]: f["label"] for f in bp["page"]["filters"]}
    measures = {w["measure"]: w["aggregation"] for w in widgets}
    scale = {m: rnd.uniform(25, 34) if a == "AVG" else rnd.uniform(4e4, 9e4) for m, a in measures.items()}
    cy, py = [], []
    for i, month in enumerate(MONTHS):
        for j in range(24):
            row = {t: month for t in time}
            row.update({d: f"{labels.get(d, d)[:14]} {min(int(rnd.expovariate(.7)), 4) + 1}" for d in dims})
            row.update({m: v * rnd.uniform(.7, 1.3) for m, v in scale.items()})
            cy.append(row)
            py.append({**row, **{m: row[m] * rnd.uniform(.72, 1.04) for m in measures}})
    return cy, py

def group(rows, w, time, cats=None):
    cells = {}
    for r in rows:
        v = num(get(r, w["measure"]))
        if v is None: continue
        keys = [str(get(r, d) or "(blank)") for d in w["dimensions"]]
        cells.setdefault((keys[0], keys[1] if len(keys) > 1 else ""), []).append(v)
    cells = {k: agg(v, w["aggregation"]) for k, v in cells.items()}
    if cats is None:
        cats = list(dict.fromkeys(k[0] for k in cells))
        if w["dimensions"][0] in time:
            cats.sort(key=lambda c: (MONTHS.index(c) if c in MONTHS else 99, c))
        else:
            cats = sorted(cats, key=lambda c: -sum(v for k, v in cells.items() if k[0] == c))[:6]
    return cats, list(dict.fromkeys(k[1] for k in cells))[:5], cells

def chart(s, w, rows, prior, units, time, x, y, cx, cy, n):
    rect(s, x, y, cx, cy, border=LINE)
    text(s, x + .12, y + .06, cx - .55, .26, w["title"], 11, DARK, True)
    badge(s, x + cx - .33, y + .07, n)
    cats, names, cells = group(rows, w, time)
    if not cats or mixed(rows, units.get(w["measure"])):
        text(s, x, y + .4, cx, cy - .5, "Mixed currencies or units" if cats else "No sample data", 10, GREY, align=2)
        return
    kind = w["type"]
    if kind == "donut" and min(cells.values()) < 0: kind = "bar"
    data = CategoryChartData(); data.categories = [c[:20] for c in cats]
    compare = bool(prior) and kind in ("line", "column", "bar")
    if compare:
        data.add_series("Current year", [cells.get((c, "")) for c in cats])
        old = group(prior, w, time, cats)[2]
        data.add_series("Prior year", [old.get((c, "")) for c in cats])
    else:
        for name in names: data.add_series(name or w["title"], [cells.get((c, name)) for c in cats])
    types = {"line": T.LINE, "bar": T.BAR_CLUSTERED, "column": T.COLUMN_CLUSTERED, "donut": T.DOUGHNUT, "stacked_bar": T.BAR_STACKED}
    ch = s.shapes.add_chart(types[kind], I(x + .05), I(y + .34), I(cx - .1), I(cy - .38), data).chart
    ch.font.size, ch.font.name, ch.font.color.rgb = Pt(8), "Arial", GREY
    ch.has_title = False
    ch.has_legend = compare or kind in ("donut", "stacked_bar")
    if ch.has_legend:
        ch.legend.position = LP.RIGHT if kind == "donut" else LP.TOP
        ch.legend.include_in_layout = False
    colors = [BLUE, LIGHT, DARK, NAVY, ORANGE, GREY]
    if kind == "donut":
        plot = ch.plots[0]
        for i in range(len(cats)):
            f = plot.series[0].points[i].format.fill; f.solid(); f.fore_color.rgb = colors[i % 6]
        plot.has_data_labels = True
        plot.data_labels.number_format, plot.data_labels.number_format_is_linked = '0%', False
        plot.data_labels.show_percentage, plot.data_labels.show_value = True, False
        plot.data_labels.font.color.rgb = WHITE
        ch.plots[0]._element.find(qn('c:holeSize')).set('val', '64') if ch.plots[0]._element.find(qn('c:holeSize')) is not None else None
        return
    top = max(abs(v) for v in cells.values())
    axis = ch.value_axis
    axis.tick_labels.number_format = '#,##0.0,,"M"' if top >= 1e6 else '#,##0,"K"' if top >= 1e4 else '#,##0'
    axis.tick_labels.number_format_is_linked = False
    axis.format.line.fill.background()
    axis.major_gridlines.format.line.color.rgb = LINE
    if kind in ("bar", "stacked_bar"): ch.category_axis.reverse_order = True
    for i, series in enumerate(ch.plots[0].series):
        if kind == "line":
            series.smooth = False
            series.format.line.color.rgb, series.format.line.width = [BLUE, NAVY][i % 2], Pt(2.25)
        else:
            series.format.fill.solid(); series.format.fill.fore_color.rgb = colors[i % 6]
            if i == 0 and len(cats) <= 6 and kind != "stacked_bar":
                series.data_labels.show_value = True
                series.data_labels.number_format = '#,##0.0,,"M"' if top >= 1e6 else '#,##0.0,"K"' if top >= 1e4 else '#,##0'
                series.data_labels.number_format_is_linked = False
                series.data_labels.font.size, series.data_labels.font.bold = Pt(7), True
    if kind in ("column", "bar"): ch.plots[0].gap_width, ch.plots[0].overlap = 60, -5

def spark(s, rows, w, time, x, y, cx, cy):
    """Tiny trend line inside a KPI tile."""
    if not time: return
    cats, _, cells = group(rows, {**w, "dimensions": [next(iter(time))]}, time)
    if len(cats) < 3: return
    data = CategoryChartData(); data.categories = cats
    data.add_series("Trend", [cells.get((c, "")) for c in cats])
    ch = s.shapes.add_chart(T.LINE, I(x), I(y), I(cx), I(cy), data).chart
    ch.has_title = ch.has_legend = False
    for axis in (ch.category_axis, ch.value_axis):
        axis.visible, axis.has_major_gridlines = False, False
    ch.value_axis.minimum_scale = min(cells.values()) * .95
    line = ch.plots[0].series[0]
    line.smooth = False
    line.format.line.color.rgb, line.format.line.width = BLUE, Pt(1.5)

def insight(charts, kpis, rows, prior, time):
    """One headline computed from the plotted data."""
    parts = []
    if kpis and prior:
        k = kpis[0]
        new, old = (agg([num(get(r, k["measure"])) or 0 for r in d], k["aggregation"]) for d in (rows, prior))
        if old: parts.append(f"{k['title']} is {'up' if new >= old else 'down'} {abs(new / old - 1):.1%} vs prior year")
    for w in charts:
        if w["dimensions"][0] in time or w["aggregation"] == "AVG": continue
        cats, _, cells = group(rows, w, time)
        total = sum(num(get(r, w["measure"])) or 0 for r in rows)
        if cats and total > 0 and len(w["dimensions"]) == 1:
            parts.append(f"{cats[0]} leads {w['title'].split(' by ')[0]} with {cells[(cats[0], '')] / total:.0%} share")
            break
    return "   |   ".join(parts)

def cover(prs, titles):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    rect(s, 0, 0, 13.333, 7.5, NAVY); rect(s, 0, 0, .18, 7.5, BLUE)
    text(s, .8, 1.3, 5.6, .3, "SAP ANALYTICS CLOUD  |  DASHBOARD WIREFRAMES", 11, LIGHT, True)
    text(s, .8, 1.9, 5.6, 1.6, "Your business at a glance", 40, WHITE, True)
    text(s, .8, 3.7, 5.2, .8, "Headline KPIs, focused analysis, page filters and linked exploration", 14, PALE)
    text(s, .8, 6.6, 6, .3, f"YASH Technologies  |  {datetime.now():%B %Y}", 10, LIGHT)
    for i, t in enumerate(titles[:10]):
        y = .8 + i * .6
        rect(s, 7.2, y, 5.4, .5, WHITE, shape=5); rect(s, 7.32, y + .08, .5, .34, BLUE, shape=5)
        text(s, 7.32, y + .08, .5, .34, f"{i + 1:02d}", 11, WHITE, True, 2)
        text(s, 8, y, 4.4, .5, t, 13, DARK, True)

def render(pages, illustrative=True):
    """pages: list of (blueprint, rows, {measure: unit_field})."""
    prs = Presentation(); prs.slide_width, prs.slide_height = I(13.333), I(7.5)
    titles = [bp["page"]["title"] for bp, _, _ in pages]
    cover(prs, titles)
    for n, (bp, rows, units) in enumerate(pages):
        time = {w["dimensions"][0] for w in bp["widgets"] if w.get("type") == "line"}
        time |= {f["dimension"] for f in bp["page"]["filters"] if any(t in f["dimension"].lower() for t in ("date", "month", "period", "year"))}
        prior = []
        if illustrative: (rows, prior), units = demo_data(bp, time), {}
        s = prs.slides.add_slide(prs.slide_layouts[6])
        rect(s, 0, 0, 13.333, 7.5, BG)
        rect(s, 0, 0, 13.333, .42, NAVY)
        text(s, .2, 0, 2.2, .42, "SAP Analytics Cloud", 13, WHITE, True)
        text(s, 2.45, 0, 7, .42, f"Dashboard  /  {titles[n]}", 12, PALE)
        text(s, 9.5, 0, 3.65, .42, f"Wireframe  |  {datetime.now():%d %b %Y}", 9, PALE, align=3)
        rect(s, 0, .42, 13.333, .36)
        tw = min(1.9, 13 / len(titles))
        for i, t in enumerate(titles):
            text(s, .2 + i * tw, .44, tw - .05, .3, t[:int(tw * 13)], 9, DARK if i == n else GREY, i == n, 2)
            if i == n: rect(s, .2 + i * tw, .74, tw - .1, .04, BLUE)
        rect(s, 0, .78, 13.333, .42, PALE)
        badge(s, .08, .86, 1)
        for i, f in enumerate(bp["page"]["filters"][:8]):
            x, y = .4 + i * 1.61, .84
            rect(s, x, y, 1.55, .29, border=LIGHT, shape=5)
            text(s, x + .08, y, 1.25, .29, f"{f['label'][:16]}: All", 8, DARK, True)
            text(s, x + 1.38, y, .15, .29, "v", 8, DARK)
        kpis = [w for w in bp["widgets"] if w["kind"] == "numeric_point"]
        rect(s, .17, 1.25, 12.99, .31, WHITE, LINE); rect(s, .17, 1.25, .06, .31, ORANGE)
        line = insight([w for w in bp["widgets"] if w["kind"] == "chart"], kpis, rows, prior, time)
        text(s, .35, 1.25, 12.7, .31, f"Key insight:  {line or 'Select filters to explore this page'}", 10, NAVY, True)
        kw = 12.99 / max(1, len(kpis))
        for i, k in enumerate(kpis):
            x = .17 + i * kw
            rect(s, x, 1.62, kw - .1, 1.02, border=LINE); rect(s, x, 1.62, .06, 1.02, BLUE)
            text(s, x + .15, 1.66, kw - .3, .26, k["title"][:int(kw * 13)], 9, NAVY, True)
            vals = [v for v in (num(get(r, k["measure"])) for r in rows) if v is not None]
            value = "n/a" if not vals else "Mixed" if mixed(rows, units.get(k["measure"])) else fmt(agg(vals, k["aggregation"]))
            text(s, x + .15, 1.94, kw - .3, .4, value, 22, DARK, True)
            if value not in ("n/a", "Mixed") and kw >= 2: spark(s, rows, k, time, x + kw * .55, 1.9, kw * .4, .48)
            old = agg([num(get(r, k["measure"])) for r in prior], k["aggregation"])
            if old:
                change = (agg(vals, k["aggregation"]) / old - 1) * 100
                text(s, x + .15, 2.38, kw - .3, .2, f"PY {fmt(old)}", 8, GREY)
                text(s, x + .15, 2.38, kw - .35, .2, f"{change:+.1f}%", 9, GREEN if (change >= 0) != any(t in k["title"].lower() for t in ("cost", "return", "discount", "cancel")) else RED, True, 3)
            else:
                text(s, x + .15, 2.38, kw - .3, .2, k["aggregation"], 8, GREY)
        charts = [w for w in bp["widgets"] if w["kind"] == "chart"]
        slots = [(.17, 2.72, 8.6, 2.2), (8.87, 2.72, 4.29, 2.2), (.17, 5.01, 4.26, 1.87), (4.53, 5.01, 4.24, 1.87), (8.87, 5.01, 4.29, 1.87)]
        for i, (w, slot) in enumerate(zip(charts, slots)):
            chart(s, w, rows, prior, units, time, *slot, i + 2)
        rect(s, 0, 6.95, 13.333, .3)
        notes = ["Filters apply to the whole page", "Click a value to filter linked charts", "Hover a chart for details"]
        for i, note in enumerate(notes):
            badge(s, .2 + i * 3.4, 7.0, i + 1, .2)
            text(s, .48 + i * 3.4, 6.95, 3, .3, note, 8)
        source = "Illustrative sample data - not actual business figures" if illustrative else f"Based on {len(rows[:20])} sample rows - not business totals"
        text(s, .2, 7.26, 7, .22, source, 8, GREY)
        text(s, 10, 7.26, 3.15, .22, f"YASH Technologies  |  {n + 1}", 8, GREY, align=3)
    out = io.BytesIO(); prs.save(out)
    return out.getvalue()
