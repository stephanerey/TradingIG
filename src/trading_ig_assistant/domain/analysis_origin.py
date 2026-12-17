"""Trigger of an analysis, independent of the broker's execution permissions."""
from enum import StrEnum


class AnalysisOrigin(StrEnum):
    MANUAL = "manual"
    AUTOMATIC = "automatic"
