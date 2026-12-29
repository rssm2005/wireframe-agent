"""
Synthetic business data for wireframes.

`SyntheticBusinessDataGenerator` turns the ~20 actual records of a CDS view into a
larger, tidy set of synthetic records that can be charted and shared:

* Records come in Current Year / Prior Year pairs over the same months, so every KPI
  and chart has a like-for-like growth rate.
* All time fields of one record come from a single date (year, quarter, month and
  posting date always agree) and keep the format SAP uses for that field.
* Dimensions are taken from whole actual records, so code and text stay together.
* Measures of a record are scaled together, which preserves the arithmetic of the
  source (net + tax = gross, net - cost = margin, unit price = value / quantity).

`build_synthetic_llm_sample` is the only place that prepares records for an LLM
prompt. It accepts synthetic records only and replaces business values with neutral
codes, so no customer, material or document from SAP leaves the backend.
"""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta, timezone
import random
import re
from statistics import median
from typing import Any, Callable, Dict, List, Optional, Tuple

from agents.classifier import ClassifiedField, ClassifiedModel, ClassifiedRole, DimensionCategory
from utils.field_semantics import (
    dimension_category_from_name,
    is_sensitive_name,
    time_granularity_from_name,
)

SYNTHETIC_RECORD_COUNT = 80

_MONTHS_EN = ["January", "February", "March", "April", "May", "June", "July", "August",
              "September", "October", "November", "December"]
_NEVER_EXPAND = re.compile(r"flag|indicator|^is[A-Z_]|cancel|status|language|client|version|reversal|currency|unit", re.IGNORECASE)


# --------------------------------------------------------------------------- helpers
def to_number(value: Any) -> Optional[float]:
    """Parse a number, including the SAP trailing-minus notation ('12.50-')."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if text.endswith("-"):
        text = "-" + text[:-1].strip()
    try:
        return float(text)
    except ValueError:
        return None


def _blank(value: Any) -> bool:
    return value is None or str(value).strip() == ""


def parse_sap_date(value: Any) -> Optional[date]:
    """Parse 20260131, 2026-01-31[T..], 31.01.2026 and /Date(ms)/."""
    text = str(value or "").strip()
    m = re.match(r"/Date\((-?\d+)", text)
    try:
        if m:
            return datetime.fromtimestamp(int(m.group(1)) / 1000, tz=timezone.utc).date()
        m = re.match(r"(\d{4})-?(\d{2})-?(\d{2})(?!\d)", text) or None
        if m:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        m = re.match(r"(\d{2})\.(\d{2})\.(\d{4})$", text)
        if m:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        m = re.match(r"\d{14}$", text)
        if m:
            return date(int(text[:4]), int(text[4:6]), int(text[6:8]))
    except (ValueError, OverflowError, OSError):
        return None
    return None


def _render_time(d: date, granularity: str, sample: Any) -> Any:
    """Write a date part the way the source system writes it (`sample` is one actual value)."""
    s = "" if sample is None else str(sample).strip()
    as_int = isinstance(sample, int) and not isinstance(sample, bool)
    if granularity == "date":
        if s.startswith("/Date("):
            ms = int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp() * 1000)
            return f"/Date({ms})/"
        if re.match(r"\d{8}$", s):
            return d.strftime("%Y%m%d")
        if re.match(r"\d{14}$", s):
            return d.strftime("%Y%m%d") + "120000"
        if re.match(r"\d{2}\.\d{2}\.\d{4}$", s):
            return d.strftime("%d.%m.%Y")
        return d.isoformat() + (s[10:] if "T" in s else "")
    if granularity == "year":
        return d.year if as_int else str(d.year)
    if granularity == "year_month":
        if re.match(r"\d{4}\D\d{2}$", s):
            out = f"{d.year}{s[4]}{d.month:02d}"
        elif re.match(r"\d{4}\D?0\d{2}$", s):
            out = f"{d.year}{'' if s[4].isdigit() else s[4]}{d.month:03d}"
        elif re.match(r"\d{2}\D\d{4}$", s):
            out = f"{d.month:02d}{s[2]}{d.year}"
        elif re.match(r"\d{6}$", s):
            out = f"{d.year}{d.month:02d}"
        else:
            out = f"{d.year}-{d.month:02d}"
        return int(out) if as_int else out
    if granularity == "quarter":
        q = (d.month - 1) // 3 + 1
        if re.match(r"\d$", s):
            out = str(q)
        elif re.match(r"0\d$", s):
            out = f"0{q}"
        elif re.match(r"\d{5}$", s):
            out = f"{d.year}{q}"
        elif re.match(r"\d{4}\D*\d$", s):
            out = f"{d.year}{re.sub(r'[0-9]', '', s)}{q}"
        elif re.match(r"Q\d\D+\d{4}$", s, re.IGNORECASE):
            out = f"Q{q}{re.sub(r'[0-9]', '', s[2:])}{d.year}"
        else:
            out = f"Q{q}"
        return int(out) if as_int else out
    if granularity == "month":
        if re.match(r"[A-Za-z]{3}$", s):
            name = _MONTHS_EN[d.month - 1][:3]
            return name.upper() if s.isupper() else name
        if re.match(r"[A-Za-z]{4,}$", s):
            return _MONTHS_EN[d.month - 1]
        if re.match(r"\d$", s):
            return d.month if as_int else str(d.month)
        if re.match(r"0\d{2}$", s):
            return f"{d.month:03d}"
        return d.month if as_int else f"{d.month:02d}"
    week = d.isocalendar()[1]
    if re.match(r"\d{6}$", s):
        return f"{d.year}{week:02d}"
    if re.match(r"\d{4}\D+\d{2}$", s):
        return f"{d.year}{re.sub(r'[0-9]', '', s)}{week:02d}"
    return f"{week:02d}"


def field_time_granularity(field: ClassifiedField, sample: Any = None) -> Optional[str]:
    """Granularity of a time field from annotations, its name, then the look of its values."""
    if field.role == ClassifiedRole.MEASURE:
        return None
    anns = field.annotations or {}
    sem = str(anns.get("sap:semantics", "")).lower()
    if anns.get("Common.IsCalendarYearMonth") or sem in ("yearmonth", "fiscalyearperiod", "calendar-year-month"):
        return "year_month"
    by_name = time_granularity_from_name(field.technical_name)
    if by_name:
        return by_name
    if anns.get("Common.IsCalendarYear") or sem in ("year", "fiscalyear"):
        return "year"
    if anns.get("Common.IsFiscalQuarter") or sem in ("quarter", "yearquarter"):
        return "quarter"
    if field.role == ClassifiedRole.TIME and (
        (field.data_type or "").lower() in ("date", "datetime", "timestamp") or parse_sap_date(sample)
    ):
        return "date"
    return None


def _one_year_back(value: Any) -> Any:
    """20250315 -> 20240315, 2025-03 -> 2024-03, 03.2025 -> 03.2024; values without a year stay as they are."""
    text = str(value if value is not None else "")
    m = re.match(r"((?:19|20)\d{2})(?=\D|$|\d{1,4}$)", text) or re.search(r"(?<=\D)((?:19|20)\d{2})$", text)
    if not m:
        return value
    shifted = f"{text[:m.start(1)]}{int(m.group(1)) - 1}{text[m.end(1):]}"
    return int(shifted) if isinstance(value, int) else shifted


# --------------------------------------------------------------------------- generator
class SyntheticBusinessDataGenerator:
    """Creates coherent Current Year / Prior Year synthetic records from actual records."""

    def generate_from_actual(
        self,
        actual_rows: List[Dict[str, Any]],
        classified_model: ClassifiedModel,
        count: int = SYNTHETIC_RECORD_COUNT,
        seed: int = 42,
        allow_metadata_only: bool = False,
        scenario: str = "mixed",
    ) -> List[Dict[str, Any]]:
        """
        Return `count` synthetic records tagged `__lineage="synthetic"` and
        `__period="CY"|"PY"`. Supports `scenario`: "mixed" (default: growing,
        declining, flat, and seasonal), "growth", "decline", or "flat".
        With no actual records the result is empty unless `allow_metadata_only` is set.
        """
        if count <= 0 or (not actual_rows and not allow_metadata_only):
            return []
        rng = random.Random(seed + 1000)
        fields = [f for f in classified_model.fields if not f.is_hidden]
        dims = [f for f in fields if f.role != ClassifiedRole.MEASURE]
        measures = [f for f in fields if f.role == ClassifiedRole.MEASURE]
        templates = [dict(r) for r in actual_rows] or [{}]

        samples = {f.technical_name: next((r.get(f.technical_name) for r in templates if not _blank(r.get(f.technical_name))), None) for f in dims}
        time_fields = {f.technical_name: g for f in dims if (g := field_time_granularity(f, samples[f.technical_name]))}
        cy, months = self._reporting_window(templates, time_fields)

        values = _MeasureModel(measures, templates, rng)
        # Cancelled or empty documents carry no value and would only add blank bars.
        templates = [t for t in templates if not values.main or to_number(t.get(values.main))] or templates
        values.fill = {n for n in values.names if not any(to_number(t.get(n)) for t in templates)}
        dim_builder = self._dimension_builder(dims, time_fields, templates, samples, rng)

        pair_count = (count + 1) // 2
        order = list(range(len(templates)))
        rng.shuffle(order)
        # A gentle Pareto: earlier templates occur more often, so rankings look like real business.
        weights = [1.0 / (1 + rank) ** 0.45 for rank in range(len(order))]
        scen = (scenario or "mixed").strip().lower()
        season = {m: 1.0 + 0.16 * (1 if m in (3, 6, 9, 11, 12) else 0) - 0.12 * (1 if m in (1, 7, 8) else 0) + rng.uniform(-0.05, 0.05) for m in months}
        if scen == "growth":
            base_growth = rng.uniform(0.06, 0.14)
            month_shift = {m: rng.uniform(-0.04, 0.05) for m in months}
            template_shift = {i: rng.uniform(-0.06, 0.10) for i in order}
        elif scen == "decline":
            base_growth = rng.uniform(-0.14, -0.05)
            month_shift = {m: rng.uniform(-0.05, 0.03) for m in months}
            template_shift = {i: rng.uniform(-0.08, 0.05) for i in order}
        elif scen == "flat":
            base_growth = rng.uniform(-0.005, 0.005)
            month_shift = {m: rng.uniform(-0.01, 0.01) for m in months}
            template_shift = {i: rng.uniform(-0.01, 0.01) for i in order}
        else:
            # Default "mixed": balanced positive, negative, and flat variation across segments/periods
            # A clear overall direction, so the headline KPIs do not all read about 0%.
            base_growth = rng.choice([-1, 1, 1]) * rng.uniform(0.03, 0.07)
            month_shift = {
                m: rng.uniform(-0.10, 0.10)
                for m in months
            }
            bucket_choices = [-0.14, -0.06, 0.0, 0.07, 0.15]
            template_shift = {
                i: bucket_choices[pos % len(bucket_choices)] + rng.uniform(-0.02, 0.02)
                for pos, i in enumerate(order)
            }

        # Unit costs move on their own from month to month, so cost and margin do not copy the sales curve.
        cost_drift = {m: rng.uniform(0.95, 1.08) for m in months}

        rows: List[Tuple[date, Dict[str, Any]]] = []
        for i in range(pair_count):
            t_idx = order[i] if i < len(order) else rng.choices(order, weights)[0]
            month = months[i % len(months)]
            day = rng.randint(1, 28)
            dims_of_pair = dim_builder(t_idx, i)
            if scen == "mixed":
                # Deterministic cycle ensures positive, negative, and flat pairs always appear
                growth = 1.0 + base_growth + template_shift[t_idx] + month_shift[month]
            else:
                growth = 1.0 + base_growth + template_shift[t_idx] + month_shift[month] + rng.uniform(-0.03, 0.03)
            cy_vals, py_vals = values.pair(templates[t_idx], season[month] * rng.uniform(0.75, 1.3), max(0.5, min(1.6, growth)), cost_drift[month])
            for period, year, vals in (("CY", cy, cy_vals), ("PY", cy - 1, py_vals)):
                if len(rows) >= count:
                    break
                d = date(year, month, day)
                row = dict(dims_of_pair)
                for name, gran in time_fields.items():
                    shifted = d + timedelta(days=30) if gran == "date" and re.search(r"due", name, re.IGNORECASE) else d
                    row[name] = _render_time(shifted, gran, samples[name])
                row.update(vals)
                row["__lineage"] = "synthetic"
                row["__period"] = period
                rows.append((d, row))

        rows.sort(key=lambda x: x[0])
        out = [r for _, r in rows]
        self._number_documents(out, dims, time_fields, samples)
        field_order = [f.technical_name for f in fields] + ["__lineage", "__period"]
        return [{k: r[k] for k in field_order if k in r} for r in out]

    def earlier_year(self, synthetic_rows: List[Dict[str, Any]], classified_model: ClassifiedModel, seed: int = 42) -> List[Dict[str, Any]]:
        """
        One more year before the prior year, so growth can still be shown when a reader picks the
        prior year. Comparison figures only: tagged `__period="PPY"` and kept apart from the records.
        """
        rows = [r for r in synthetic_rows if r.get("__period") == "PY"]
        if not rows:
            return []
        rng = random.Random(seed + 2000)
        fields = [f for f in classified_model.fields if not f.is_hidden]
        values = _MeasureModel([f for f in fields if f.role == ClassifiedRole.MEASURE], rows, rng)
        dims = [f for f in fields if f.role != ClassifiedRole.MEASURE]
        times = [f.technical_name for f in dims if field_time_granularity(f, rows[0].get(f.technical_name))]
        base = rng.choice([-1, 1, 1]) * rng.uniform(0.03, 0.07)
        shift: Dict[str, float] = {}
        out = []
        for i, row in enumerate(rows):
            # The same customers or products move together, some up and some down.
            key = str(next((row[f.technical_name] for f in dims if f.dimension_category == DimensionCategory.PARTNER and row.get(f.technical_name)), i))
            growth = 1.0 + base + shift.setdefault(key, rng.uniform(-0.09, 0.09)) + rng.uniform(-0.03, 0.03)
            # `pair` pulls outliers towards the typical value; undo that to keep this row's size.
            keep = (values._main_value(row) / values.main_typical) ** 0.55 if values.main_typical else 1.0
            _, earlier = values.pair(row, keep, growth)
            new = {**row, **earlier, "__period": "PPY"}
            for name in times:
                new[name] = _one_year_back(row.get(name))
            out.append(new)
        return out

    # ------------------------------------------------------------------ time window
    @staticmethod
    def _reporting_window(templates: List[Dict[str, Any]], time_fields: Dict[str, str]) -> Tuple[int, List[int]]:
        """Current year and the months to compare, from the latest actual posting date."""
        today = date.today()
        seen: List[Tuple[int, int]] = []
        date_names = sorted(
            (n for n, g in time_fields.items() if g == "date"),
            key=lambda n: (0 if re.search(r"billing|document|posting|order|invoice", n, re.IGNORECASE) else 1),
        )
        for name in date_names:
            ds = [d for r in templates if (d := parse_sap_date(r.get(name))) and 1990 <= d.year <= today.year + 1]
            if ds:
                seen = [(d.year, d.month) for d in ds]
                break
        if not seen:
            for name in (n for n, g in time_fields.items() if g == "year_month"):
                for r in templates:
                    m = re.match(r"(\d{4})\D?0?(\d{2})$", str(r.get(name) or "").strip())
                    if m and 1990 <= int(m.group(1)) <= today.year + 1 and 1 <= int(m.group(2)) <= 12:
                        seen.append((int(m.group(1)), int(m.group(2))))
        if seen:
            year, month = max(seen)
            return year, list(range(1, (month if month >= 6 else 12) + 1))
        years = [
            int(y) for n, g in time_fields.items() if g == "year" for r in templates
            if re.match(r"\d{4}$", (y := str(r.get(n) or "").strip())) and 1990 <= int(y) <= today.year + 1
        ]
        return (max(years) if years else today.year), list(range(1, 13))

    # ------------------------------------------------------------------ dimensions
    @staticmethod
    def _entity_key(field: ClassifiedField) -> str:
        """Code and text of the same object share a key, so they vary together."""
        if field.dimension_category in (DimensionCategory.PARTNER, DimensionCategory.PRODUCT) and not re.search(
            r"group|hierarchy|type|segment|employee|classification", field.technical_name, re.IGNORECASE
        ):
            return field.dimension_category.value
        return re.sub(r"(?:name|text|description|desc|code|id|number)$", "", field.technical_name.lower())

    def _dimension_builder(
        self,
        dims: List[ClassifiedField],
        time_fields: Dict[str, str],
        templates: List[Dict[str, Any]],
        samples: Dict[str, Any],
        rng: random.Random,
    ) -> Callable[[int, int], Dict[str, Any]]:
        plain = [f for f in dims if f.technical_name not in time_fields]
        distinct = {f.technical_name: {str(r.get(f.technical_name)) for r in templates if not _blank(r.get(f.technical_name))} for f in plain}
        # A dimension with a single value makes an empty chart: add a few neat variants.
        groups: Dict[str, List[ClassifiedField]] = {}
        for f in plain:
            if f.dimension_category in (DimensionCategory.CURRENCY_UNIT, DimensionCategory.DOCUMENT, DimensionCategory.STATUS):
                continue
            if _NEVER_EXPAND.search(f.technical_name) or f.data_type == "boolean":
                continue
            groups.setdefault(self._entity_key(f), []).append(f)
        expand = {k: fs for k, fs in groups.items() if all(len(distinct[f.technical_name]) <= 1 for f in fs)}
        variant_picks = {k: rng.choices([0, 1, 2, 3], [46, 27, 17, 10], k=997) for k in expand}

        def build(t_idx: int, pair_idx: int) -> Dict[str, Any]:
            template = templates[t_idx]
            row: Dict[str, Any] = {}
            for f in plain:
                val = template.get(f.technical_name)
                row[f.technical_name] = "" if _blank(val) else val
            for key, fs in expand.items():
                variant = variant_picks[key][pair_idx % 997]
                for f in fs:
                    row[f.technical_name] = self._variant(samples[f.technical_name], f, variant)
            return row

        return build

    @staticmethod
    def _variant(value: Any, field: ClassifiedField, k: int) -> Any:
        # "SalesOrganizationName" reads as "Sales Organization 2" in charts.
        label = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|_", " ", (field.label or field.technical_name).strip())
        label = re.sub(r"\s+(?:name|text|description|desc|code|id)$", "", label, flags=re.IGNORECASE)
        if _blank(value):
            return f"{label} {k + 1}"
        if k == 0:
            return value
        text = str(value).strip()
        if text.isdigit():
            step = 10 if len(text) <= 4 and int(text) % 10 == 0 and int(text) else 1
            out = str(int(text) + k * step).zfill(len(text))
            return int(out) if isinstance(value, int) else out
        if len(text) == 1 and text.isalpha():
            return chr((ord(text.upper()) - 65 + k) % 26 + 65)
        if m := re.fullmatch(r"([A-Za-z]{1,3}[-_]?)(\d{1,4})", text):
            return f"{m.group(1)}{str(int(m.group(2)) + k).zfill(len(m.group(2)))}"
        return f"{label} {k + 1}"

    @staticmethod
    def _number_documents(
        rows: List[Dict[str, Any]], dims: List[ClassifiedField], time_fields: Dict[str, str], samples: Dict[str, Any]
    ) -> None:
        """Give every record its own invented document number; never reuse an actual one."""
        n = 0
        for f in dims:
            tech = f.technical_name
            if tech in time_fields or f.dimension_category != DimensionCategory.DOCUMENT:
                continue
            if dimension_category_from_name(tech) not in (None, "document"):
                continue
            is_item = bool(re.search(r"item$|itemnumber$|position$", tech, re.IGNORECASE))
            sample = str(samples.get(tech) or "").strip()
            n += 1
            for i, row in enumerate(rows):
                if _blank(row.get(tech)) and sample:
                    continue
                if is_item:
                    width = len(sample) if sample.isdigit() else 6
                    row[tech] = str(10 * (i % 3 + 1)).zfill(width)
                else:
                    width = max(6, len(sample) if sample.isdigit() else 10)
                    row[tech] = str(9 * 10 ** (width - 1) + n * 10 ** (width - 3) + i + 1)


class _MeasureModel:
    """Scales the measures of one actual record into a coherent CY / PY pair."""

    # Typical share of the main monetary measure, for measures SAP returned as all zero or empty.
    _SHARES = (
        (r"(?=.*(?:collect|receipt|paid|payment))(?=.*(?:target|plan|budget))", 0.55),
        (r"on.?time", 0.4), (r"collect|receipt|paid|payment", 0.5),
        (r"gross(?!margin|profit)", 1.12), (r"tax", 0.12), (r"cost|cogs", 0.63), (r"margin|profit", 0.37),
        (r"discount|rebate", 0.06), (r"freight", 0.03), (r"return|credit", 0.02), (r"target|plan|budget", 1.05),
        (r"open|overdue", 0.22), (r"net|sales|revenue|amount|value", 1.0),
    )

    def __init__(self, measures: List[ClassifiedField], templates: List[Dict[str, Any]], rng: random.Random):
        self.rng = rng
        self.kind: Dict[str, str] = {}
        self.integer: Dict[str, bool] = {}
        self.typical: Dict[str, float] = {}
        self.sign: Dict[str, int] = {}
        # Measures that are zero on every record used as a template. Views that mix record types
        # (open items, collections) leave a measure at zero on the other types.
        self.fill: set = set()
        observed: Dict[str, List[float]] = {}
        for m in measures:
            name = m.technical_name
            vals = [v for r in templates if (v := to_number(r.get(name))) is not None]
            observed[name] = vals
            self.kind[name] = self._kind_of(m)
            self.integer[name] = m.data_type == "integer" or self.kind[name] == "count" or (
                self.kind[name] == "quantity" and all(v == int(v) for v in vals)
            )
            nonzero = [abs(v) for v in vals if v]
            self.typical[name] = median(nonzero) if nonzero else 0.0
            self.sign[name] = -1 if sum(1 for v in vals if v < 0) > sum(1 for v in vals if v > 0) else 1
        self.names = [m.technical_name for m in measures]
        amounts = [n for n in self.names if self.kind[n] == "amount"]
        self.main = next((n for p in (r"net", r"revenue|sales", r"gross", r".") for n in amounts if self.typical[n] and re.search(p, n, re.I) and not re.search(r"cost|tax|margin|discount", n, re.I)), None)
        self.main = self.main or next((n for n in amounts if self.typical[n]), None)
        self.main_typical = self.typical.get(self.main, 0.0) if self.main else 12500.0
        self.qty = next((n for n in self.names if self.kind[n] == "quantity"), None)
        self.cost = next((n for n in amounts if re.search(r"cost|cogs", n, re.I)), None)
        self.net = next((n for n in amounts if re.search(r"net", n, re.I) and not re.search(r"margin|cost|tax", n, re.I)), None) or self.main
        self.margin = next((n for n in amounts if re.search(r"margin|profit", n, re.I)), None)
        self.margin_pct = next((n for n in self.names if self.kind[n] == "ratio" and re.search(r"margin|profit", n, re.I)), None)
        # Is margin = net - cost in the actual data?
        checks = [
            abs(n - c - g) <= 0.02 * max(1.0, abs(n))
            for r in templates
            if self.net and self.cost and self.margin
            and None not in (n := to_number(r.get(self.net)), c := to_number(r.get(self.cost)), g := to_number(r.get(self.margin)))
        ]
        self.differences = self._find_differences(templates, amounts)
        self.margin_is_net_less_cost = (sum(checks) > len(checks) / 2) if checks else bool(self.margin and self.net and self.cost)

    def _find_differences(self, templates: List[Dict[str, Any]], amounts: List[str]) -> Dict[str, Tuple[str, str]]:
        """Variance measures that are one amount minus another in the actual records."""
        out: Dict[str, Tuple[str, str]] = {}
        for name in (n for n in amounts if re.search(r"variance|difference|deviation", n, re.I)):
            others = [n for n in amounts if n != name and not re.search(r"variance|difference|deviation", n, re.I)]
            for a, b in ((a, b) for a in others for b in others if a != b):
                triples = [(to_number(r.get(name)) or 0.0, to_number(r.get(a)) or 0.0, to_number(r.get(b)) or 0.0) for r in templates]
                used = [t for t in triples if t[1] and t[2]]
                if used and all(abs(v - (x - y)) <= 0.01 * max(1.0, abs(x), abs(y)) for v, x, y in triples):
                    out[name] = (a, b)
                    self.sign[name] = 1
                    break
        return out

    @staticmethod
    def _kind_of(m: ClassifiedField) -> str:
        low = f"{m.technical_name} {m.label or ''}".lower()
        agg = (m.aggregation or "").upper()
        if m.semantic_type == "ratio" or m.unit == "%" or re.search(r"percent|pct|ratio|(?<!corpo)(?<!sepa)rate\b|%", low):
            return "ratio"
        if m.semantic_type == "duration":
            return "level"
        if re.search(r"price|average|\bavg", low) or agg == "AVG":
            return "price"
        if m.semantic_type == "quantity" or re.search(r"quantity|qty|volume|weight", low):
            return "quantity"
        if m.semantic_type == "count" or re.search(r"numberof|(?<!dis)count\b", low):
            return "count"
        return "amount"

    def _start(self, name: str, template: Dict[str, Any]) -> float:
        """Magnitude of one measure in the template, or a typical value when SAP has none."""
        v = to_number(template.get(name))
        if self.typical[name]:
            if name in self.fill:
                return self.typical[name] * self.rng.uniform(0.7, 1.3)
            return abs(v) if v is not None else self.typical[name]
        kind = self.kind[name]
        if kind == "quantity":
            return float(self.rng.randint(5, 60))
        if kind == "count":
            return float(self.rng.randint(1, 4))
        if kind == "ratio":
            return self.rng.uniform(8, 35)
        if kind == "level":
            return self.rng.uniform(5, 45)
        base = self._main_value(template)
        if kind == "price":
            return base / 20
        share = next((s for p, s in self._SHARES if re.search(p, name, re.I)), 0.2)
        return base * share

    def _main_value(self, template: Dict[str, Any]) -> float:
        v = abs(to_number(template.get(self.main)) or 0.0) if self.main else 0.0
        return v or self.main_typical

    def pair(self, template: Dict[str, Any], noise: float, growth: float, cost_drift: float = 1.015) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        start = {n: self._start(n, template) for n in self.names}
        # Pull outliers towards the typical value so one record cannot dominate a chart.
        factor = noise * (self.main_typical / self._main_value(template)) ** 0.55
        cost_shift = self.rng.uniform(0.95, 1.05)
        volume_share = self.rng.uniform(0.45, 0.8)
        cy = self._scale(start, factor, cost_shift)
        py = self._scale(start, factor / growth, cost_shift * cost_drift * self.rng.uniform(0.98, 1.02), growth ** (1 - volume_share))
        return cy, py

    def _scale(self, start: Dict[str, float], factor: float, cost_shift: float, price_drop: float = 1.0) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        qty_factor = factor * price_drop
        if self.qty and start[self.qty]:
            q = start[self.qty] * qty_factor
            q = float(max(1, round(q))) if self.integer[self.qty] else q
            qty_factor = q / start[self.qty]
        for name, v in start.items():
            kind = self.kind[name]
            if kind in ("quantity", "count"):
                x = v * qty_factor
                if self.integer[name] and v:
                    x = max(1, round(x))
            elif kind == "price":
                x = v * factor / qty_factor if qty_factor else v
            elif kind in ("ratio", "level"):
                x = v * self.rng.uniform(0.96, 1.04)
            else:
                x = v * factor * (cost_shift if name == self.cost else 1.0)
            out[name] = x
        if self.margin and self.margin_is_net_less_cost:
            out[self.margin] = out[self.net] - out[self.cost]
        for name, (a, b) in self.differences.items():
            out[name] = out[a] * self.sign[a] - out[b] * self.sign[b]
        if self.margin_pct and self.net and out.get(self.net):
            gross_margin = out[self.margin] if self.margin else (out[self.net] - out[self.cost] if self.cost else None)
            if gross_margin is not None:
                out[self.margin_pct] = gross_margin / out[self.net] * 100
        return {
            n: (int(round(x)) if self.integer[n] else round(x, 2)) * self.sign[n]
            for n, x in out.items()
        }


# --------------------------------------------------------------------------- LLM sample
class NonSyntheticRecordError(ValueError):
    """Raised when a record that is not tagged synthetic is offered for an LLM prompt."""


def _compact(value: Optional[float]) -> str:
    if value is None:
        return ""
    if abs(value) >= 100:
        return str(int(round(value)))
    return f"{value:.2f}".rstrip("0").rstrip(".")


def build_synthetic_llm_sample(
    synthetic_rows: List[Dict[str, Any]],
    model: ClassifiedModel,
    max_dimensions: int = 9,
    max_measures: int = 9,
) -> Optional[Dict[str, Any]]:
    """
    Compact table of ALL synthetic records for the LLM prompt.

    Refuses anything not tagged `__lineage="synthetic"`. Categorical values are replaced
    by neutral codes (V1 = most frequent) because the generator starts from values seen in
    SAP; document numbers and personal fields are left out.
    """
    if not synthetic_rows:
        return None
    if any(not isinstance(r, dict) or r.get("__lineage") != "synthetic" for r in synthetic_rows):
        raise NonSyntheticRecordError("Only records tagged __lineage='synthetic' may be sent to an LLM.")

    visible = [f for f in model.fields if not f.is_hidden]
    measures = [f for f in model.kpi_suitable_measures if not f.is_hidden][:max_measures]
    columns: List[Tuple[str, Callable[[Dict[str, Any]], str]]] = [("period", lambda r: str(r.get("__period") or ""))]
    codes: Dict[str, Dict[str, str]] = {}
    time_field = None
    for f in visible:
        gran = field_time_granularity(f, synthetic_rows[0].get(f.technical_name))
        if gran in ("date", "year_month") and (time_field is None or gran == "date"):
            time_field = (f.technical_name, gran)
            if gran == "date":
                break
    if time_field:
        name, gran = time_field

        def month_of(r: Dict[str, Any], name: str = name, gran: str = gran) -> str:
            if gran == "date":
                d = parse_sap_date(r.get(name))
                return d.strftime("%Y-%m") if d else ""
            m = re.match(r"(\d{4})\D?0?(\d{2})$", str(r.get(name) or ""))
            return f"{m.group(1)}-{m.group(2)}" if m else ""

        columns.append((name, month_of))

    # Take dimensions of different kinds in turn, so the sample is not nine organization codes.
    usable: List[Tuple[int, int, ClassifiedField]] = []
    per_kind: Counter = Counter()
    for f in visible:
        if f.role == ClassifiedRole.MEASURE or field_time_granularity(f, synthetic_rows[0].get(f.technical_name)):
            continue
        if f.dimension_category == DimensionCategory.DOCUMENT or is_sensitive_name(f.technical_name, f.label):
            continue
        distinct = len({str(r.get(f.technical_name)) for r in synthetic_rows})
        if distinct < 2 or distinct > 30:
            continue
        kind = f.dimension_category or DimensionCategory.OTHER
        penalty = 2 if kind in (DimensionCategory.OTHER, DimensionCategory.CURRENCY_UNIT) else 0
        usable.append((per_kind[kind] + penalty, f.position, f))
        per_kind[kind] += 1
    for _, _, f in sorted(usable, key=lambda x: x[:2])[:max_dimensions]:
        name = f.technical_name
        ranked = Counter(str(r.get(name)) for r in synthetic_rows).most_common()
        codes[name] = {v: f"V{i + 1}" for i, (v, _) in enumerate(ranked)}
        columns.append((name, lambda r, n=name: codes[n][str(r.get(n))]))
    for f in measures:
        columns.append((f.technical_name, lambda r, n=f.technical_name: _compact(to_number(r.get(n)))))

    totals = []
    for f in measures:
        if f.additivity is not None and f.additivity.value == "non_additive":
            continue
        cy = sum(to_number(r.get(f.technical_name)) or 0 for r in synthetic_rows if r.get("__period") == "CY")
        py = sum(to_number(r.get(f.technical_name)) or 0 for r in synthetic_rows if r.get("__period") == "PY")
        totals.append({
            "measure": f.technical_name, "current_year": _compact(cy), "prior_year": _compact(py),
            "growth_pct": round((cy - py) / abs(py) * 100, 1) if py else None,
        })
    return {
        "lineage": "synthetic",
        "record_count": len(synthetic_rows),
        "columns": [c for c, _ in columns],
        "distinct_values": {k: len(v) for k, v in codes.items()},
        "totals": totals,
        "table_csv": "\n".join(",".join(fn(r).replace(",", " ") for _, fn in columns) for r in synthetic_rows),
    }


def synthetic_sample_prompt(sample: Optional[Dict[str, Any]]) -> str:
    """Hard-disabled: neither actual nor synthetic rows may be included in external LLM prompts."""
    return ""
