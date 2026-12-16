"""Fictional sample records for local UI demonstration; no real hospital connection."""
from pathlib import Path
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

router=APIRouter(prefix='/api/demo')
PATIENTS=[
 {'id':'CF-1001','name':'Arun Kumar','age':54,'sex':'Male','tests':[{'id':'ecg','name':'ECG','date':'2026-12-05','result':'ECG report available for review.','status':'Completed'},{'id':'bp','name':'Blood pressure','date':'2026-12-05','result':'120 / 80 mmHg','status':'Completed'},{'id':'blood','name':'Blood test','date':'2026-12-06','result':'Cholesterol: 195 mg/dL; glucose: 95 mg/dL','status':'Completed'},{'id':'scan','name':'Chest scan','date':'2026-12-07','result':'Report available for doctor review.','status':'Completed'}]},
 {'id':'CF-1002','name':'Meera Devi','age':46,'sex':'Female','tests':[{'id':'bp','name':'Blood pressure','date':'2026-12-03','result':'126 / 82 mmHg','status':'Completed'},{'id':'blood','name':'Blood test','date':'2026-12-04','result':'Cholesterol: 210 mg/dL; glucose: 102 mg/dL','status':'Completed'}]},
 {'id':'CF-1003','name':'Karthik Ravi','age':62,'sex':'Male','tests':[{'id':'ecg','name':'ECG','date':'2026-12-02','result':'ECG report available for review.','status':'Completed'},{'id':'scan','name':'Cardiac scan','date':'2026-12-04','result':'Report available for doctor review.','status':'Completed'}]}
]

def patient(pid):
    p=next((p for p in PATIENTS if p['id']==pid),None)
    if not p: raise HTTPException(404,'Sample patient not found')
    return p

@router.get('/patients')
def patients(): return {'demo':True,'patients':PATIENTS}

@router.get('/patients/{pid}')
def patient_detail(pid:str): return patient(pid)

def make_pdf(p,tests,title):
    try: import pymupdf
    except ImportError: raise HTTPException(503,'PDF generation is unavailable. Install PyMuPDF.')
    doc=pymupdf.open(); page=doc.new_page(); y=55
    def write(text,size=11,color=(.1,.14,.2)):
        nonlocal y,page
        if y>760: page=doc.new_page();y=55
        page.insert_text((55,y),text,fontsize=size,color=color);y+=size+10
    write('CARDIOFUSION | SAMPLE DATA',10,(.2,.35,.7));write(title,20)
    write('FICTIONAL DEMO - NOT A REAL MEDICAL REPORT',10,(.7,.2,.2));y+=10
    write('Patient: '+p['name']);write('Patient ID: '+p['id']);write('Age: '+str(p['age'])+' | Sex: '+p['sex']);y+=10
    for t in tests:
        write(t['name']+' | '+t['date'],14);write('Status: '+t['status']);write('Result: '+t['result']);y+=10
    write('Demo summary only. No diagnosis or clinical interpretation is provided.',10)
    output=doc.tobytes();doc.close();return output

@router.get('/patients/{pid}/summary.pdf')
def summary(pid:str):
    p=patient(pid);return Response(make_pdf(p,p['tests'],'Patient test summary'),media_type='application/pdf',headers={'Content-Disposition':f'attachment; filename="{pid}-sample-summary.pdf"'})

@router.get('/patients/{pid}/tests/{test_id}/report.pdf')
def test_report(pid:str,test_id:str):
    p=patient(pid);test=next((t for t in p['tests'] if t['id']==test_id),None)
    if not test: raise HTTPException(404,'Sample test not found')
    return Response(make_pdf(p,[test],test['name']+' - sample report'),media_type='application/pdf',headers={'Content-Disposition':f'attachment; filename="{pid}-{test_id}-sample.pdf"'})

@router.get('/patients/{pid}/tests/{test_id}/report.png')
def test_report_image(pid:str,test_id:str):
    p=patient(pid);test=next((t for t in p['tests'] if t['id']==test_id),None)
    if not test: raise HTTPException(404,'Sample test not found')
    try: import pymupdf
    except ImportError: raise HTTPException(503,'Report image generation is unavailable.')
    doc=pymupdf.open(stream=make_pdf(p,[test],test['name']+' - sample report'),filetype='pdf')
    try: image=doc[0].get_pixmap(matrix=pymupdf.Matrix(1.5,1.5),alpha=False).tobytes('png')
    finally: doc.close()
    return Response(image,media_type='image/png',headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})
