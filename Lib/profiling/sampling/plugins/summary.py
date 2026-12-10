"""Text summary of plugin events.

Collectors without plugin event handling of their own (pstats, flamegraph,
collapsed stacks, heatmap, JSONL) produce a CPU-only artifact, so the
sampler gathers plugin events in a ``PluginRecordBuffer`` and the CLI
prints ``summary_lines`` after the CPU output. ``replay`` into one of those
formats summarises the binary profile's sidecar the same way. Each plugin
turns its own records into lines through ``SamplingPlugin.summarize``;
plugins that return ``None`` get a generic event count.
"""

import collections

from .registry import make_plugin
from .records import PluginRecordBuffer


def _generic_summary(records):
    counts = collections.Counter(record.event_type for record in records)
    detail = ", ".join(f"{kind}: {count}" for kind, count in sorted(counts.items()))
    return [f"{len(records)} events ({detail})"]


def summary_lines(buffer):
    """Summary of a ``PluginRecordBuffer``, one section per plugin."""
    if not isinstance(buffer, PluginRecordBuffer) or not buffer:
        return []
    lines = []
    for plugin_id, records in buffer.by_plugin().items():
        if not records:
            continue
        plugin = make_plugin(plugin_id)
        body = plugin.summarize(records) if plugin is not None else None
        if body is None:
            body = _generic_summary(records)
        lines.append(f"Plugin [{plugin_id}]")
        lines.extend("  " + line for line in body)
    if buffer.dropped:
        lines.append(f"  {buffer.dropped} events dropped (buffer full)")
    return lines
