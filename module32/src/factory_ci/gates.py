import math, json
from pathlib import Path
def evaluate(rows, duration=30, min_rps=200):
    times = sorted(float(r['ms']) for r in rows)
    count = len(times)
    p95 = times[math.ceil(count*.95)-1] if count else None
    error = 100*sum(bool(r['failed']) for r in rows)/count if count else None
    rps = count/duration
    checks = {'samples':count>0,'p95':p95 is not None and p95<500,'error':error is not None and error<1,'rps':rps>=min_rps}
    return {'samples':count,'p95_ms':p95,'error_pct':error,'rps':rps,'checks':checks,'passed':all(checks.values())}
