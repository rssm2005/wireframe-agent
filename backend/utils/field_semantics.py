"""
Name-based hints for SAP CDS fields.

Annotations always win. These helpers are only used when the CDS source carries
no annotation for a field, which is common for classic consumption views.
"""

from __future__ import annotations

import re
from typing import Optional

_CURRENCY_SUFFIX = re.compile(
    r"_?in_?(?:eur|usd|gbp|inr|jpy|chf|aud|cad|(?:companycode|transaction|global|display|local|group|document)_?(?:currency|crcy))$",
    re.IGNORECASE,
)

# A field whose name ENDS with one of these is a number to aggregate.
_MEASURE_ENDINGS = re.compile(
    r"(?:amount|amt|quantity|qty|count|value|price|revenue|turnover|costs?|margin|profit|"
    r"percentage|percent|pct|rate|ratio|tax|volume|weight|discount|balance|sales|"
    r"gross|net|target|actual|forecast|budget|variance)$"
)
_MEASURE_ANYWHERE = re.compile(
    r"amount|quantity|numberof|revenue|margin|profit|turnover|"
    r"(?<!dis)count(?!r|y|er)|(?:^|_)(?:net|gross|total|open|billed|ordered|planned|actual|target)(?:sales|cost|tax|value)"
)
# Nouns that identify a business object, a code or an attribute: never a number to sum.
_DIMENSION_NOUNS = re.compile(
    r"organi[sz]ation|office|channel|country|county|region|district|division|document|"
    r"center|centre|employee|person|partner|party|customer|supplier|vendor|material|product|"
    r"jurisdiction|classification|element|list|network|hierarchy|account|category|plant|"
    r"procedure|determination|condition|territory|method|reason|company"
)
_DIMENSION_ENDINGS = (
    "currency", "crcy", "unit", "uom", "code", "id", "key", "date", "year", "month",
    "quarter", "week", "period", "band", "type", "status", "group", "name", "text",
    "description", "flag", "indicator", "number", "order", "item", "class", "by", "time",
)


def is_measure_like_name(name: str) -> bool:
    """True when an un-annotated field name denotes a number that can be aggregated."""
    low = _CURRENCY_SUFFIX.sub("", (name or "").strip()).lower()
    if not low:
        return False
    if low.startswith("numberof") or low.startswith("number_of"):
        return True
    if low.endswith(_DIMENSION_ENDINGS):
        return False
    if _MEASURE_ENDINGS.search(low):
        return True
    if _DIMENSION_NOUNS.search(low):
        return False
    return bool(_MEASURE_ANYWHERE.search(low))


def time_granularity_from_name(name: str) -> Optional[str]:
    """Return date | week | month | quarter | year | year_month, or None for non-time names."""
    low = re.sub(r"[^a-z0-9]", "", (name or "").lower())
    if not low:
        return None
    if re.search(r"(?:year|yr)(?:month|period)$|(?:calmonth|yyyymm)$", low):
        return "year_month"
    if re.search(r"(?:year|cal|fiscal|calendar)?quarter$", low):
        return "quarter"
    if low.endswith("week"):
        return "week"
    if low.endswith("year"):
        return "year"
    if low.endswith("month") or low.endswith("fiscalperiod") or low.endswith("postingperiod"):
        return "month"
    if re.search(r"(?<!up)date(?:time)?$", low):
        return "date"
    return None


TIME_ANNOTATION_BY_GRANULARITY = {
    "date": "Common.IsCalendarDate",
    "year": "Common.IsCalendarYear",
    "year_month": "Common.IsCalendarYearMonth",
    "quarter": "Common.IsFiscalQuarter",
    "month": "Common.IsCalendarMonth",
    "week": "Common.IsCalendarWeek",
}


def dimension_category_from_name(name: str) -> Optional[str]:
    """Return a DimensionCategory value for standard SAP field names, or None."""
    low = re.sub(r"[^a-z0-9]", "", (name or "").lower())
    if not low:
        return None
    if re.search(r"(?:status|iscancelled|cancelled)$", low):
        return "status"
    if re.search(r"(?:type|category|reason|flag|indicator|classification)$", low) and not re.search(r"product|material", low):
        return None
    if re.search(r"country|region$|regionname$|city(?:name)?$|territory|postalcode|county", low):
        return "geography"
    if re.search(
        r"salesorg|distributionchannel|division|companycode|saleschannel|salesoffice|salesgroup|salesdistrict|"
        r"^plant|plant$|plantname$|businessarea|costcenter|profitcenter|controllingarea|purchasingorg|purchasinggroup",
        low,
    ):
        return "organization"
    if re.search(r"material|product|article|sku", low):
        return "product"
    if re.search(r"customer|soldtoparty|shiptoparty|billtoparty|payerparty|supplier|vendor|businesspartner|employee|salesrep", low):
        return "partner"
    if re.search(r"(?:document|order|invoice|delivery|contract|quotation)(?:item|number|no|id)?$", low):
        return "document"
    return None


_SENSITIVE_NAME = re.compile(r"email|phone|mobile|iban|bankaccount|ssn|taxid|taxnumber|password|birth|street|address|passport")


def is_sensitive_name(*names: Optional[str]) -> bool:
    text = " ".join(re.sub(r"[^a-z0-9]", "", str(n or "").lower()) for n in names)
    return bool(_SENSITIVE_NAME.search(text))
