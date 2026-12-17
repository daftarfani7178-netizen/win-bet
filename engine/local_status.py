"""Read-only counts and sync state. Never reads accounts, API keys or raw payloads."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3


def report(root):
    root = Path(root)
    result = {'feed': 'not_found', 'fixtures': 0, 'historical_matches': 0, 'teams': 0,
              'latest_sync_utc': None, 'last_run_status': None, 'catalog_teams': 0,
              'catalog_logo_references': 0, 'countries_queried': 0, 'provider_countries': None}
    path = root / 'winbet-feed.sqlite3'
    if path.is_file():
        try:
            with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=5)) as db:
                db.execute('BEGIN')
                tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                for name in ('fixtures','historical_matches','teams'):
                    if name in tables:
                        result[name] = db.execute('SELECT count(*) FROM '+name).fetchone()[0]
                if 'sync_state' in tables:
                    row = db.execute('SELECT synced FROM sync_state WHERE id=1').fetchone()
                    if row:
                        stamp = datetime.fromisoformat(row[0])
                        if stamp.tzinfo is None:
                            raise ValueError('Naive timestamp')
                        result['latest_sync_utc'] = stamp.astimezone(timezone.utc).isoformat()
                        age = (datetime.now(timezone.utc)-stamp).total_seconds()
                        result['feed'] = 'fresh_cache' if 0 <= age <= 21600 else 'stale_or_future_cache'
                    else:
                        result['feed'] = 'not_synced'
                if 'operation_runs' in tables:
                    row = db.execute('SELECT status FROM operation_runs ORDER BY id DESC LIMIT 1').fetchone()
                    if row:
                        result['last_run_status'] = row[0] if row[0] in ('ok','failed','running','busy') else 'unknown'
        except (sqlite3.Error, ValueError, TypeError, OSError):
            result['feed'] = 'unreadable'
    catalog = root/'private'/'catalog'
    try:
        for filename, field in [('country-scope.json','provider_countries'),('catalog-progress.json','countries_queried')]:
            p = catalog/filename
            if p.is_file():
                value = json.loads(p.read_text(encoding='utf-8'))
                if isinstance(value,list) and all(isinstance(c,str) for c in value):
                    result[field] = len(set(value))
        p = catalog/'team-catalog.json'
        if p.is_file():
            records = json.loads(p.read_text(encoding='utf-8'))
            if isinstance(records,list):
                unique = {(r['provider'],r['id']):r for r in records}
                result['catalog_teams'] = len(unique)
                result['catalog_logo_references'] = sum(bool(r.get('logo')) for r in unique.values())
    except (OSError, ValueError, TypeError, KeyError):
        result['catalog_state'] = 'unreadable'
    result['note'] = 'Cache evidence only; no live API request, no credentials or personal data included.'
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    args = p.parse_args()
    print(json.dumps(report(args.root), indent=2))


if __name__ == '__main__':
    main()
