# CardioFusion

Local demonstration of a hospital portal for patients, doctors, and reception. Uses sample accounts and fictional data. It is not connected to a hospital and is not suitable for real patient information or production use.

## Run locally

Python 3.11 or 3.12 is recommended.

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m uvicorn server:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. The login page displays sample credentials. Data is saved in a local SQLite database, which is excluded from Git.

The older research model interface is retained under `dist/index.html`. Its model artifact is not included; consult `train_engine.py` and obtain the UCI Cleveland dataset under its terms to train it before use.

This prototype has no production security, verified medical validation, or real hospital integration.
