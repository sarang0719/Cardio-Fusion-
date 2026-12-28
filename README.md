# CardioFusion

A hospital portal for patients, doctors and reception, plus a research console for a cardiovascular model. It uses fictional data and is not connected to a hospital. It is a prototype: it is **not** suitable for real patient information without the production work listed under "Not yet done".

## Run locally (demo)

Python 3.11 or 3.12 is recommended.

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
CARDIOFUSION_DEMO=1 python -m uvicorn server:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000.

- `CARDIOFUSION_DEMO=1` creates the fictional accounts and shows their passwords on the login page. Without it, no demo accounts exist and the login page shows no passwords.
- Patients can create their own accounts from the login page.
- Data is stored in `portal-demo.sqlite3` in the project folder. It is excluded from Git.

### Demo accounts (demo mode only)

| Role | ID | Password |
|---|---|---|
| Patient | PAT001 | patient123 |
| Doctor | DOC001 | doctor123 |
| Reception / admin | admin | admin123 |

## Configuration

| Variable | Purpose |
|---|---|
| `CARDIOFUSION_DEMO=1` | Seed fictional demo accounts and show their passwords. Off by default. |
| `CF_ADMIN_PASSWORD=...` | Outside demo mode, create the reception `admin` account with this password (only if no admin exists yet). |
| `CF_HTTPS=1` | Production mode behind a TLS-terminating proxy: `Secure` session cookies, HSTS, and redirect of plain HTTP to HTTPS. |
| `CLINIC_TIMEZONE=Asia/Kolkata` | Timezone used for "today" and "now" booking checks. Defaults to `Asia/Kolkata`; change it to your clinic's zone. Sessions always use UTC. |

## What the portal does

- **Patients:** book a 30-minute slot with an available doctor, see their appointments, cancel an appointment, and see the hospital hours.
- **Doctors:** see their consultations and assigned patients.
- **Reception / admin:** add doctors and patients, change doctor availability and hours, cancel any appointment, and read the audit log.
- Changing a doctor's hours or availability marks any upcoming appointment that no longer fits as **Needs rescheduling**. The patient cancels it and books again. Restoring the hours clears the flag.

Security controls included:

- Passwords hashed with PBKDF2-SHA256 (310,000 iterations, random salt). Session tokens stored hashed; sessions expire after 8 hours.
- Login is rate-limited: 5 failed attempts per client and account within 15 minutes, then a 429 response with `Retry-After`.
- Cross-site request protection: every state-changing request must carry the `X-Requested-With: cardiofusion-web` header, which browsers will not send cross-site without a CORS approval.
- Security headers on every response: a Content Security Policy, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, and a referrer policy.
- An audit log of logins, failed logins, registrations, bookings, cancellations, and admin changes. Passwords are never logged.

## Research console and model

The research console (`dist/index.html`) offers a clinical form (checks only; nothing is stored), a text-PDF report extractor, an ECG CSV preview, and an AI analysis backed by a model trained on the UCI Cleveland heart disease dataset.

The trained model is **not** included in the repository, so the AI analysis reports "not trained" until you train it. To train it:

1. Obtain `processed.cleveland.data` from the UCI Machine Learning Repository and follow its terms.
2. Run:

   ```sh
   python train_engine.py path/to/processed.cleveland.data
   ```

   This writes `artifacts/clinical.joblib` and `artifacts/metrics.json`. The page then shows held-out metrics for each model. Those numbers come from one small older dataset and are not external validation.

Limitations shown in the app: the model has not been externally validated or calibrated, and it is not a diagnosis or a predictor of future events.

## Deployment

Do not expose the demo configuration. For a real deployment:

1. Run the app behind a TLS-terminating reverse proxy that sets `X-Forwarded-Proto`. Example with Caddy:

   ```
   clinic.example.org {
       reverse_proxy 127.0.0.1:8000
   }
   ```

2. Start the app with `CF_HTTPS=1`, `CF_ADMIN_PASSWORD=...` and without `CARDIOFUSION_DEMO`.
3. Keep `portal-demo.sqlite3` on a backed-up volume with restricted permissions.

## Tests

```sh
pip install pytest httpx
python -m pytest -q
```

The model prediction test is skipped until the model is trained.

## Not yet done

These items are needed before any real use and are outside what this prototype can provide:

- Multi-factor authentication, password reset, and account lockout administration.
- A production database (the SQLite file is single-server) and a shared rate limiter (the current limiter is in memory, per process).
- Clinical validation, regulatory review, and integration with a hospital record system.
- Audit log retention and export policies.
- The ECG preview does not validate sampling rate or signal quality; no ECG inference is provided.
- The "TabTransformer", "GNN", and "CNN–LSTM" paths shown on the research page are planned, not implemented.

This prototype has no verified medical validation and is not a medical device.
