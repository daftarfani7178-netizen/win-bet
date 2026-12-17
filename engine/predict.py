"""WinBet baseline: independent Poisson goal model. Not trained or validated."""
from math import exp, factorial, isfinite


def predict(home_rate: float, away_rate: float) -> dict:
    if not all(isfinite(x) and 0 <= x <= 10 for x in (home_rate, away_rate)):
        raise ValueError('Goal rates must be finite and between 0 and 10')
    def mass(rate, n):
        return exp(-rate) * rate ** n / factorial(n)
    scores = [(h,a,mass(home_rate,h)*mass(away_rate,a)) for h in range(41) for a in range(41)]
    total = sum(p for _,_,p in scores)
    scores = [(h,a,p/total) for h,a,p in scores]
    home = sum(p for h,a,p in scores if h>a)
    draw = sum(p for h,a,p in scores if h==a)
    away = sum(p for h,a,p in scores if h<a)
    best = max(scores,key=lambda x:x[2])
    events = {
        'Home win': lambda h,a:h>a, 'Draw':lambda h,a:h==a, 'Away win':lambda h,a:h<a,
        'Home or draw':lambda h,a:h>=a, 'Away or draw':lambda h,a:h<=a,
        'Home or away':lambda h,a:h!=a, 'Both teams score':lambda h,a:h>0 and a>0,
        'At least one clean sheet':lambda h,a:h==0 or a==0,
        'Over 1.5 goals':lambda h,a:h+a>=2, 'Under 1.5 goals':lambda h,a:h+a<=1,
        'Over 2.5 goals':lambda h,a:h+a>=3, 'Under 2.5 goals':lambda h,a:h+a<=2,
        'Over 3.5 goals':lambda h,a:h+a>=4, 'Under 3.5 goals':lambda h,a:h+a<=3,
        'Home scores':lambda h,a:h>0, 'Away scores':lambda h,a:a>0,
    }
    scenarios = sorted([{'name':name,'probability':sum(p for h,a,p in scores if test(h,a))}
                        for name,test in events.items()], key=lambda x:(-x['probability'],x['name']))
    return {'home':home,'draw':draw,'away':away,'score':list(best[:2]),
            'home_rate':home_rate,'away_rate':away_rate,'model':'poisson-baseline-0.2','scenarios':scenarios[:10]}
