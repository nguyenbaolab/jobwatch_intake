"""Layer: domain.
Role: Guess whether a piece of posting text is Finnish, Swedish, Vietnamese, or English.
Depends on: the standard library.

It counts very common words. It answers only when one language clearly leads, because a wrong
language is worse than an empty one the person fills in.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Optional

from jobwatch_intake.domain.job_posting import Language

_COMMON = {
    Language.en: frozenset("the and of to you we with for are our your will".split()),
    Language.fi: frozenset(
        "ja että sekä olemme etsimme meillä kanssa myös sinulla sinä joka tai".split()
    ),
    Language.sv: frozenset("och att vi du med för är som till av det vår".split()),
    Language.vi: frozenset("và của các cho với được công việc bạn chúng tôi trong yêu cầu".split()),
}
MIN_HITS = 3


def guess_language(text: str) -> Optional[Language]:
    words = re.findall(r"[^\W\d_]+", unicodedata.normalize("NFC", text).casefold())
    hits = {
        language: sum(word in common for word in words) for language, common in _COMMON.items()
    }
    ranked = sorted(hits.items(), key=lambda item: item[1], reverse=True)
    (best, count), (_other, second) = ranked[0], ranked[1]
    if count < MIN_HITS or count < 2 * second:
        return None
    return best
