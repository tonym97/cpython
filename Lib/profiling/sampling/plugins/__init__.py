"""Plugin framework for the sampling profiler.

Plugins add an external data source (a GPU, a system counter, a network
stack) next to the CPU profile: a helper process emits events while the
target runs, and the plugin renders them as a live TUI panel, a text summary
or Firefox Profiler tracks.

This package exports what a plugin author uses. ``base.py`` documents the
plugin API and ``README.md`` the architecture; the profiler's own parts
(``registry``, ``helper_process``, ``chunks``, ``replay``, ``summary``) are
imported from their modules.
"""

from .base import SamplingPlugin
from .gecko import (
    GECKO_FIELD_FORMATS,
    GECKO_GRAPH_COLORS,
    GeckoContribution,
    GeckoGraph,
    GeckoGraphPoint,
    GeckoMarker,
    GeckoSeries,
    GeckoTrack,
    PluginClock,
)
from .panel import PluginPanel, Segment, frame_location, iter_thread_frames, line_text
from .records import PROTOCOL_VERSION, PluginRecord

__all__ = (
    "GECKO_FIELD_FORMATS",
    "GECKO_GRAPH_COLORS",
    "PROTOCOL_VERSION",
    "GeckoContribution",
    "GeckoGraph",
    "GeckoGraphPoint",
    "GeckoMarker",
    "GeckoSeries",
    "GeckoTrack",
    "PluginClock",
    "PluginPanel",
    "PluginRecord",
    "SamplingPlugin",
    "Segment",
    "frame_location",
    "iter_thread_frames",
    "line_text",
)
