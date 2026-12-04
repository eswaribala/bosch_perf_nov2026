import os, sys, subprocess, time, shutil, urllib.request
from pathlib import Path

def main():
    out=Path('results')
    if out.exists(): shutil.rmtree(out)
    out.mkdir()
    with (out/'api.log').open('w') as log:
        server=subprocess.Popen([sys.executable,'-m','uvicorn','factory_ci.api:app','--host','127.0.0.1','--port','8000'],stdout=log,stderr=subprocess.STDOUT)
        try:
            for _ in range(40):
                if server.poll() is not None: raise RuntimeError('API process exited; inspect api.log')
                try:
                    with urllib.request.urlopen('http://127.0.0.1:8010/health',timeout=1) as response:
                        if response.status==200: break
                except OSError: time.sleep(.5)
            else: raise RuntimeError('API readiness timeout')
            code=subprocess.call([sys.executable,'-m','behave','--junit','--junit-directory','results/junit','--no-capture'])
            if code: return code
            for p in ['gate.json','events.jsonl','execution.log']:
                file=out/p
                if not file.is_file() or not file.stat().st_size: return 2
            if not list((out/'junit').glob('*.xml')): return 2
            return 0
        finally:
            server.terminate()
            try: server.wait(timeout=5)
            except subprocess.TimeoutExpired: server.kill(); server.wait()
if __name__=='__main__': sys.exit(main())
