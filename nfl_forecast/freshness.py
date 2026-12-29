"""A same-day file is fresh only while it still covers future kickoffs."""
import json
from datetime import datetime, timezone
from pathlib import Path


def refresh_due(public, now):
    try:
        feed = json.loads((public / "forecast.json").read_text(encoding="utf-8"))
        status = json.loads((public / "status.json").read_text(encoding="utf-8"))
        stamp = datetime.fromisoformat(feed["source_retrieved_utc"])
        if (not status["forecast_published"] or status.get("pending_previous_results")
                or status.get("pending_play_by_play")
                or stamp > now or stamp.astimezone(timezone.utc).date() != now.date()):
            return True
        return not any(datetime.fromisoformat(g["kickoff_utc"]) > now for g in feed["games"])
    except (OSError, KeyError, TypeError, ValueError):
        return True


if __name__ == "__main__":
    import os
    due = os.environ.get("GITHUB_EVENT_NAME") != "schedule" or refresh_due(
        Path("public"), datetime.now(timezone.utc))
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        print("due=" + str(due).lower(), file=out)
