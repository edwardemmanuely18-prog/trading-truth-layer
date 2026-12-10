"""Shared TTL reporting theme tokens. Domains may select approved variants later."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ReportTheme:
    name: str = "ttl-institutional"
    brand_name: str = "TRADING TRUTH LAYER"
    ink: str = "#17243A"
    muted: str = "#5C6878"
    accent: str = "#1D4ED8"
    accent_soft: str = "#EAF1FF"
    border: str = "#D9E0E8"
    surface: str = "#F4F6F9"
    paper: str = "#FFFFFF"
    success: str = "#18794E"
    warning: str = "#9A6700"
    risk: str = "#B42318"
    font_family: str = "Arial, Helvetica, sans-serif"
    heading_family: str = "Arial, Helvetica, sans-serif"


DEFAULT_THEME = ReportTheme()
