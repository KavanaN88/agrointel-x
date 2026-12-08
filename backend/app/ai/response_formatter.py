"""Farmer-friendly answer layout (what happened / why / what to do / how much / what next / when to check / confidence).
Built deterministically from the decision engine's own fields; sections with no data are left out rather than filled with filler.
An estimate is never worded as a guaranteed instruction."""
from __future__ import annotations

from typing import Optional

H = {
    "what": ("What happened", "ಏನಾಯಿತು"), "why": ("Why", "ಏಕೆ"), "do": ("What to do now", "ಈಗ ಏನು ಮಾಡಬೇಕು"), "how": ("How much", "ಎಷ್ಟು"),
    "next": ("What next", "ಮುಂದೇನು"), "check": ("Check again", "ಮತ್ತೆ ಯಾವಾಗ ನೋಡಬೇಕು"), "conf": ("Confidence", "ವಿಶ್ವಾಸಾರ್ಹತೆ"),
}
CONF = {"high": ("High", "ಹೆಚ್ಚು"), "moderate": ("Moderate", "ಮಧ್ಯಮ"), "low": ("Low", "ಕಡಿಮೆ"), "insufficient": ("Not enough information", "ಸಾಕಷ್ಟು ಮಾಹಿತಿ ಇಲ್ಲ")}


def seven(lg: str, *, what: Optional[str] = None, why: Optional[str] = None, do: Optional[str] = None, how: Optional[str] = None,
          nxt: Optional[str] = None, check: Optional[str] = None, conf: Optional[str] = None) -> str:
    i = 1 if lg == "kn" else 0
    parts = []
    for key, val in (("what", what), ("why", why), ("do", do), ("how", how), ("next", nxt), ("check", check),
                     ("conf", CONF.get(conf, (conf, conf))[i] if conf else None)):
        if val:
            parts.append(f"**{H[key][i]}**\n{val}")
    return "\n\n".join(parts)


def from_action(a: dict, lg: str, check: Optional[str], how: Optional[str] = None) -> str:
    return seven(lg, what=a["what"][lg], why=a["why"][lg], do=a["do"][lg], how=how, nxt=(a.get("when") or {}).get(lg) if isinstance(a.get("when"), dict) else None,
                 check=check, conf=a.get("confidence"))


def irrigation(view: dict, lg: str, check: Optional[str]) -> str:
    """Irrigation: the weekly estimate is a plan input, never a command to irrigate now."""
    how = None
    if view.get("status") == "ok" and view.get("needed") in ("plan", "soon", "check_first") and isinstance(view.get("volume_text"), dict):
        how = view["volume_text"].get(lg)
    w = view.get("window")
    nxt = None
    if w:
        nxt = (f"A dry, calm slot looks possible on {w['date']} (forecast)." if lg == "en" else f"{w['date']} ರಂದು ಒಣ, ಶಾಂತ ಸಮಯ ಸಿಗಬಹುದು (ಮುನ್ಸೂಚನೆ).")
    return seven(lg, what=view["headline"][lg], why=view.get("reason") if isinstance(view.get("reason"), str) else None, how=how, nxt=nxt, check=check, conf=view.get("confidence"))
