"""Resumable, quota-bounded collection of API-Football team metadata, not image rights."""
import argparse
import getpass
import json
import os
from pathlib import Path
import re
import time
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener
from engine.provider_check import NoRedirect
from engine.feed import ROOT


def read_json(path, default):
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    tmp.replace(path)


def request(endpoint, params, key):
    if endpoint not in ('teams/countries', 'teams') or not key:
        raise ValueError('Authorized API key required')
    url = 'https://v3.football.api-sports.io/' + endpoint
    if params:
        url += '?' + urlencode(params)
    req = Request(url, headers={'x-apisports-key': key, 'Accept': 'application/json'})
    with build_opener(NoRedirect()).open(req, timeout=25) as response:
        raw = response.read(25_000_001)
        remaining = response.headers.get('x-ratelimit-requests-remaining')
        minute = response.headers.get('x-ratelimit-remaining')
    if len(raw) > 25_000_000:
        raise ValueError('Response too large')
    data = json.loads(raw)
    return data, int(remaining) if remaining is not None else None, int(minute) if minute is not None else None


def rows(payload):
    if not isinstance(payload, dict) or payload.get('errors') or not isinstance(payload.get('response'), list):
        raise ValueError('Provider rejected request')
    response = payload['response']
    if payload.get('results') != len(response) or payload.get('paging', {}).get('total') != 1:
        raise ValueError('Incomplete or paginated response; review required')
    return response


def normalize_team(item, country):
    t = item['team']
    tid, name = t['id'], t['name']
    if type(tid) is not int or tid < 1 or not isinstance(name, str) or not name.strip() or t['country'] != country or type(t['national']) is not bool:
        raise ValueError('Invalid or mismatched team')
    logo = t.get('logo')
    if not isinstance(logo, str):
        logo = None
    else:
        u = urlsplit(logo)
        if u.scheme != 'https' or not re.fullmatch(r'media(?:-[1-9][0-9]*)?\.api-sports\.io', u.netloc) or u.path != f'/football/teams/{tid}.png' or u.query or u.fragment:
            logo = None
    return dict(provider='api-football', id=tid, name=name.strip(), country=country, national=t['national'], logo=logo)


def sync(directory, key, limit=10, fetcher=request, sleeper=time.sleep):
    if type(limit) is not int or not 1 <= limit <= 30:
        raise ValueError('Country limit must be 1–30')
    directory = Path(directory)
    catalog = directory / 'team-catalog.json'
    scope = directory / 'country-scope.json'
    progress = directory / 'catalog-progress.json'
    existing = read_json(catalog, [])
    if not isinstance(existing, list):
        raise ValueError('Invalid existing catalog')
    known = {(r['provider'], r['id']): r for r in existing}
    if len(known) != len(existing):
        raise ValueError('Duplicate existing IDs; audit before sync')
    done = set(read_json(progress, []))
    empty_path = directory / 'catalog-empty.json'
    empty = set(read_json(empty_path, []))
    countries = read_json(scope, None)
    calls = processed = 0
    remaining = minute = None
    state = 'ok'
    if countries is None:
        payload, remaining, minute = fetcher('teams/countries', {}, key)
        calls += 1
        countries = sorted({r['name'].strip() for r in rows(payload) if isinstance(r.get('name'), str) and r['name'].strip()})
        if not countries:
            raise ValueError('No countries returned')
        write_json(scope, countries)
    if not isinstance(countries, list) or not countries or any(not isinstance(c, str) or not c.strip() for c in countries):
        raise ValueError('Invalid country scope')
    for country in countries:
        if country in done or country in empty:
            continue
        if processed >= limit:
            break
        # Reserve 10 daily calls for other work; stop when a known quota is low.
        if (remaining is not None and remaining <= 10) or (minute is not None and minute <= 1):
            state = 'quota_pause'
            break
        if calls:
            sleeper(6.1)
        payload, remaining, minute = fetcher('teams', {'country': country}, key)
        calls += 1
        batch = [normalize_team(r, country) for r in rows(payload)]
        ids = {r['id'] for r in batch}
        if len(ids) != len(batch):
            raise ValueError('Duplicate team IDs in response')
        if not batch:
            empty.add(country)
            write_json(empty_path, sorted(empty))
            processed += 1
            continue
        for r in batch:
            previous = known.get((r['provider'], r['id']))
            if previous and previous['country'] != country:
                raise ValueError('Conflicting provider team ID')
        for r in batch:
            known[(r['provider'], r['id'])] = r
        # Write the catalog before marking a country done: interruption can safely replay it.
        write_json(catalog, list(known.values()))
        done.add(country)
        write_json(progress, sorted(done))
        processed += 1
    return dict(state=state, requests=calls, countries_processed=processed,
                countries_completed=len(done.intersection(countries)), countries_empty=len(empty.intersection(countries)), countries_available=len(countries),
                teams=len(known), logo_references=sum(bool(r.get('logo')) for r in known.values()),
                artwork_downloaded=False, global_coverage_verified=False)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--authorized', action='store_true')
    p.add_argument('--limit', type=int, default=10)
    p.add_argument('--directory', type=Path, default=ROOT/'private'/'catalog')
    args = p.parse_args()
    if not args.authorized:
        p.error('Confirm data rights before using --authorized')
    key = os.environ.get('API_FOOTBALL_KEY') or getpass.getpass('API-Football key (hidden): ')
    try:
        print(json.dumps(sync(args.directory, key, args.limit)))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({'state': 'stopped', 'reason': type(exc).__name__, 'completed_countries_preserved': True}))
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
