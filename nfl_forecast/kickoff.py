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


def is_upcoming(game, snapshot):
    """Use one frozen instant throughout a run, including replayed snapshots."""
    if game.get("home_score") or game.get("away_score"):
        return False
    kickoff = kickoff_utc(game)
    if kickoff:
        return datetime.fromisoformat(kickoff) > snapshot
    # Matchups without a confirmed time can still be announced in advance.
    day = game.get("gameday") or ""
    return bool(day) and day >= snapshot.astimezone(ZoneInfo("America/New_York")).date().isoformat()
