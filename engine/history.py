"""Import authorized football-data.org v4 historical league results, not demo odds."""
import argparse
import json
import sqlite3
from datetime import datetime, timezone
from contextlib import closing
from pathlib import Path


def positive_id(value):
    if type(value) is not int or value < 1:
        raise ValueError('Invalid provider ID')
    return value


def normalized_matches(payload):
    """Only completed regular-season regulation matches; fail on malformed rows."""
    if not isinstance(payload.get('matches'), list):
        raise ValueError('Missing matches array')
    rows = []
    for m in payload['matches']:
        if m.get('status') != 'FINISHED' or m.get('stage') != 'REGULAR_SEASON':
            continue
        score = m['score']
        if score.get('duration') != 'REGULAR':
            continue
        h, a = (score['fullTime'][k] for k in ('home', 'away'))
        if any(type(v) is not int or v < 0 for v in (h,a)):
            raise ValueError('Invalid final score')
        kick = datetime.fromisoformat(m['utcDate'].replace('Z','+00:00'))
        if kick.tzinfo is None:
            raise ValueError('Kickoff must include timezone')
        home, away = (positive_id(m[k]['id']) for k in ('homeTeam','awayTeam'))
        if home == away:
            raise ValueError('Same team on both sides')
        rows.append(('football-data.org',positive_id(m['id']),positive_id(m['competition']['id']),kick.astimezone(timezone.utc).isoformat(),home,away,h,a))
    return rows


def ingest(db, payload):
    rows = normalized_matches(payload)
    with db:
        db.execute('''CREATE TABLE IF NOT EXISTS historical_matches (
            provider TEXT NOT NULL, fixture_id INTEGER NOT NULL, competition_id INTEGER NOT NULL,
            kickoff_utc TEXT NOT NULL, home_id INTEGER NOT NULL, away_id INTEGER NOT NULL,
            home_goals INTEGER NOT NULL, away_goals INTEGER NOT NULL,
            PRIMARY KEY(provider,fixture_id))''')
        for row in rows:
            old = db.execute('SELECT * FROM historical_matches WHERE provider=? AND fixture_id=?',row[:2]).fetchone()
            if old is not None and tuple(old) != row:
                raise ValueError(f'Conflicting historical record: {row[1]}; review before correcting')
            db.execute('INSERT OR IGNORE INTO historical_matches VALUES (?,?,?,?,?,?,?,?)',row)
    return len(rows)


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('payload',type=Path,help='Locally saved JSON with appropriate data rights')
    parser.add_argument('--db',type=Path,default=Path('winbet-history.sqlite3'))
    args=parser.parse_args()
    with closing(sqlite3.connect(args.db)) as db:
        print(f'{ingest(db,json.loads(args.payload.read_text()))} eligible rows processed; duplicates ignored')
