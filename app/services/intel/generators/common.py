"""Shared helpers for deterministic artifact rendering."""

from __future__ import annotations

import re
from typing import Any

from app.services.intel.nlp import COLOR_HEX

DEFAULT_PRIMARY = "#0F766E"
NEUTRALS = {"white", "black", "grey", "gray", "cream", "beige"}


def _hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _rgb_to_hex(rgb: tuple[float, float, float]) -> str:
    return "#" + "".join(f"{max(0, min(255, int(round(c)))):02X}" for c in rgb)


def mix(h1: str, h2: str, t: float) -> str:
    a, b = _hex_to_rgb(h1), _hex_to_rgb(h2)
    return _rgb_to_hex(tuple(a[i] + (b[i] - a[i]) * t for i in range(3)))


def luminance(h: str) -> float:
    r, g, b = (c / 255 for c in _hex_to_rgb(h))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4  # noqa: E731
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def color_hex(name_or_hex: str) -> str | None:
    s = (name_or_hex or "").strip().lower()
    if re.fullmatch(r"#?[0-9a-f]{6}", s):
        return "#" + s.lstrip("#").upper()
    return COLOR_HEX.get(s)


def palette(colors: list[str] | None, theme: str = "light") -> dict[str, str]:
    """Brand colours → full UI palette. Neutral colours (white/black) set the background."""
    colors = [c for c in (colors or []) if color_hex(c)]
    chromatic = [c for c in colors if c.lower() not in NEUTRALS]
    primary = color_hex(chromatic[0]) if chromatic else DEFAULT_PRIMARY
    accent = color_hex(chromatic[1]) if len(chromatic) > 1 else mix(primary, "#FFFFFF", 0.35)
    dark = theme == "dark" or ("black" in [c.lower() for c in colors] and "white" not in [c.lower() for c in colors])
    if dark:
        bg, surface, text, muted, border = "#0B1220", "#121B2E", "#E5E7EB", "#A3ADC2", "#24304A"
        if luminance(primary) < 0.08:
            primary = mix(primary, "#FFFFFF", 0.35)
    else:
        bg = "#FFFFFF"
        surface = mix(primary, "#FFFFFF", 0.94)
        text, muted, border = "#0F172A", "#475569", mix(primary, "#FFFFFF", 0.82)
    return {
        "primary": primary,
        "primary_dark": mix(primary, "#000000", 0.28),
        "on_primary": "#FFFFFF" if luminance(primary) < 0.45 else "#111111",
        "accent": accent,
        "bg": bg,
        "surface": surface,
        "text": text,
        "muted": muted,
        "border": border,
        "is_dark": "1" if dark else "",
    }


KEEP_CAPS = {"Dubai", "Abu", "India", "English", "Arabic", "Hindi", "Monday", "Friday", "January"}


def lower_first(s: Any) -> str:
    """“University students” → “university students”; keeps EcoLoop / QR-based / Dubai."""
    s = str(s or "").strip().rstrip(".")
    if not s:
        return s
    head = s.split()[0].split("-")[0]
    if re.fullmatch(r"[A-Z][a-z]+", head) and head not in KEEP_CAPS:
        return s[0].lower() + s[1:]
    return s


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (s or "deliverable").lower()).strip("-")[:40] or "deliverable"


def present(fields: dict[str, Any], key: str) -> bool:
    v = fields.get(key)
    if isinstance(v, (list, dict)):
        return len(v) > 0
    return bool(str(v or "").strip())


def numeric_metrics(metrics: list[str]) -> list[tuple[str, float, str]]:
    out = []
    for m in metrics or []:
        mm = re.search(r"(\d+(?:\.\d+)?)\s*(%|percent)?", m)
        if not mm:
            continue
        unit = "%" if mm.group(2) else ""
        label = re.sub(r"\s+", " ", m.replace(mm.group(0), "").strip(" .:-"))[:40] or m[:40]
        out.append((label, float(mm.group(1)), unit))
    return out
