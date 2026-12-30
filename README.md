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
| `GOOGLE_SHEET_ID=...` | Optional. Spreadsheet to mirror the clinic records into (see below). |
| `GOOGLE_SERVICE_ACCOUNT_FILE=/path/key.json` | Optional. Service-account key with edit access to that sheet. Sync is disabled (503) until both are set. |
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
   python train_engine.py                                  # downloads the UCI file (needs archive.ics.uci.edu)
   python train_engine.py path/to/processed.cleveland.data # or use a copy you already have
   ```

   This writes `artifacts/clinical.joblib` and `artifacts/metrics.json`. The page then shows held-out metrics for each model. Those numbers come from one small older dataset and are not external validation.

Limitations shown in the app: the model has not been externally validated or calibrated, and it is not a diagnosis or a predictor of future events.

## Clinic workflow

Roles and what each one does:

| Role | Login | Does |
|---|---|---|
| Reception (admin) | `admin` | Registers arrivals with a reason from the list. "Chest pain", "Breathing difficulty" and "Fainting" are flagged as **Priority** and listed first. A new patient with the same name and phone as an existing patient is refused, and the existing ID is shown. Imports arrivals from a spreadsheet. Adds doctors and department accounts. |
| Doctor | doctor ID | Sees only their own queue and patients. Writes consultation notes, prescriptions, and test requests. Asks for a visit summary. Closes the visit as **Complete** or **Clear**; a visit cannot close while tests are pending. |
| Department | department login | Sees requests for its own department (Pathology, Radiology, Cardiology, ...). Uploads a text PDF, PNG, JPG or CSV (5 MB max), or types the key results, or imports a results spreadsheet. |
| Patient | patient ID (if reception created a login) | Sees their own reports with analysis, prescriptions, and visits. |

Flow: reception registers the patient and reason → the doctor sees the visit in the queue → the doctor requests a test → the department uploads the result → the report is analysed and the visit moves to *Ready for review* → the doctor reviews and closes the visit.

### Results analysis

Each report is analysed with fixed, guideline-based rules (for example total cholesterol at or above 240 mg/dL, troponin above 0.04 ng/mL, or "ST elevation" in report wording). The analyser returns a level (urgent, high, watch, normal), the values it found, and a plain *what to do* list. Negated phrases such as "no stenosis" are not flagged.

This is decision support, **not** a trained model and **not** a diagnosis. Anything it returns must be reviewed by a clinician. Photos and scanned files are read with OCR when tesseract is installed (see below). If no text can be read, the file is stored and the page says so.

### Excel and Google Sheets

- **Export:** *Reception → Export records (.xlsx)* writes one workbook with Visits, Patients, Reports, Requests, Prescriptions and Doctors sheets. Open it in Excel or upload it to Google Drive.
- **Reception import:** download the intake template and fill in one row per arrival. A blank Patient ID creates a new patient; a known ID adds a visit. Rows with an unknown doctor code are reported and skipped.
- **Department import:** a sheet with the columns `Patient ID`, `Test type`, `Title`, `Results`.
- **Google Sheets sync:** set `GOOGLE_SHEET_ID` and `GOOGLE_SERVICE_ACCOUNT_FILE`. Share the sheet with the service account's email as **Editor**, and enable the Google Sheets API for the key's project. Press *Test Google connection* first: it names the exact problem (sheet not shared, wrong ID, rejected key). Then *Sync to Google Sheets* overwrites each tab with the current records.

> **Privacy:** syncing sends patient names, contact details, and report text to Google. Use it only where your organisation allows that. Nothing is synced automatically.

### Reading scanned reports (OCR)

Photos and scanned PDFs are read with the **tesseract** OCR engine. Install it on the server:

```bash
sudo apt-get install -y tesseract-ocr
```

Without it, the upload is still stored and the page says that OCR is missing. Recognition quality depends on scan quality. Always check the recognised values against the original file.

### AI explanation (optional)

Set these to add a plain-language explanation to each report, written by a Claude model:

| Variable | Purpose |
|---|---|
| `CF_AI_ANALYSIS=1` | Turns the feature on. Off by default. |
| `ANTHROPIC_API_KEY=...` | API key. Required with the flag above. |
| `CF_AI_MODEL=claude-sonnet-5-6` | Optional model override. |

**Privacy:** when enabled, the report text and the rule-based summary are sent to Anthropic. Patient names and IDs are not sent. Only enable this where your organisation allows that data to leave the server. If the service is unavailable, the rule-based result still applies.

## Research model and PICO

The project is "AI-driven multimodal predictive analytics for cardiovascular disease risk". Status against the PICO:

| PICO element | Status in this repository |
|---|---|
| Problem: low accuracy from imbalanced data and few features | Partly addressed. The training script evaluates several models on the Cleveland data. No imbalance handling is in place yet. |
| Intervention: TabTransformer, GNN, CatBoost/XGBoost, ensemble, SMOTE-ADASYN | CatBoost, XGBoost and a stacking ensemble are implemented. **TabTransformer, GNN and SMOTE-ADASYN are not implemented.** |
| Comparison: CNN-LSTM, XGBoost, CatBoost, gradient boosting | XGBoost, CatBoost and gradient boosting are compared. **CNN-LSTM is not implemented.** |
| Outcome: accuracy, early detection, interpretability, decision support | Accuracy and calibration metrics are reported. The clinic analyser gives rule-based decision support. No interpretability method is implemented yet. |

"Implemented" means the code runs. Clinical validation has not been done.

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
- The "TabTransformer", "GNN", "CNN–LSTM" and SMOTE-ADASYN methods from the PICO are planned, not implemented.
- The Google Sheets sync is untested against a live sheet in this environment; the request shape is covered by a fake-session test.
- OCR accuracy depends on scan quality, and handwriting is not reliable.
- The AI explanation has not been checked against clinical reviewers.

This prototype has no verified medical validation and is not a medical device.
