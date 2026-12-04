# Module 32 - Jenkins CI/CD performance lab
Windows CMD, Python 3.12, Jenkins Windows agent labelled windows-perf. One standalone Locust process; no production targets. See accompanying PDF.

    py -3.12 -m venv .venv
    .venv\Scripts\activate.bat
    python -m pip install -e .[dev]
    python -m pytest -q
    set LAB_MODE=normal
    python -m factory_ci.ci

Set LAB_MODE=failure and repeat to demonstrate gate failure. Results are replaced each local run. Commit source to Git, configure Jenkins Pipeline from SCM, and use Build with Parameters. Gate uses 30-second fixed window after 10-second ramp; Taurus additionally enforces runtime criteria. Measured rates depend on machine capacity. Do not run against production. Use one executor on dedicated agent, free port 8000. Dependencies are bounded but not locked; resolve and lock after environment verification.
