"""Tiny language detector for the two supported languages: Kannada script vs everything else."""
from __future__ import annotations


def detect(text: str) -> str:
    """'kn' if the Kannada block (U+0C80-U+0CFF) makes up a meaningful share of the letters, else 'en'.
    Mixed text (Kannada with English crop names) counts as Kannada when at least 30% of letters are Kannada."""
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return "en"
    kn = sum(1 for ch in letters if "ಀ" <= ch <= "೿")
    return "kn" if kn / len(letters) >= 0.3 else "en"
