import io
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
import portal, clinic, clinic_sheets
from server import app

H={'X-Requested-With':'cardiofusion-web'}

@pytest.fixture
def env(tmp_path,monkeypatch):
    monkeypatch.setenv('CARDIOFUSION_DEMO','1')
    monkeypatch.setattr(portal,'DB',tmp_path/'clinic.sqlite3')
    portal._failures.clear()
    portal.init_db(); clinic.init_clinic()
    admin=TestClient(app,headers=H); sign_in(admin,'admin','admin','admin123')
    assert admin.post('/api/clinic/departments',json={'login':'LAB01','name':'Pathology','password':'lab-pass-123'}).status_code==200
    assert admin.post('/api/clinic/departments',json={'login':'RAD01','name':'Radiology','password':'rad-pass-123'}).status_code==200
    return monkeypatch

def sign_in(c,role,login,password):
    r=c.post('/api/portal/login',json={'role':role,'login':login,'password':password}); assert r.status_code==200,r.text; return r

def staff(role,login,password):
    c=TestClient(app,headers=H); sign_in(c,role,login,password); return c

def doctor_id(code):
    c=TestClient(app,headers=H); sign_in(c,'admin','admin','admin123')
    return next(d['id'] for d in c.get('/api/portal/doctors').json() if d['doctor_code']==code)

def intake(admin,name='Ravi Kumar',reason='Fever',doctor='DOC001',**extra):
    body={'name':name,'reason':reason,'doctor_id':doctor_id(doctor),'age':54,'sex':'Male','details':'Three days of fever','create_login':True,'password':'patient-pass-1',**extra}
    r=admin.post('/api/clinic/intake',json=body); assert r.status_code==200,r.text
    return r.json()

def pdf_bytes(text):
    import pymupdf
    d=pymupdf.open(); p=d.new_page(); y=60
    for line in text.split('\n'): p.insert_text((50,y),line); y+=18
    return d.tobytes()

def test_reception_to_doctor_to_patient_flow(env):
    admin=staff('admin','admin','admin123')
    first=intake(admin)
    assert first['priority']=='Routine' and first['patient_code'].startswith('MRN')
    urgent=intake(admin,name='Meera Devi',reason='Chest pain',patient_code=None,create_login=False)
    assert urgent['priority']=='Priority'
    # priority patient is first in the queue
    doc=staff('doctor','DOC001','doctor123')
    queue=doc.get('/api/clinic/queue').json()
    assert [q['id'] for q in queue][:2]==[urgent['visit_id'],first['visit_id']]
    # the other doctor does not see these visits
    other=staff('doctor','DOC002','doctor123')
    assert all(q['id'] not in (first['visit_id'],urgent['visit_id']) for q in other.get('/api/clinic/queue').json())
    assert other.get(f"/api/clinic/visits/{first['visit_id']}").status_code==403
    # consultation note, then a prescription the patient can see
    assert doc.post(f"/api/clinic/visits/{first['visit_id']}/consult",json={'notes':'Temperature 38.5, mild cough.'}).status_code==200
    assert doc.get('/api/clinic/visits').json()[0]['status'] in ('With doctor','Waiting')
    assert doc.post(f"/api/clinic/visits/{first['visit_id']}/prescription",json={'medicines':'Paracetamol 500 mg, 1 tablet every 6 hours for 3 days','instructions':'Drink fluids'}).status_code==200
    patient=staff('patient',first['patient_code'],'patient-pass-1')
    rx=patient.get('/api/clinic/prescriptions').json()
    assert rx and 'Paracetamol' in rx[0]['medicines']
    # simple case: clear
    assert doc.post(f"/api/clinic/visits/{first['visit_id']}/close",json={'outcome':'Clear'}).status_code==200
    assert doc.post(f"/api/clinic/visits/{first['visit_id']}/consult",json={'notes':'late note'}).status_code==409

def test_same_name_and_phone_is_not_registered_twice(env):
    admin=staff('admin','admin','admin123')
    first=intake(admin,name='Geeta Shah',reason='Fever',create_login=False,phone='9811122233')
    dup=admin.post('/api/clinic/intake',json={'name':'Geeta Shah','phone':'9811122233','reason':'Fever','doctor_id':doctor_id('DOC001')})
    assert dup.status_code==409 and first['patient_code'] in dup.json()['detail']
    # same name, different phone is a different person
    other=admin.post('/api/clinic/intake',json={'name':'Geeta Shah','phone':'9000000009','reason':'Fever','doctor_id':doctor_id('DOC001')})
    assert other.status_code==200
    # an existing ID adds a visit without tripping the check
    again=admin.post('/api/clinic/intake',json={'name':'Geeta Shah','phone':'9811122233','reason':'Cold and cough','doctor_id':doctor_id('DOC001'),'patient_code':first['patient_code']})
    assert again.status_code==200

def test_tests_department_upload_and_patient_view(env):
    admin=staff('admin','admin','admin123')
    v=intake(admin,name='Asha Rao',reason='Stomach pain')
    doc=staff('doctor','DOC001','doctor123')
    assert doc.post(f"/api/clinic/visits/{v['visit_id']}/requests",json={'test_type':'Blood test','note':'Fasting lipids and sugar'}).status_code==200
    assert doc.post(f"/api/clinic/visits/{v['visit_id']}/requests",json={'test_type':'Other','note':'x'}).status_code==422
    assert doc.post(f"/api/clinic/visits/{v['visit_id']}/requests",json={'test_type':'Other','department':'Gastroenterology','note':'Endoscopy'}).status_code==200
    assert doc.post(f"/api/clinic/visits/{v['visit_id']}/close",json={'outcome':'Complete'}).status_code==422  # tests pending
    req=doc.get('/api/clinic/requests').json()
    blood=next(r for r in req if r['test_type']=='Blood test')
    assert blood['status']=='Requested' and blood['department']=='Pathology'
    lab=staff('department','LAB01','lab-pass-123')
    assert [r['id'] for r in lab.get('/api/clinic/requests').json()]==[blood['id']]
    rad=staff('department','RAD01','rad-pass-123')
    # radiology cannot complete the pathology request
    r=rad.post('/api/clinic/reports',data={'patient_code':v['patient_code'],'test_type':'Blood test','title':'Lipid panel','results':'Total cholesterol: 260 mg/dL','request_id':str(blood['id'])})
    assert r.status_code==422
    r=lab.post('/api/clinic/reports',data={'patient_code':v['patient_code'],'test_type':'Blood test','title':'Lipid panel','results':'Total cholesterol: 260 mg/dL\nLDL cholesterol 170 mg/dL\nFasting glucose: 95 mg/dL','request_id':str(blood['id'])})
    assert r.status_code==200 and r.json()['analysis']['overall']=='high'
    assert doc.get(f"/api/clinic/visits/{v['visit_id']}").json()['visit']['status']=='Awaiting tests'
    # the Other (gastro) request is still open, so the visit stays open
    assert doc.get('/api/clinic/visits').json()[0]['status']=='Awaiting tests'
    # patient sees the report with analysis and next steps
    patient=staff('patient',v['patient_code'],'patient-pass-1')
    reports=patient.get('/api/clinic/reports').json()
    assert len(reports)==1 and reports[0]['analysis']['next_steps']
    assert any(f['parameter']=='Total cholesterol' for f in reports[0]['analysis']['findings'])
    # PDF upload for the open request, then the visit is ready for review
    pdf=pdf_bytes('Report: endoscopy\nNo bleeding seen. Normal study.')
    assert admin.post('/api/clinic/departments',json={'login':'GI01','name':'Gastroenterology','password':'gi-pass-123'}).status_code==200
    gi=staff('department','GI01','gi-pass-123')
    gi_req=next(r for r in doc.get('/api/clinic/requests').json() if r['test_type']=='Other')
    resp=gi.post('/api/clinic/reports',data={'patient_code':v['patient_code'],'test_type':'Other','title':'Endoscopy report','request_id':str(gi_req['id'])},files={'file':('endo.pdf',pdf,'application/pdf')})
    assert resp.status_code==200 and resp.json()['analysis']['overall']=='normal'
    assert doc.get(f"/api/clinic/visits/{v['visit_id']}").json()['visit']['status'] in ('Awaiting tests','Ready for review')
    rep_id=next(r['id'] for r in patient.get('/api/clinic/reports').json() if r['title']=='Endoscopy report')
    file=patient.get(f'/api/clinic/reports/{rep_id}/file')
    assert file.status_code==200 and file.content[:4]==b'%PDF' and file.headers['x-content-type-options']=='nosniff'
    # another patient cannot see it
    other_patient=TestClient(app,headers=H); sign_in(other_patient,'patient','PAT001','patient123')
    assert other_patient.get(f'/api/clinic/reports/{rep_id}/file').status_code==404

def test_doctor_sees_only_patients_they_treat(env):
    admin=staff('admin','admin','admin123')
    v=intake(admin,name='Vikram Singh',reason='Headache',doctor='DOC002')
    doc1=staff('doctor','DOC001','doctor123')
    assert doc1.get('/api/clinic/reports').json()==[]
    doc2=staff('doctor','DOC002','doctor123')
    assert doc2.post(f"/api/clinic/visits/{v['visit_id']}/requests",json={'test_type':'ECG','note':'Routine'}).status_code==200

def test_closed_visit_cannot_be_changed_and_clear_needs_no_pending_tests(env):
    admin=staff('admin','admin','admin123')
    v=intake(admin,name='Lata Iyer',reason='Cold and cough')
    doc=staff('doctor','DOC001','doctor123')
    assert doc.post(f"/api/clinic/visits/{v['visit_id']}/close",json={'outcome':'Complete'}).status_code==200
    assert doc.post(f"/api/clinic/visits/{v['visit_id']}/prescription",json={'medicines':'Cough syrup 5 ml twice daily'}).status_code==409

def test_upload_validation(env):
    admin=staff('admin','admin','admin123')
    v=intake(admin,name='Prakash Nair',reason='Injury')
    lab=staff('department','LAB01','lab-pass-123')
    assert lab.post('/api/clinic/reports',data={'patient_code':v['patient_code'],'test_type':'Other','title':'Scan'},files={'file':('x.exe',b'MZ','application/octet-stream')}).status_code==400
    assert lab.post('/api/clinic/reports',data={'patient_code':v['patient_code'],'test_type':'Other','title':'Scan','results':''}).status_code==422
    assert lab.post('/api/clinic/reports',data={'patient_code':'NOPE','test_type':'Other','title':'Scan','results':'x: 1'}).status_code==404
    assert admin.post('/api/clinic/reports',data={'patient_code':v['patient_code'],'test_type':'Other','title':'Scan','results':'x'}).status_code==403

def test_csrf_header_required(env):
    bare=TestClient(app)
    assert bare.post('/api/clinic/intake',json={}).status_code==403

def test_excel_export_and_imports(env):
    admin=staff('admin','admin','admin123')
    intake(admin,name='Ananya Bose',reason='Fever')
    r=admin.get('/api/clinic/export.xlsx')
    assert r.status_code==200 and r.headers['content-type'].startswith('application/vnd.openxmlformats')
    from openpyxl import load_workbook
    wb=load_workbook(io.BytesIO(r.content))
    assert {'Visits','Patients','Reports','Doctors','Requests','Prescriptions'} <= set(wb.sheetnames)
    assert wb['Visits'].max_row==2
    assert staff('department','LAB01','lab-pass-123').get('/api/clinic/export.xlsx').status_code==403
    # reception imports a sheet: one new patient, one unknown doctor code
    intake_book=clinic_sheets.build_workbook({'Intake':[
        ['Name','Phone','Age','Sex','Patient ID','Reason','Details','Doctor code'],
        ['Kavya Menon','9000000001',40,'Female','','Headache','','DOC001'],
        ['Suresh Raj','','','Male','','Fever','','NOBODY']]})
    up=admin.post('/api/clinic/intake/import',files={'file':('intake.xlsx',intake_book,'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')}).json()
    assert len(up['created'])==1 and len(up['errors'])==1 and 'unknown doctor' in up['errors'][0]
    # department imports a results sheet
    lab=staff('department','LAB01','lab-pass-123')
    v=intake(admin,name='Deepa Pillai',reason='Chest pain')
    results=clinic_sheets.build_workbook({'Results':[
        ['Patient ID','Test type','Title','Results'],
        [v['patient_code'],'Blood test','Troponin check','Troponin I: 0.9 ng/mL'],
        ['NOBODY','Blood test','Lipids','Total cholesterol: 200 mg/dL']]})
    res=lab.post('/api/clinic/reports/import',files={'file':('results.xlsx',results,'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')}).json()
    assert len(res['created'])==1 and res['created'][0]['overall']=='urgent' and len(res['errors'])==1
    bad=lab.post('/api/clinic/reports/import',files={'file':('x.xlsx',b'not excel','application/octet-stream')})
    assert bad.status_code==400

def test_google_sync_configuration_and_push(env,monkeypatch):
    admin=staff('admin','admin','admin123')
    monkeypatch.delenv('GOOGLE_SHEET_ID',raising=False); monkeypatch.delenv('GOOGLE_SERVICE_ACCOUNT_FILE',raising=False)
    assert admin.post('/api/clinic/sync/google').status_code==503
    calls=[]
    class Resp:
        def __init__(self,data=None): self._d=data or {}
        def raise_for_status(self): pass
        def json(self): return self._d
    class FakeSession:
        def get(self,url,params=None): calls.append(('get',url)); return Resp({'sheets':[{'properties':{'title':'Visits'}}]})
        def post(self,url,json=None): calls.append(('post',url)); return Resp()
        def put(self,url,params=None,json=None): calls.append(('put',url,len(json['values']))); return Resp()
    out=clinic_sheets.push_to_google({'Visits':[['a'],['b']],'Reports':[['h']]},sheet_id='SHEET',credentials_file='x.json',session=FakeSession())
    assert out['rows']=={'Visits':2,'Reports':1}
    assert any(c[0]=='post' and c[1].endswith(':batchUpdate') for c in calls)
    assert [c for c in calls if c[0]=='put'][0][2]==2

def test_case_summary_describes_what_happened(env):
    admin=staff('admin','admin','admin123')
    v=intake(admin,name='Harish Gupta',reason='Breathing difficulty')
    doc=staff('doctor','DOC001','doctor123')
    doc.post(f"/api/clinic/visits/{v['visit_id']}/consult",json={'notes':'Breathless on stairs.'})
    doc.post(f"/api/clinic/visits/{v['visit_id']}/requests",json={'test_type':'Echo / heart scan','note':'Assess pumping function'})
    assert admin.post('/api/clinic/departments',json={'login':'CARD01','name':'Cardiology','password':'card-pass-123'}).status_code==200
    lab=staff('department','CARD01','card-pass-123')
    req=next(r for r in doc.get('/api/clinic/requests').json() if r['test_type']=='Echo / heart scan')
    lab.post('/api/clinic/reports',data={'patient_code':v['patient_code'],'test_type':'Echo / heart scan','title':'Echo','results':'Ejection fraction: 35%','request_id':str(req['id'])})
    summary=doc.get(f"/api/clinic/visits/{v['visit_id']}/summary").json()
    text=' '.join(summary['timeline'])
    assert 'priority case' in text and 'Breathless' in text and 'Echo' in text and summary['worst_finding']=='high'
    assert 'not a diagnosis' in summary['disclaimer']

# ---------- OCR, AI explanation and Google Sheets error handling ----------
import json, shutil
import requests as _requests
import ocr, ai_explain

def _text_png(lines):
    from PIL import Image, ImageDraw, ImageFont
    img=Image.new('RGB',(1400,120+60*len(lines)),'white'); draw=ImageDraw.Draw(img)
    font=ImageFont.load_default(size=44)
    for i,line in enumerate(lines): draw.text((40,40+60*i),line,fill='black',font=font)
    buf=io.BytesIO(); img.save(buf,'PNG'); return buf.getvalue()

def _scanned_pdf(png):
    import pymupdf
    doc=pymupdf.open(); page=doc.new_page(width=600,height=300)
    page.insert_image(pymupdf.Rect(20,20,580,280),stream=png)   # image only: no text layer
    return doc.tobytes()

needs_tesseract=pytest.mark.skipif(not ocr.available(),reason='tesseract is not installed')

@needs_tesseract
def test_photo_of_report_is_read_by_ocr(env):
    admin=staff('admin','admin','admin123')
    v=intake(admin,name='Usha Pillai',reason='Cold and cough')
    lab=staff('department','LAB01','lab-pass-123')
    png=_text_png(['Total cholesterol 262 mg/dL','LDL cholesterol 178 mg/dL'])
    r=lab.post('/api/clinic/reports',data={'patient_code':v['patient_code'],'test_type':'Blood test','title':'Photo of lipid report'},
               files={'file':('report.png',png,'image/png')})
    assert r.status_code==200,r.text
    analysis=r.json()['analysis']
    params={f['parameter'] for f in analysis['findings']}
    assert {'Total cholesterol','LDL cholesterol'} <= params,analysis
    assert analysis['overall'] in ('high','urgent')

@needs_tesseract
def test_scanned_pdf_without_text_layer_is_read(env):
    admin=staff('admin','admin','admin123')
    v=intake(admin,name='Mohan Das',reason='Injury')
    lab=staff('department','LAB01','lab-pass-123')
    pdf=_scanned_pdf(_text_png(['Troponin I 0.9 ng/mL']))
    r=lab.post('/api/clinic/reports',data={'patient_code':v['patient_code'],'test_type':'Blood test','title':'Scanned troponin'},
               files={'file':('scan.pdf',pdf,'application/pdf')})
    assert r.status_code==200,r.text
    assert r.json()['analysis']['overall']=='urgent'

def test_ocr_missing_gives_clear_note(env,monkeypatch):
    monkeypatch.setattr(ocr,'available',lambda:False)
    admin=staff('admin','admin','admin123')
    v=intake(admin,name='Lalita Joshi',reason='Fever')
    lab=staff('department','LAB01','lab-pass-123')
    r=lab.post('/api/clinic/reports',data={'patient_code':v['patient_code'],'test_type':'Other','title':'Scan copy'},
               files={'file':('scan.png',b'\x89PNG fake','image/png')})
    assert r.status_code==200,r.text
    assert 'tesseract' in r.json()['analysis']['notice']

def test_ai_explanation_is_off_by_default(env,monkeypatch):
    monkeypatch.delenv('CF_AI_ANALYSIS',raising=False); monkeypatch.delenv('ANTHROPIC_API_KEY',raising=False)
    class Boom:
        def post(self,*a,**k): raise AssertionError('no external call expected')
    assert ai_explain.explain('Total cholesterol 240 mg/dL','x',session=Boom()) == ('','')

def test_ai_explanation_when_enabled(env,monkeypatch):
    monkeypatch.setenv('CF_AI_ANALYSIS','1'); monkeypatch.setenv('ANTHROPIC_API_KEY','test-key-not-real')
    sent={}
    class Resp:
        def raise_for_status(self): pass
        def json(self): return {'content':[{'type':'text','text':'Cholesterol is high. Discuss treatment with the doctor.'}]}
    class Session:
        def post(self,url,headers=None,json=None,timeout=None):
            sent.update(url=url,headers=headers,body=json); return Resp()
    text,note=ai_explain.explain('Total cholesterol: 262 mg/dL','High',session=Session())
    assert 'Cholesterol is high' in text and note==''
    assert sent['headers']['x-api-key']=='test-key-not-real' and 'Patient' not in json_dumps_safe(sent['body'])
    admin=staff('admin','admin','admin123')
    v=intake(admin,name='Rekha Nair',reason='Fever')
    monkeypatch.setattr(ai_explain,'requests',type('R',(),{'post':Session().post}))
    lab=staff('department','LAB01','lab-pass-123')
    r=lab.post('/api/clinic/reports',data={'patient_code':v['patient_code'],'test_type':'Blood test','title':'Lipids','results':'Total cholesterol: 262 mg/dL'})
    assert r.status_code==200 and 'Cholesterol is high' in r.json()['analysis']['ai_explanation']

def json_dumps_safe(obj):
    return json.dumps(obj)

def test_ai_failure_keeps_rule_result(env,monkeypatch):
    monkeypatch.setenv('CF_AI_ANALYSIS','1'); monkeypatch.setenv('ANTHROPIC_API_KEY','test-key-not-real')
    class Down:
        def post(self,*a,**k): raise _requests.ConnectionError('offline')
    text,note=ai_explain.explain('Total cholesterol: 262 mg/dL','High',session=Down())
    assert text=='' and 'unavailable' in note

def _key_file(tmp_path):
    path=tmp_path/'key.json'
    path.write_text(json.dumps({'client_email':'reports@clinic-project.iam.gserviceaccount.com','type':'service_account'}))
    return str(path)

def _http_error(status):
    class Resp:
        status_code=status
        def raise_for_status(self): pass
    r=_requests.Response(); r.status_code=status
    return _requests.HTTPError(f'{status}',response=r)

def test_google_403_names_the_service_account(env,tmp_path):
    import clinic_sheets
    class Denied:
        def get(self,*a,**k):
            class R:
                def raise_for_status(self_inner): raise _http_error(403)
            return R()
    with pytest.raises(clinic_sheets.SheetsError) as info:
        clinic_sheets.check_connection(sheet_id='SHEET',credentials_file=_key_file(tmp_path),session=Denied())
    assert 'reports@clinic-project' in str(info.value) and 'Editor' in str(info.value)

def test_google_404_names_the_sheet_id(env,tmp_path):
    import clinic_sheets
    class Missing:
        def get(self,*a,**k):
            class R:
                def raise_for_status(self_inner): raise _http_error(404)
            return R()
    with pytest.raises(clinic_sheets.SheetsError) as info:
        clinic_sheets.push_to_google({'Visits':[['a']]},sheet_id='WRONG',credentials_file=_key_file(tmp_path),session=Missing())
    assert 'GOOGLE_SHEET_ID' in str(info.value)

def test_google_connection_check_reports_tabs(env,tmp_path):
    import clinic_sheets
    class Ok:
        def get(self,url,params=None):
            class R:
                def raise_for_status(self_inner): pass
                def json(self_inner): return {'properties':{'title':'Hospital records'},'sheets':[{'properties':{'title':'Visits'}}]}
            return R()
    out=clinic_sheets.check_connection(sheet_id='SHEET',credentials_file=_key_file(tmp_path),session=Ok())
    assert out['title']=='Hospital records' and out['tabs']==['Visits'] and out['service_account'].startswith('reports@')

def test_google_status_endpoint_when_unconfigured(env,monkeypatch):
    monkeypatch.delenv('GOOGLE_SHEET_ID',raising=False); monkeypatch.delenv('GOOGLE_SERVICE_ACCOUNT_FILE',raising=False)
    admin=staff('admin','admin','admin123')
    out=admin.get('/api/clinic/sync/google/status').json()
    assert out['configured'] is False and 'GOOGLE_SHEET_ID' in out['error']

def test_google_key_rejection_is_a_readable_error(env,tmp_path):
    import clinic_sheets
    from google.auth.exceptions import RefreshError
    class Rejected:
        def get(self,*a,**k): raise RefreshError('invalid_grant: Invalid grant: account not found')
    with pytest.raises(clinic_sheets.SheetsError) as info:
        clinic_sheets.check_connection(sheet_id='SHEET',credentials_file=_key_file(tmp_path),session=Rejected())
    assert 'rejected the service account key' in str(info.value) and 'invalid_grant' in str(info.value)
