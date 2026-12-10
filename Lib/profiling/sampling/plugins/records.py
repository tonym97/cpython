"""Plugin event records: the wire format and the in-memory record buffer."""

import json
from dataclasses import dataclass, field

# Version of the helper wire protocol: one JSON object per line,
# ``{"v": 1, "plugin": id, "event_type": str, "payload": {...}}``. Records
# without ``v`` are version 1. Helpers write these lines on stdout and the
# binary sidecar stores them unchanged; encode_record and decode_record are
# the one definition of the format.
PROTOCOL_VERSION = 1


def make_record(plugin_id, event_type, payload):
    """The wire record for one event, as a dict."""
    return {"v": PROTOCOL_VERSION, "plugin": plugin_id,
            "event_type": event_type, "payload": payload}


def encode_record(plugin_id, event_type, payload):
    """One event as a wire-format line, without the newline."""
    return json.dumps(make_record(plugin_id, event_type, payload),
                      separators=(",", ":"))


def decode_record(line):
    """Parse a wire-format line; ``None`` for blank or malformed input."""
    line = line.strip()
    if not line:
        return None
    try:
        record = json.loads(line)
    except json.JSONDecodeError:
        return None
    return record if isinstance(record, dict) else None


@dataclass(frozen=True)
class PluginRecord:
    """One event from a plugin's helper.

    ``event_type`` and the shape of ``payload`` are defined by the plugin;
    the framework only reserves the ``health`` event type and the keys it
    writes into it (``helper``, ``returncode``, ``stderr_tail``, ``command``,
    ``notes``).
    """

    plugin_id: str
    event_type: str
    payload: dict = field(default_factory=dict)


class PluginRecordBuffer:
    """In-memory sink implementing the collector plugin event API.

    Used for collectors that have no plugin event handling of their own
    (every non-live, non-binary output format) and for summarising a binary
    profile's sidecar on replay. The buffer is bounded; records beyond the
    cap are counted in ``dropped``.
    """

    accepts_plugin_events = True
    accepts_sample_timestamp = False

    def __init__(self, max_records=2_000_000):
        self.records = []
        self.plugin_ids = []
        self.dropped = 0
        self._max_records = max_records

    def collect_plugin_event(self, plugin_id, event_type, payload):
        if plugin_id not in self.plugin_ids:
            self.plugin_ids.append(plugin_id)
        if len(self.records) >= self._max_records:
            self.dropped += 1
            return
        self.records.append(PluginRecord(plugin_id, event_type, payload))

    def by_plugin(self):
        """Records grouped by plugin id, in first-seen order."""
        groups = {plugin_id: [] for plugin_id in self.plugin_ids}
        for record in self.records:
            groups.setdefault(record.plugin_id, []).append(record)
        return groups

    def __len__(self):
        return len(self.records)

    def __iter__(self):
        return iter(self.records)
