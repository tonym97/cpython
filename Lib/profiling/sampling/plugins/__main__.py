"""Python helper process for plugins without a native helper.

Started as ``python -m profiling.sampling.plugins --plugin <id>
--config-json <json>``. It instantiates the plugin with that config, runs
its ``run_helper`` and exits when it returns; the profiler's
``HelperProcess`` reports the exit to the collector as a ``health`` event.
"""

import argparse
import json
import sys

from .registry import make_plugin
from .records import encode_record


def _emitter(plugin_id):
    def emit(event_type, payload):
        print(encode_record(plugin_id, event_type, payload), flush=True)
    return emit


def main():
    parser = argparse.ArgumentParser(description="Plugin helper process")
    parser.add_argument("--plugin", required=True)
    parser.add_argument("--config-json", default="{}")
    args = parser.parse_args()

    try:
        config = json.loads(args.config_json)
    except json.JSONDecodeError:
        config = {}

    plugin = make_plugin(args.plugin, config)
    if plugin is None:
        _emitter(args.plugin)(
            "health", {"helper": "error", "notes": ["unknown plugin"]})
        sys.exit(2)
    emit = _emitter(plugin.plugin_id)
    try:
        plugin.run_helper(emit)
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        emit("health", {"helper": "error", "notes": [f"{type(exc).__name__}: {exc}"]})
        sys.exit(1)
    emit("health", {"helper": "finished"})


if __name__ == "__main__":
    main()
