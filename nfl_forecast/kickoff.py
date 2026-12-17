"""Use the published schedule's Eastern kickoff time to export an instant."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo


def kickoff_utc(game):
    day, time = game.get("gameday"), game.get("gametime")
    if not day or not time:
        return ""
    try:
        kickoff = datetime.strptime(f"{day} {time}", "%Y-%m-%d %H:%M")
    except ValueError:
        return ""
    return kickoff.replace(tzinfo=ZoneInfo("America/New_York")).astimezone(timezone.utc).isoformat()

