import os, sys, subprocess, json, shutil
from pathlib import Path
from factory_ci.gates import evaluate

def run():
    out = Path('results').resolve()
    out.mkdir(exist_ok=True)
    events = out/'events.jsonl'
    events.unlink(missing_ok=True)
    env = dict(os.environ, LAB_EVENTS=str(events))
    bzt = shutil.which('bzt')
    if not bzt: raise RuntimeError('bzt not on PATH; activate virtual environment')
    command = [bzt, 'config/peak.yml', '-o', f'settings.artifacts-dir={out / "taurus"}']
    with (out/'execution.log').open('w', encoding='utf-8') as log:
        process = subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=180)
    rows = [json.loads(line) for line in events.read_text().splitlines()] if events.exists() else []
    report = evaluate(rows)
    report['taurus_exit_code'] = process.returncode
    report['passed'] = report['passed'] and process.returncode == 0
    (out/'gate.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    return report
