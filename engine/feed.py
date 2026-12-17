"""Authorized football-data.org v4 sync; one UTC date window per request.
No demo fallback. Server-only credentials, atomic SQLite cache, crest metadata only.
"""
import argparse
import getpass
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
import threading
import time
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from engine.history import positive_id, normalized_matches
from engine.backtest import LeagueHistory

PROVIDER = 'football-data.org'
ROOT = Path(__file__).resolve().parents[1]
STATUSES = {'SCHEDULED','TIMED','IN_PLAY','PAUSED','FINISHED','SUSPENDED','POSTPONED','CANCELLED','AWARDED','LIVE'}

def utc(value):
    t = datetime.fromisoformat(value.replace('Z','+00:00'))
    if t.tzinfo is None: raise ValueError('Timestamp must have timezone')
    return t.astimezone(timezone.utc).isoformat()

def name(value):
    if not isinstance(value,str) or not value.strip() or len(value)>200: raise ValueError('Invalid name')
    return value.strip()

def crest(value):
    if not isinstance(value,str): return None
    u = urlsplit(value)
    return value if u.scheme=='https' and u.netloc=='crests.football-data.org' and re.fullmatch(r'/[A-Za-z0-9_.-]+\.(png|svg|webp|jpg)',u.path) and not u.query and not u.fragment else None

def dbpath():
    return Path(os.environ.get('WINBET_FEED_DB', ROOT/'winbet-feed.sqlite3'))

def normalize(payload):
    if not isinstance(payload,dict) or payload.get('error') or payload.get('errorCode') or payload.get('errors'): raise ValueError('Provider error')
    matches=payload.get('matches')
    if not isinstance(matches,list): raise ValueError('Missing matches')
    if len(matches)>10000: raise ValueError('Too many matches')
    result_count=payload.get('resultSet',{}).get('count')
    if result_count is not None and result_count!=len(matches): raise ValueError('Incomplete response')
    fixtures, teams, seen = [], {}, set()
    for m in matches:
        mid=positive_id(m['id']); comp=m['competition']; cid=positive_id(comp['id'])
        status=m['status']; kick=utc(m['utcDate']); updated=utc(m['lastUpdated'])
        if status not in STATUSES or mid in seen: raise ValueError('Invalid status or duplicate fixture')
        seen.add(mid)
        sides=[]
        for key in ('homeTeam','awayTeam'):
            t=m[key]
            if t.get('id') is None:  # not yet determined, do not invent a team
                sides.append(None); continue
            tid=positive_id(t['id']); sides.append(tid)
            teams[tid]=(tid,name(t['name']),crest(t.get('crest')))
        if sides[0] is not None and sides[0]==sides[1]: raise ValueError('Same team on both sides')
        score=m.get('score',{}).get('fullTime') or {}
        goals=[score.get(k) for k in ('home','away')]
        if any(g is not None and (type(g) is not int or g<0) for g in goals): raise ValueError('Invalid score')
        fixtures.append((mid,cid,name(comp['name']),kick,status,updated,*sides,*goals))
    # Keep history strict and exclude unknown teams.
    hist=normalized_matches({'matches':[m for m in matches if m['homeTeam'].get('id') is not None and m['awayTeam'].get('id') is not None]})
    return fixtures, list(teams.values()), hist

SCHEMA='''CREATE TABLE IF NOT EXISTS teams(id INTEGER PRIMARY KEY,name TEXT NOT NULL,crest TEXT);
CREATE TABLE IF NOT EXISTS fixtures(id INTEGER PRIMARY KEY,competition_id INTEGER,competition TEXT,kickoff TEXT,status TEXT,updated TEXT,home_id INTEGER,away_id INTEGER,home_goals INTEGER,away_goals INTEGER);
CREATE TABLE IF NOT EXISTS sync_state(id INTEGER PRIMARY KEY CHECK(id=1),synced TEXT,date_from TEXT,date_to TEXT);
CREATE TABLE IF NOT EXISTS historical_matches(provider TEXT NOT NULL,fixture_id INTEGER NOT NULL,competition_id INTEGER NOT NULL,kickoff_utc TEXT NOT NULL,home_id INTEGER NOT NULL,away_id INTEGER NOT NULL,home_goals INTEGER NOT NULL,away_goals INTEGER NOT NULL,PRIMARY KEY(provider,fixture_id));'''

def bounds(start,end):
    a,b=date.fromisoformat(start),date.fromisoformat(end)
    if not 0 <= (b-a).days <= 30: raise ValueError('Date window must be 1–31 days')
    return a,b

def store(db,payload,start,end,now=None):
    a,b=bounds(start,end)
    fixtures,teams,hist=normalize(payload)
    if any(not a<=datetime.fromisoformat(f[3]).date()<=b for f in fixtures): raise ValueError('Fixture outside requested UTC window')
    stamp=(now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
    db.executescript(SCHEMA)
    with db:
        db.execute('BEGIN IMMEDIATE')
        for row in hist:
            old=db.execute('SELECT * FROM historical_matches WHERE provider=? AND fixture_id=?',row[:2]).fetchone()
            if old is not None and tuple(old)!=row: raise ValueError('Conflicting historical result; review required')
            db.execute('INSERT OR IGNORE INTO historical_matches VALUES (?,?,?,?,?,?,?,?)',row)
        # Keep catalog/history across windows; replace the current fixture snapshot as a unit.
        db.executemany('INSERT INTO teams VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,crest=excluded.crest',teams)
        db.execute('DELETE FROM fixtures')
        db.executemany('INSERT INTO fixtures VALUES (?,?,?,?,?,?,?,?,?,?)',fixtures)
        db.execute('INSERT OR REPLACE INTO sync_state VALUES (1,?,?,?)',(stamp,start,end))
    return len(fixtures)

# In-process limiter: one request every 6.1s by default (free plan).
# Run only one authorized sync worker per credential; quotas can be shared.
_request_lock = threading.Lock()
_next_request = 0.0

def quota_delay(headers, status=None):
    def seconds(value):
        try:
            n=int(value)
            return n if n>=0 else None
        except (TypeError, ValueError): return None
    reset=seconds(headers.get('X-RequestCounter-Reset'))
    remaining=seconds(headers.get('X-Requests-Available-Minute'))
    if remaining is None: remaining=seconds(headers.get('X-RequestsAvailable'))
    retry=seconds(headers.get('Retry-After'))
    delay=6.1
    if remaining==0 or status==429:
        delay=max(delay,(reset if reset is not None else 60)+1)
    if retry is not None: delay=max(delay,retry+1)
    elif headers.get('Retry-After'): delay=max(delay,60)
    return delay

def fetch(start,end,key):
    global _next_request
    _, last = bounds(start,end)
    if not key: raise RuntimeError('FOOTBALL_DATA_TOKEN is required')
    # Internal date bounds are inclusive; Football-Data v4 dateTo is exclusive.
    req=Request('https://api.football-data.org/v4/matches?'+urlencode({'dateFrom':start,'dateTo':str(last+timedelta(days=1))}),headers={'Accept':'application/json'})
    req.add_unredirected_header('X-Auth-Token',key)
    with _request_lock:
        time.sleep(max(0,_next_request-time.monotonic()))
        try:
            with urlopen(req,timeout=25) as r:
                _next_request=time.monotonic()+quota_delay(r.headers)
                raw=r.read(12_000_001)
        except HTTPError as e:
            _next_request=time.monotonic()+quota_delay(e.headers or {},e.code)
            raise RuntimeError(f'Provider HTTP {e.code}; cache preserved; respect Retry-After and quota') from None
        except OSError:
            _next_request=time.monotonic()+6.1
            raise RuntimeError('Provider network failure; cache preserved') from None
    if len(raw)>12_000_000: raise ValueError('Response too large')
    return json.loads(raw)

def snapshot(path,now=None):
    empty={'provider':PROVIDER,'state':'not_synced','teams':0,'logos':0,'history':0,'fixtures':[],'synced_at':None}
    if not path.exists(): return empty
    now=now or datetime.now(timezone.utc)
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        db.execute('BEGIN')
        state=db.execute('SELECT synced,date_from,date_to FROM sync_state WHERE id=1').fetchone()
        if not state: return empty
        stamp,start,end=state
        counts=db.execute('SELECT count(*),count(crest) FROM teams').fetchone()
        history=db.execute('SELECT count(*) FROM historical_matches').fetchone()[0]
        rows=db.execute('''SELECT f.id,f.competition_id,f.competition,f.kickoff,f.status,f.updated,f.home_id,f.away_id,h.name,a.name,f.home_goals,f.away_goals FROM fixtures f LEFT JOIN teams h ON f.home_id=h.id LEFT JOIN teams a ON f.away_id=a.id ORDER BY f.kickoff,f.id''').fetchall()
        fixtures=[]
        for fid,cid,comp,kick,status,updated,hid,aid,hn,an,hg,ag in rows:
            probability=None
            # Experimental model only for future, timed fixtures with sufficient prior data.
            if status=='TIMED' and hid and aid and datetime.fromisoformat(kick)>now and now-datetime.fromisoformat(stamp)<=timedelta(hours=6):
                cutoff=(min(now,datetime.fromisoformat(kick))-timedelta(hours=24)).isoformat()
                hist=db.execute('SELECT * FROM historical_matches WHERE provider=? AND competition_id=? AND kickoff_utc<=? ORDER BY kickoff_utc',(PROVIDER,cid,cutoff))
                league=LeagueHistory()
                for r in hist: league.add(r)
                if league.n>=30 and league.home[hid][0]>=5 and league.away[aid][0]>=5:
                    probability=league.probabilities(hid,aid)
            fixtures.append(dict(id=fid,competition=comp,kickoff=kick,status=status,updated=updated,home=hn,away=an,home_id=hid,away_id=aid,score=[hg,ag],experimental_probability=probability))
        return dict(provider=PROVIDER,state='stale' if now-datetime.fromisoformat(stamp)>timedelta(hours=6) else 'cached',teams=counts[0],logos=counts[1],history=history,fixtures=fixtures,synced_at=stamp,date_from=start,date_to=end)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); today=datetime.now(timezone.utc).date()
    p.add_argument('--from',dest='start',default=str(today-timedelta(days=1)));p.add_argument('--to',dest='end',default=str(today+timedelta(days=1)))
    p.add_argument('--db',type=Path,default=dbpath());p.add_argument('--authorized',action='store_true',help='Confirm provider terms/data rights for this use')
    p.add_argument('--prompt',action='store_true',help='Prompt for token without storing it')
    args=p.parse_args()
    if not args.authorized: p.error('Verify data rights before syncing; then pass --authorized')
    try:
        key=os.environ.get('FOOTBALL_DATA_TOKEN')
        if args.prompt and not key: key=getpass.getpass('Football-Data API token (hidden): ')
        payload=fetch(args.start,args.end,key)
        with closing(sqlite3.connect(args.db)) as db: print(f'{store(db,payload,args.start,args.end)} fixtures synced')
    except (ValueError,RuntimeError,OSError,KeyError,TypeError) as e: p.exit(1,f'Sync failed: {e}\n')
