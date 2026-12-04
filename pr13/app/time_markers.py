"""Код, а не модель, вирішує, чи в тексті є часові орієнтири."""

from __future__ import annotations

import re

_DATE_ISO = re.compile(r"\b20\d{2}-\d{2}-\d{2}\b")
_DATE_UA = re.compile(
    r"\b\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?\b"
)
_RELATIVE = re.compile(
    r"(?i)(до\s+п['’]?ятниц|до\s+понеділ|до\s+вівтор|до\s+серед|до\s+четвер|"
    r"до\s+субот|до\s+неділ|наступн(ого|ий)\s+(тижн|понеділок|п['’]?ятниц)|"
    r"через\s+\d+\s+(дн|тижн)|кінець\s+(тижня|місяця|кварталу)|"
    r"asap|якнайшвидше|до\s+кінця\s+(дня|тижня|місяця)|"
    r"\b(січн|лют|берез|квіт|трав|червн|липн|серпн|верес|жовтн|листоп|грудн)|"
    r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday|deadline|"
    r"asap|tonight|eod|eow)\b)"
)


def has_time_markers(text: str) -> bool:
    return bool(_DATE_ISO.search(text) or _DATE_UA.search(text) or _RELATIVE.search(text))
