"""Rule-based + AI-assisted photo categorizer.

First pass: detect category from file path using known folder patterns.
Second pass (optional): ask Ollama to suggest a category from the thumbnail.
"""
import re
from pathlib import Path
from typing import Optional

# (regex pattern, category name)  — checked in order, first match wins
_PATH_RULES: list[tuple[str, str]] = [
    (r"[/\\]Screenshots?[/\\]",         "Screenshot"),
    (r"[/\\]WhatsApp[/\\]",             "WhatsApp"),
    (r"[/\\]Telegram[/\\]",             "Telegram"),
    (r"[/\\]Instagram[/\\]",            "Instagram"),
    (r"[/\\]Snapchat[/\\]",             "Snapchat"),
    (r"[/\\]Signal[/\\]",               "Signal"),
    (r"[/\\]Facebook[/\\]",             "Facebook"),
    (r"[/\\]TikTok[/\\]",               "TikTok"),
    (r"[/\\]DCIM[/\\]Camera[/\\]",      "Fotocamera"),
    (r"[/\\]DCIM[/\\]",                 "Fotocamera"),
    (r"[/\\]Downloads?[/\\]",           "Download"),
    (r"[/\\]Pictures[/\\]",             "Immagini"),
]

# Filename-prefix rules (lower-case)
_NAME_RULES: list[tuple[str, str]] = [
    ("screenshot_",  "Screenshot"),
    ("screenshot-",  "Screenshot"),
    ("img_",         "Fotocamera"),
    ("dsc",          "Fotocamera"),
    ("wp_",          "WhatsApp"),
]

# Default colors to use when auto-creating a category
CAT_COLORS: dict[str, str] = {
    "Screenshot":  "#8b5cf6",
    "WhatsApp":    "#22c55e",
    "Telegram":    "#3b82f6",
    "Instagram":   "#e11d48",
    "Snapchat":    "#eab308",
    "Signal":      "#0ea5e9",
    "Facebook":    "#3b82f6",
    "TikTok":      "#f43f5e",
    "Fotocamera":  "#f59e0b",
    "Download":    "#6366f1",
    "Immagini":    "#ec4899",
}


def guess_category_from_path(file_path: str) -> Optional[str]:
    """Return a category name inferred from the file path/name, or None."""
    for pattern, cat in _PATH_RULES:
        if re.search(pattern, file_path, re.IGNORECASE):
            return cat

    name = Path(file_path).name.lower()
    for prefix, cat in _NAME_RULES:
        if name.startswith(prefix):
            return cat

    return None
