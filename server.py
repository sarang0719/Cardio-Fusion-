"""Local research-only API. No authentication or persistent patient data."""
from functools import lru_cache
from pathlib import Path
import io, re, sys
import joblib
import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException, UploadFile, File
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

ROOT=Path(__file__).resolve().parent
if (ROOT/'vendor').is_dir():
    sys.path.insert(0, str(ROOT/'vendor'))
app=FastAPI(title='CardioFusion research API')
from doctor_demo import router as demo_router
app.include_router(demo_router)
from portal import router as portal_router, init_db
init_db()
app.include_router(portal_router)

class ClinicalInput(BaseModel):
    age: int = Field(ge=18,le=100)
    sex: int = Field(ge=0,le=1)
    cp: int = Field(ge=1,le=4)
    trestbps: float = Field(ge=70,le=250)
    chol: float = Field(ge=70,le=700)
    fbs: int = Field(ge=0,le=1)
    restecg: int = Field(ge=0,le=2)
    thalach: float = Field(ge=40,le=250)
    exang: int = Field(ge=0,le=1)
    oldpeak: float = Field(ge=0,le=10)
    slope: int = Field(ge=1,le=3)
    ca: int = Field(ge=0,le=3)
    thal: int

@lru_cache(maxsize=1)
def _load_artifact(path:str,mtime:float):
    # mtime is part of the cache key, so retraining the model is picked up without a restart.
    return joblib.load(path)

def artifact():
    path=ROOT/'artifacts'/'clinical.joblib'
    if not path.exists(): raise HTTPException(503,'Train the model before requesting predictions.')
    return _load_artifact(str(path),path.stat().st_mtime)

@app.get('/api/model')
def model_info():
    a=artifact(); return {k:v for k,v in a.items() if k!='models'}

@app.post('/api/predict')
def predict(data:ClinicalInput):
    if data.thal not in (3,6,7): raise HTTPException(422,'thal must be 3, 6 or 7')
    a=artifact(); X=pd.DataFrame([data.model_dump()],columns=a['features'])
    predictions={name:float(model.predict_proba(X)[0,1]) for name,model in a['models'].items()}
    return {'target':a['target'],'model_version':a['version'],'probability':predictions['stacking'],'model_predictions':predictions,'input_completeness':1.0,'risk_category':'unvalidated','research_use_only':True,'clinical_review_required':True,'limitations':'Single small historical cohort; no external validation or verified calibration. Not a diagnosis or future-event risk.'}

@app.post('/api/ecg/inspect')
async def inspect_ecg(file:UploadFile=File(...)):
    if not file.filename or not file.filename.lower().endswith('.csv'): raise HTTPException(400,'Only CSV is supported for this signal preview.')
    content=await file.read(2_000_001)
    if len(content)>2_000_000: raise HTTPException(413,'File too large (2 MB maximum).')
    try:
        df=pd.read_csv(io.BytesIO(content)); numeric=df.select_dtypes(include='number')
        if numeric.empty or len(numeric)<10 or len(numeric)>100000 or not np.isfinite(numeric.to_numpy()).all(): raise ValueError()
    except Exception: raise HTTPException(400,'Invalid CSV: supply at least 10 finite numeric samples with a header.')
    return {'samples':len(df),'leads':list(numeric.columns),'preview':numeric.iloc[::max(1,len(df)//1000)].head(1000).to_dict(orient='list'),'notice':'Preview only: sampling frequency and clinical signal quality are not validated. No ECG inference is available.'}

@app.post('/api/report/text')
async def report_text(file:UploadFile=File(...)):
    if not file.filename or not file.filename.lower().endswith('.pdf'): raise HTTPException(400,'Only text-based PDFs are supported.')
    data=await file.read(5_000_001)
    if len(data)>5_000_000: raise HTTPException(413,'File too large (5 MB maximum).')
    try:
        import pymupdf
        doc=pymupdf.open(stream=data,filetype='pdf')
        if len(doc)>30: raise ValueError('Too many pages')
        text='\n'.join(page.get_text() for page in doc)
    except ImportError: raise HTTPException(503,'Install PyMuPDF to enable PDF text extraction.')
    except Exception: raise HTTPException(400,'Unable to read PDF.')
    if not text.strip(): raise HTTPException(422,'No selectable text found. Scanned PDF OCR is not available.')
    return {'text':text[:20000], 'notice':'Unverified extracted text. Review manually; no values are submitted automatically.'}

@app.get('/')
def index(): return FileResponse(ROOT/'dist'/'portal.html')
app.mount('/',StaticFiles(directory=ROOT/'dist'),name='static')
