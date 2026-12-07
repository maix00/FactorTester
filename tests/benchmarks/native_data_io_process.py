"""Run the isolated Data I/O service and save its own RSS high-water mark."""

import json
import resource
import signal
import sys
from pathlib import Path

from server.data_io.service import main


def _terminate(_signal, _frame):
    raise SystemExit(0)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, _terminate)
    try:
        main()
    finally:
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        if sys.platform.startswith("linux"):
            peak *= 1024
        Path(sys.argv[1]).write_text(json.dumps({"peak_rss_bytes": int(peak)}), encoding="utf-8")
