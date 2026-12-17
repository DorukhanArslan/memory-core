"""V8-compatible timestamp forms shared by the session reader and promotion store."""
from __future__ import annotations

import json
import math
import re
from datetime import datetime, timedelta, timezone
from threading import local

import quickjs

# ECMAScript's required calendar grammar and V8's common space separator.
_CALENDAR = re.compile(
    r'(?:[+-]\d{6}|\d{4})(?:-\d{2}(?:-\d{2})?)?'
    r'(?:[T ]\d\d:\d\d(?::\d\d(?:[.,]\d+)?)?)?(?:Z|[+-]\d\d:?\d\d)?', re.ASCII | re.I)
# These legacy grammars are deliberately finite. V8 does not specify a general
# interpretation of arbitrary English or locale-dependent date strings.
_SLASH = re.compile(r'(\d{1,2})/(\d{1,2})/(\d{4})(?: +(\d{1,2}):(\d{2})(?::(\d{2}))?(?: +(GMT))?)?', re.ASCII | re.I)
_UTC_STRING = re.compile(r'(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun), \d{2} '
                         r'(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) \d{4} '
                         r'\d{2}:\d{2}:\d{2} GMT', re.ASCII | re.I)
_SHORT_NUMBER = re.compile(r'\d{1,2}', re.ASCII)
_NO_NUMBERS = re.compile(r'[a-zA-Z ]*', re.ASCII)
_ZERO_YEAR_DATE = re.compile(r'-000000-(\d{2})(?:-(\d{2}))?(Z)?', re.ASCII | re.I)
_MONTH_NUMBERS = {
    spelling: number
    for number, name in enumerate(
        'january february march april may june july august september october november december'.split(), 1
    )
    for spelling in (name, name[:3])
}
_NAMED_DATE = re.compile(
    rf'({"|".join(_MONTH_NUMBERS)}) +(\d{{1,2}}),? +(\d{{4}})(?: +(GMT|UTC))?', re.ASCII | re.I
)
_state = local()


def date_parse_profile(value: str) -> str | None:
    """Supported parser grammar. None means an implementation-defined source input is unverified."""
    if _CALENDAR.fullmatch(value):
        if value.startswith('-000000'):
            return 'legacy' if _ZERO_YEAR_DATE.fullmatch(value) else None
        if ' ' in value and (not value[:4].isdecimal() or int(value[:4]) < 1000):
            return None
        if ' ' in value and (offset := re.search(r'[+-](\d\d):?(\d\d)$', value)) and int(offset[1]) > 23:
            return None
        return 'calendar'
    if slash := _SLASH.fullmatch(value):
        return 'legacy' if int(slash[3]) >= 1000 else None
    if _SHORT_NUMBER.fullmatch(value) or _UTC_STRING.fullmatch(value) or _NAMED_DATE.fullmatch(value):
        return 'legacy'
    if _NO_NUMBERS.fullmatch(value):
        return 'invalid'
    return None


def _legacy_midnight(year: int, month: int, day: int, utc: str | None) -> float:
    # V8's legacy DayComposer expands short years and permits February 30 etc.,
    # but the numeric month and day fields must first be in 1..12 and 1..31.
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return math.nan
    if year < 100:
        year += 2000 if year < 50 else 1900
    first = datetime(year, month, 1, tzinfo=timezone.utc if utc else None)
    midnight = first + timedelta(days=day - 1)
    try:
        return midnight.timestamp() * 1000
    except (OverflowError, OSError):
        # Some C runtimes restrict local timestamps to a smaller year range.
        # Use the existing ISO local-time parser for a representable JS date.
        return js_date_parse(midnight.isoformat(timespec='seconds'))


def js_date_parse(value: str) -> float:
    """Parse the supported forms with JavaScript Date limits, normalization and local-time rules."""
    profile = date_parse_profile(value)
    if profile is None or profile == 'invalid' or (profile == 'calendar' and ',' in value):
        return math.nan
    if profile == 'calendar':
        value = value.upper().replace(' ', 'T', 1)
    elif match := _ZERO_YEAR_DATE.fullmatch(value):
        # The ISO parser consumes the invalid negative zero year. V8's legacy
        # parser sees only the remaining numbers and pads missing fields with 1.
        first, second = int(match[1]), int(match[2] or 1)
        if 1 <= first <= 31:
            return _legacy_midnight(1, first, second, match[3])
        return _legacy_midnight(first, second, 1, match[3])
    elif match := _NAMED_DATE.fullmatch(value):
        first, second = int(match[2]), int(match[3])
        day, year = (first, second) if 1 <= first <= 31 else (second, first)
        return _legacy_midnight(year, _MONTH_NUMBERS[match[1].lower()], day, match[4])
    elif slash := _SLASH.fullmatch(value):
        month, day, year, hour, minute, second, gmt = slash.groups()
        value = (f'{year}-{int(month):02d}-{int(day):02d}T{int(hour or 0):02d}:'
                 f'{minute or "00"}:{second or "00"}' + ('Z' if gmt else ''))
    if not hasattr(_state, 'parse'):
        _state.context = quickjs.Context()
        _state.parse = _state.context.eval('wire => Date.parse(JSON.parse(wire))')
    return _state.parse(json.dumps(value, ensure_ascii=True))
