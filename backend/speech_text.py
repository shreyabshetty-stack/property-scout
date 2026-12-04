"""Turn chat text into text that sounds natural when spoken by a TTS voice.

Chat replies are written for reading ("₹35,000/mo", "2BHK", "(blr-012)", "446m"). Read
literally these come out robotic or letter-by-letter, so every TTS provider gets this
spoken form instead. The on-screen text is unchanged.
"""

from __future__ import annotations

import re

_REPLACEMENTS: list[tuple[re.Pattern[str], str]] = [
    # Citations and markdown never belong in speech.
    (re.compile(r"\s*\[[^\]]+\]"), ""),
    (re.compile(r"[*#_`]"), ""),
    # Listing IDs in parentheses are for the screen: "Monalisa Apartments (blr-012)" -> "Monalisa Apartments".
    (re.compile(r"\s*\((?:blr|owner)-[0-9a-z]+\)", re.I), ""),
    (re.compile(r"\b(?:blr|owner)-0*(\d+)\b", re.I), r"listing \1"),
    # Money: "₹35,000/mo" -> "35,000 rupees a month".
    (re.compile(r"₹\s?(\d(?:[\d,]*\d)?(?:\.\d+)?)\s*(?:/\s?mo(?:nth)?|per month|a month)\b", re.I), r"\1 rupees a month"),
    (re.compile(r"₹\s?(\d(?:[\d,]*\d)?(?:\.\d+)?)"), r"\1 rupees"),
    (re.compile(r"\bINR\b"), "rupees"),
    (re.compile(r"\b(\d+)\s?k\b", re.I), r"\1 thousand"),
    # Homes: "2BHK" -> "2 B H K".
    (re.compile(r"\b(\d)\s?-?\s?BHK\b", re.I), r"\1 B H K"),
    (re.compile(r"\bBHK\b", re.I), "B H K"),
    # Distances and times.
    (re.compile(r"~\s?"), "about "),
    (re.compile(r"\b(\d+(?:\.\d+)?)\s?km\b", re.I), r"\1 kilometres"),
    (re.compile(r"\b(\d+)\s?m\b"), r"\1 metres"),
    (re.compile(r"\b(\d+)\s?min\b", re.I), r"\1 minutes"),
    (re.compile(r"\b(\d{1,2}):00\s?(AM|PM)\b", re.I), r"\1 \2"),
    (re.compile(r"\bAM\b"), "A M"),
    (re.compile(r"\bPM\b"), "P M"),
    # Abbreviations.
    (re.compile(r"\bOSM\b"), "OpenStreetMap"),
    (re.compile(r"\bHSR\b"), "H S R"),
    (re.compile(r"\be\.g\.", re.I), "for example"),
    (re.compile(r"\bi\.e\.", re.I), "that is"),
    (re.compile(r"\bapprox\.", re.I), "about"),
    (re.compile(r"\s&\s"), " and "),
]

_CONFIRMATION_CODE = re.compile(r"\bPS-(\d{4})-([0-9A-F]{4})\b")


def _spell_code(match: re.Match[str]) -> str:
    """'PS-2026-F173' -> 'P S 2026, F 1 7 3' so the code can be written down."""
    return f"P S {match.group(1)}, {' '.join(match.group(2))}"


def to_speech_text(text: str) -> str:
    out = _CONFIRMATION_CODE.sub(_spell_code, text)
    for pattern, repl in _REPLACEMENTS:
        out = pattern.sub(repl, out)
    out = re.sub(r"\s+([.,;:!?])", r"\1", out)
    return re.sub(r"\s{2,}", " ", out).strip()
