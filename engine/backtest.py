"""Chronological evaluation of a simple football score model on imported results.
No odds, wagering decisions, or claims of future accuracy. Standard library only.
"""
import argparse
from collections import defaultdict, deque
from datetime import datetime, timedelta
from itertools import groupby
from math import log
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from engine.predict import predict


def outcome(h, a):
    return 0 if h > a else 1 if h == a else 2


class LeagueHistory:
    def __init__(self):
        self.n = self.h = self.a = 0
        self.home = defaultdict(lambda: [0, 0, 0])
        self.away = defaultdict(lambda: [0, 0, 0])
        self.counts = [0, 0, 0]

    def add(self, row):
        _, _, _, _, home, away, h, a = row
        self.n += 1
        self.h += h
        self.a += a
        for stats, scored, conceded in [(self.home[home], h, a), (self.away[away], a, h)]:
            stats[0] += 1
            stats[1] += scored
            stats[2] += conceded
        self.counts[outcome(h, a)] += 1

    def rates(self, home, away):
        # Shrink sparse team records toward the earlier league averages.
        hmean = (self.h + 5 * 1.4) / (self.n + 5)
        amean = (self.a + 5 * 1.1) / (self.n + 5)
        hn, hs, hc = self.home[home]
        an, asc, ac = self.away[away]
        prior = 8
        hr = ((hs + prior * hmean) / (hn + prior) + (ac + prior * hmean) / (an + prior)) / 2
        ar = ((asc + prior * amean) / (an + prior) + (hc + prior * amean) / (hn + prior)) / 2
        return min(10, max(.05, hr)), min(10, max(.05, ar))

    def probabilities(self, home, away):
        p = predict(*self.rates(home, away))
        return [p[k] for k in ('home', 'draw', 'away')]


def metrics(records):
    if not records:
        return {'matches': 0, 'accuracy': None, 'log_loss': None, 'brier': None}
    n = len(records)
    return {'matches': n,
            'accuracy': sum(max(range(3), key=lambda i: p[i]) == y for p, y in records) / n,
            'log_loss': -sum(log(max(1e-15, p[y])) for p, y in records) / n,
            'brier': sum(sum((v - (i == y)) ** 2 for i, v in enumerate(p)) for p, y in records) / n}


def evaluate(db, min_history=30):
    if min_history < 1:
        raise ValueError('min_history must be positive')
    rows = db.execute('SELECT provider,fixture_id,competition_id,kickoff_utc,home_id,away_id,home_goals,away_goals FROM historical_matches ORDER BY kickoff_utc,provider,fixture_id')
    leagues = defaultdict(LeagueHistory)
    model, baseline = [], []
    grouped = defaultdict(lambda: ([], []))
    skipped = 0
    pending = deque()
    for kickoff, batch in groupby(rows, key=lambda r: r[3]):
        batch = list(batch)
        # No final-whistle timestamp is provided by the importer. Delay availability
        # by 24 hours as a conservative approximation, not proof of availability.
        cutoff = datetime.fromisoformat(kickoff) - timedelta(hours=24)
        while pending and datetime.fromisoformat(pending[0][3]) <= cutoff:
            row = pending.popleft()
            leagues[(row[0], row[2])].add(row)
        for provider, fid, competition, kick, home, away, h, a in batch:
            key = (provider, competition)
            state = leagues[key]
            if state.n < min_history:
                skipped += 1
                continue
            y = outcome(h, a)
            p = state.probabilities(home, away)
            ref = [(c + 1) / (state.n + 3) for c in state.counts]
            model.append((p, y)); baseline.append((ref, y))
            grouped[key][0].append((p, y)); grouped[key][1].append((ref, y))
        pending.extend(batch)
    return {'model': 'shrunk-home-away-poisson-v0.5', 'evaluation': 'walk-forward by kickoff with 24h assumed result delay; not production validation',
            'min_history': min_history, 'warmup_skipped': skipped,
            'overall': {'model': metrics(model), 'league_frequency_baseline': metrics(baseline)},
            'by_league': [{'provider': p, 'competition_id': c, 'model': metrics(m), 'league_frequency_baseline': metrics(b)}
                          for (p,c),(m,b) in sorted(grouped.items())]}


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--db', type=Path, required=True)
    ap.add_argument('--min-history', type=int, default=30)
    args = ap.parse_args()
    if not args.db.is_file():
        ap.error('Import historical results first; database does not exist')
    with closing(sqlite3.connect(args.db.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        print(json.dumps(evaluate(db, args.min_history), indent=2))
