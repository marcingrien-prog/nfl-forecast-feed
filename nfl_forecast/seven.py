"""Attach validated seven-way team selections, without changing probabilities."""
from datetime import datetime, timezone
from pathlib import Path
import json
import re

KEYS = ('v1', 'v4', 'v5', 'v6', 'v7', 'v8', 'v12')
PUBLIC = Path(__file__).resolve().parents[1] / 'public'

def attach(payload, folder=PUBLIC, now=None):
    now = now or datetime.now(timezone.utc)
    year, week = int(payload['season']), int(payload['week'])
    prefix = f'{year}_{week:02}'
    path = folder / 'seven' / (prefix + '.json')
    if not 1 <= week <= 18 or not path.is_file():
        return 0
    votes = json.loads(path.read_text(encoding='utf-8'))
    pending = []
    for game in payload['games']:
        if game.get('game_type', 'REG') != 'REG':
            continue
        away, home = game['away_team'], game['home_team']
        match = game['game_id']
        if (match != f'{prefix}_{away}_{home}' or away == home or
                not all(re.fullmatch('[A-Z]{2,3}', t) for t in (away,home))):
            raise ValueError('Mismatched fixture')
        row = votes.get(match)
        if row is None:
            continue
        if (not isinstance(row, dict) or set(row) != {'game_id', *KEYS} or
                row['game_id'] != match or any(row[k] not in (home,away) for k in KEYS)):
            raise ValueError('Invalid ballot for ' + match)
        if 'splot_seven_v1' in game or not game.get('kickoff_utc'):
            continue
        if datetime.fromisoformat(game['kickoff_utc'].replace('Z', '+00:00')) > now:
            pending.append((game,row))
    for game,row in pending:
        game['splot_seven_v1'] = row
    return len(pending)

if __name__ == '__main__':
    path = PUBLIC / 'forecast.json'
    payload = json.loads(path.read_text(encoding='utf-8'))
    count = attach(payload)
    if count:
        path.write_text(json.dumps(payload,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    print('Attached pregame ballots:',count)
