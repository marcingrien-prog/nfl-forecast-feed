"""Read editorial observations verified for an upcoming NFL game."""

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit


_GAME_ID = re.compile(r"[0-9]{4}_[0-9]{2}_[A-Z]{2,3}_[A-Z]{2,3}")
_FIELDS = frozenset({"text", "source_label", "source_url", "published_utc", "verified_utc"})


def _utc(value):
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("An aware timestamp is required for editorial context")
    return value.astimezone(timezone.utc)


def _timestamp(value):
    if not isinstance(value, str):
        raise ValueError("Editorial timestamps must be ISO 8601 strings")
    return _utc(datetime.fromisoformat(value))


def _source_url(value):
    if (not isinstance(value, str) or len(value) > 2048
            or any(char.isspace() or ord(char) < 32 for char in value)
            or "\\" in value):
        raise ValueError("Invalid editorial source URL")
    parts = urlsplit(value)
    if (parts.scheme != "https" or not parts.hostname or parts.username is not None
            or parts.password is not None or parts.port is not None):
        raise ValueError("An HTTPS source URL without credentials or a port is required")
    return value


def context_for(root, game_id, *, now, kickoff):
    """Return up to two manually verified, source-linked facts for this game.

    Kickoff comes from the schedule. A missing kickoff precludes publication.
    A source is eligible only when its saved verification predates kickoff and
    has already happened at the time of this export.
    """
    if kickoff is None or not isinstance(game_id, str) or not _GAME_ID.fullmatch(game_id):
        return []
    now = _utc(now)
    if now >= _utc(kickoff):
        return []
    path = Path(root) / "editorial_context.json"
    if not path.is_file():
        return []
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise ValueError("Unsupported editorial context schema")
    games = payload.get("games")
    if not isinstance(games, dict):
        raise ValueError("Editorial games must be keyed by game ID")
    rows = games.get(game_id, [])
    if not isinstance(rows, list) or len(rows) > 2:
        raise ValueError("A game must have at most two editorial observations")

    result = []
    for row in rows:
        if not isinstance(row, dict) or row.keys() != _FIELDS:
            raise ValueError("Invalid editorial observation fields")
        text, label = row["text"], row["source_label"]
        if not isinstance(text, str) or not text.strip() or len(text) > 600:
            raise ValueError("Invalid editorial observation text")
        if not isinstance(label, str) or not label.strip() or len(label) > 80:
            raise ValueError("Invalid editorial source label")
        url = _source_url(row["source_url"])
        published = _timestamp(row["published_utc"])
        verified = _timestamp(row["verified_utc"])
        if published > verified:
            raise ValueError("A source cannot be verified before publication")
        if verified <= now:
            result.append({
                "text": text.strip(), "source_label": label.strip(), "source_url": url,
                "published_utc": published.isoformat().replace("+00:00", "Z"),
            })
    return result

