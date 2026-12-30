"""Clinic workflow: reception intake, doctor queue and consultation, prescriptions, test requests,
department report uploads, patient report view, Excel and Google Sheets exchange.

Roles: admin (reception), doctor, department (lab / radiology / cardiology ... staff), patient.
"""
import json, random
from contextlib import closing
from typing import Literal
from fastapi import APIRouter, Cookie, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response as RawResponse
from pydantic import BaseModel, Field

from analysis import analyse_text, case_summary
import ai_explain, clinic_sheets, ocr
from portal import connect, csrf_guard, current_user, audit, utc_now, clinic_now, CLINIC_TZ, taken, hash_password

router=APIRouter(prefix='/api/clinic',dependencies=[Depends(csrf_guard)])

REASONS=['Fever','Cold and cough','Stomach pain','Chest pain','Breathing difficulty','Fainting','Headache','Injury','Blood pressure check','Other']
PRIORITY_REASONS={'Chest pain','Breathing difficulty','Fainting'}
TEST_TYPES={'Blood test':'Pathology','Scan (X-ray / CT / MRI)':'Radiology','Echo / heart scan':'Cardiology','ECG':'Cardiology','Blood pressure check':'Nursing','Other':''}
ALLOWED_UPLOADS={'.pdf':'application/pdf','.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg','.csv':'text/csv'}
MAX_UPLOAD=5_000_000
OPEN_STATUSES=('Waiting','With doctor','Awaiting tests','Ready for review')

SCHEMA='''
CREATE TABLE IF NOT EXISTS visits(id INTEGER PRIMARY KEY, patient_id INTEGER NOT NULL REFERENCES patients(id), doctor_id INTEGER REFERENCES doctors(id), reason TEXT NOT NULL, details TEXT NOT NULL DEFAULT '', priority TEXT NOT NULL DEFAULT 'Routine', status TEXT NOT NULL DEFAULT 'Waiting', notes TEXT NOT NULL DEFAULT '', outcome TEXT, arrived_at TEXT NOT NULL, closed_at TEXT, created_by TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS prescriptions(id INTEGER PRIMARY KEY, visit_id INTEGER NOT NULL REFERENCES visits(id), patient_id INTEGER NOT NULL REFERENCES patients(id), doctor_id INTEGER NOT NULL REFERENCES doctors(id), medicines TEXT NOT NULL, instructions TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS test_requests(id INTEGER PRIMARY KEY, visit_id INTEGER NOT NULL REFERENCES visits(id), patient_id INTEGER NOT NULL REFERENCES patients(id), doctor_id INTEGER NOT NULL REFERENCES doctors(id), test_type TEXT NOT NULL, department TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'Requested', created_at TEXT NOT NULL, report_id INTEGER);
CREATE TABLE IF NOT EXISTS reports(id INTEGER PRIMARY KEY, patient_id INTEGER NOT NULL REFERENCES patients(id), visit_id INTEGER REFERENCES visits(id), request_id INTEGER REFERENCES test_requests(id), test_type TEXT NOT NULL, title TEXT NOT NULL, department TEXT NOT NULL, uploaded_by TEXT NOT NULL, uploaded_at TEXT NOT NULL, results TEXT NOT NULL DEFAULT '', filename TEXT, mime TEXT, content BLOB, analysis TEXT NOT NULL DEFAULT '{}');
'''

def init_clinic():
    with closing(connect()) as db:
        db.executescript(SCHEMA)
        cols={r['name'] for r in db.execute('PRAGMA table_info(patients)')}
        for col,kind in {'age':'INTEGER','sex':'TEXT','phone':'TEXT'}.items():
            if col not in cols: db.execute(f'ALTER TABLE patients ADD COLUMN {col} {kind}')
        db.commit()

# ---------- models ----------
class IntakeIn(BaseModel):
    name:str=Field(min_length=2,max_length=100); phone:str|None=Field(default=None,max_length=20)
    age:int|None=Field(default=None,ge=0,le=120); sex:str|None=Field(default=None,max_length=10)
    patient_code:str|None=Field(default=None,max_length=30); reason:str=Field(max_length=60)
    details:str=Field(default='',max_length=500); doctor_id:int
    create_login:bool=False; password:str|None=Field(default=None,min_length=8,max_length=128)
class ConsultIn(BaseModel):
    notes:str=Field(min_length=1,max_length=2000)
class PrescriptionIn(BaseModel):
    medicines:str=Field(min_length=3,max_length=2000); instructions:str=Field(default='',max_length=2000)
class RequestIn(BaseModel):
    test_type:str=Field(max_length=60); department:str|None=Field(default=None,max_length=80); note:str=Field(default='',max_length=300)
class CloseIn(BaseModel):
    outcome:Literal['Complete','Clear']
class DepartmentIn(BaseModel):
    login:str=Field(min_length=3,max_length=30); name:str=Field(min_length=2,max_length=80); password:str=Field(min_length=8,max_length=128)

# ---------- helpers ----------
def now(): return utc_now().isoformat(timespec='seconds')

def doctor_row(db,u):
    return db.execute('SELECT id FROM doctors WHERE user_id=?',(u['id'],)).fetchone()

def patient_code_for(db,code):
    return db.execute('SELECT * FROM patients WHERE lower(patient_code)=lower(?)',(code.strip(),)).fetchone()

def new_patient_code(db):
    while True:
        code='MRN'+str(random.randint(100000,999999))
        if not db.execute('SELECT 1 FROM patients WHERE patient_code=?',(code,)).fetchone(): return code

def create_intake(db,actor,data):
    """Create (or reuse) the patient and open a visit. data is an IntakeIn-compatible object."""
    if data.reason not in REASONS: raise HTTPException(422,'Choose a reason from the list.')
    doc=db.execute('SELECT d.id,u.name FROM doctors d JOIN users u ON u.id=d.user_id WHERE d.id=?',(data.doctor_id,)).fetchone()
    if not doc: raise HTTPException(422,'Select a valid doctor.')
    code=(data.patient_code or '').strip()
    patient=patient_code_for(db,code) if code else None
    if not patient and (data.phone or '').strip():
        same=db.execute('SELECT patient_code FROM patients WHERE lower(name)=lower(?) AND phone=?',(data.name.strip(),data.phone.strip())).fetchone()
        if same: raise HTTPException(409,f"This patient is already registered as {same['patient_code']}. Enter that patient ID to add a visit instead.")
    if not patient:
        code=code or new_patient_code(db)
        if taken(db,'patients',code,'patient_code'): raise HTTPException(409,'Patient ID already exists.')
        cur=db.execute('INSERT INTO patients(patient_code,name,reason,age,sex,phone) VALUES(?,?,?,?,?,?)',(code,data.name.strip(),data.reason,data.age,data.sex,(data.phone or '').strip()))
        patient=db.execute('SELECT * FROM patients WHERE id=?',(cur.lastrowid,)).fetchone()
    else:
        db.execute('UPDATE patients SET age=COALESCE(?,age),sex=COALESCE(?,sex),phone=COALESCE(NULLIF(?,\'\'),phone) WHERE id=?',(data.age,data.sex,(data.phone or '').strip(),patient['id']))
    if data.create_login:
        if patient['user_id'] is None:
            if not data.password: raise HTTPException(422,'Enter a password of at least 8 characters to create a patient login.')
            if taken(db,'users',patient['patient_code']): raise HTTPException(409,'A login with this patient ID already exists.')
            cur=db.execute('INSERT INTO users(login,password,role,name) VALUES(?,?,?,?)',(patient['patient_code'],hash_password(data.password),'patient',patient['name']))
            db.execute('UPDATE patients SET user_id=? WHERE id=?',(cur.lastrowid,patient['id']))
    priority='Priority' if data.reason in PRIORITY_REASONS else 'Routine'
    cur=db.execute('INSERT INTO visits(patient_id,doctor_id,reason,details,priority,status,arrived_at,created_by) VALUES(?,?,?,?,?,?,?,?)',
                   (patient['id'],doc['id'],data.reason,data.details.strip(),priority,'Waiting',now(),actor['login']))
    audit(db,actor['login'],'visit_registered',f"visit {cur.lastrowid} for {patient['patient_code']} ({data.reason}, {priority})")
    return {'visit_id':cur.lastrowid,'patient_code':patient['patient_code'],'priority':priority}

def visit_query(where='',args=()):
    sql=('SELECT v.*,p.name AS patient_name,p.patient_code,p.age,p.sex,p.phone,d.specialty,du.name AS doctor_name,p.user_id AS patient_user_id,d.user_id AS doctor_user_id '
         'FROM visits v JOIN patients p ON p.id=v.patient_id LEFT JOIN doctors d ON d.id=v.doctor_id LEFT JOIN users du ON du.id=d.user_id ')+where
    return sql,args

def load_visit(db,visit_id):
    sql,_=visit_query('WHERE v.id=?')
    row=db.execute(sql,(visit_id,)).fetchone()
    if not row: raise HTTPException(404,'Visit not found.')
    return dict(row)

def check_visit_access(db,u,visit):
    if u['role']=='admin': return
    if u['role']=='doctor' and visit['doctor_user_id']==u['id']: return
    if u['role']=='patient' and visit['patient_user_id']==u['id']: return
    raise HTTPException(403,'Access not permitted.')

REPORT_COLUMNS=('r.id,r.patient_id,r.visit_id,r.request_id,r.test_type,r.title,r.department,r.uploaded_by,r.uploaded_at,r.results,r.filename,r.mime,r.analysis,'
                '(r.content IS NOT NULL) AS has_file,p.name AS patient_name,p.patient_code')

def report_rows(db,u,extra='',args=()):
    base=f'SELECT {REPORT_COLUMNS} FROM reports r JOIN patients p ON p.id=r.patient_id '
    if u['role']=='admin': where,params='WHERE 1=1',()
    elif u['role']=='patient': where,params='WHERE p.user_id=?',(u['id'],)
    elif u['role']=='department': where,params='WHERE r.uploaded_by=?',(u['login'],)
    else:
        d=doctor_row(db,u)
        if not d: return []
        where='WHERE (EXISTS(SELECT 1 FROM visits v WHERE v.patient_id=p.id AND v.doctor_id=?) OR EXISTS(SELECT 1 FROM appointments a WHERE a.patient_id=p.id AND a.doctor_id=?) OR EXISTS(SELECT 1 FROM patient_assignments pa WHERE pa.patient_id=p.id AND pa.doctor_id=?))'
        params=(d['id'],d['id'],d['id'])
    rows=db.execute(base+where+(' '+extra if extra else '')+' ORDER BY r.id DESC',params+tuple(args)).fetchall()
    out=[]
    for r in rows:
        item=dict(r); item['analysis']=json.loads(item.get('analysis') or '{}'); item['has_file']=bool(item['has_file']); out.append(item)
    return out

def visible_report(db,u,report_id):
    rows=report_rows(db,u,'AND r.id=?',(report_id,))
    if not rows: raise HTTPException(404,'Report not found or not visible to your account.')
    return rows[0]

def open_requests(db,visit_id):
    return db.execute("SELECT * FROM test_requests WHERE visit_id=? AND status='Requested'",(visit_id,)).fetchall()

# ---------- staff: departments ----------
@router.get('/departments')
def departments(cf_session:str|None=Cookie(default=None)):
    current_user(cf_session)
    with closing(connect()) as db:
        return [dict(r) for r in db.execute("SELECT login,name FROM users WHERE role='department' ORDER BY name")]

@router.post('/departments')
def add_department(data:DepartmentIn,cf_session:str|None=Cookie(default=None)):
    u=current_user(cf_session,{'admin'})
    with closing(connect()) as db:
        if taken(db,'users',data.login.strip()): raise HTTPException(409,'This login is already in use.')
        db.execute("INSERT INTO users(login,password,role,name) VALUES(?,?,?,?)",(data.login.strip(),hash_password(data.password),'department',data.name.strip()))
        audit(db,u['login'],'department_added',f'{data.login.strip()} ({data.name.strip()})'); db.commit()
    return {'ok':True}

@router.get('/test-types')
def test_types(cf_session:str|None=Cookie(default=None)):
    current_user(cf_session)
    return [{'test_type':k,'department':v} for k,v in TEST_TYPES.items()]

@router.get('/reasons')
def reasons(cf_session:str|None=Cookie(default=None)):
    current_user(cf_session)
    return {'reasons':REASONS,'priority':sorted(PRIORITY_REASONS)}

# ---------- reception ----------
@router.post('/intake')
def intake(data:IntakeIn,cf_session:str|None=Cookie(default=None)):
    u=current_user(cf_session,{'admin'})
    with closing(connect()) as db:
        result=create_intake(db,u,data); db.commit()
    return result

@router.get('/queue')
def queue(cf_session:str|None=Cookie(default=None)):
    u=current_user(cf_session,{'admin','doctor'})
    placeholders=','.join('?'*len(OPEN_STATUSES))
    with closing(connect()) as db:
        if u['role']=='admin':
            sql,args=visit_query(f"WHERE v.status IN ({placeholders}) ORDER BY (v.priority='Priority') DESC, v.arrived_at",OPEN_STATUSES)
        else:
            d=doctor_row(db,u)
            if not d: return []
            sql,args=visit_query(f"WHERE v.status IN ({placeholders}) AND v.doctor_id=? ORDER BY (v.priority='Priority') DESC, v.arrived_at",OPEN_STATUSES+(d['id'],))
        return [dict(r) for r in db.execute(sql,args)]

@router.get('/visits')
def visits(cf_session:str|None=Cookie(default=None),limit:int=Query(100,ge=1,le=500)):
    u=current_user(cf_session,{'admin','doctor','patient'})
    with closing(connect()) as db:
        if u['role']=='admin': sql,args=visit_query('ORDER BY v.arrived_at DESC LIMIT ?',(limit,))
        elif u['role']=='patient': sql,args=visit_query('WHERE p.user_id=? ORDER BY v.arrived_at DESC LIMIT ?',(u['id'],limit))
        else:
            d=doctor_row(db,u)
            if not d: return []
            sql,args=visit_query('WHERE v.doctor_id=? ORDER BY v.arrived_at DESC LIMIT ?',(d['id'],limit))
        return [dict(r) for r in db.execute(sql,args)]

@router.get('/visits/{visit_id}')
def visit_detail(visit_id:int,cf_session:str|None=Cookie(default=None)):
    u=current_user(cf_session,{'admin','doctor','patient'})
    with closing(connect()) as db:
        visit=load_visit(db,visit_id); check_visit_access(db,u,visit)
        prescriptions=[dict(r) for r in db.execute('SELECT * FROM prescriptions WHERE visit_id=? ORDER BY id',(visit_id,))]
        requests=[dict(r) for r in db.execute('SELECT * FROM test_requests WHERE visit_id=? ORDER BY id',(visit_id,))]
        reports=report_rows(db,u,'AND p.id=?',(visit['patient_id'],))
        return {'visit':visit,'prescriptions':prescriptions,'requests':requests,'reports':reports,
                'history':[dict(r) for r in db.execute('SELECT id,arrived_at,reason,status,outcome FROM visits WHERE patient_id=? AND id<>? ORDER BY id DESC',(visit['patient_id'],visit_id))]}

@router.get('/visits/{visit_id}/summary')
def visit_summary(visit_id:int,cf_session:str|None=Cookie(default=None)):
    u=current_user(cf_session,{'admin','doctor','patient'})
    with closing(connect()) as db:
        visit=load_visit(db,visit_id); check_visit_access(db,u,visit)
        reports=report_rows(db,u,'AND p.id=?',(visit['patient_id'],))
        requests=[dict(r) for r in db.execute('SELECT * FROM test_requests WHERE visit_id=?',(visit_id,))]
        prescriptions=[dict(r) for r in db.execute('SELECT * FROM prescriptions WHERE visit_id=?',(visit_id,))]
    return case_summary(visit,reports,requests,prescriptions)

# ---------- doctor ----------
@router.post('/visits/{visit_id}/consult')
def consult(visit_id:int,data:ConsultIn,cf_session:str|None=Cookie(default=None)):
    u=current_user(cf_session,{'doctor'})
    with closing(connect()) as db:
        visit=load_visit(db,visit_id); check_visit_access(db,u,visit)
        if visit['status']=='Closed': raise HTTPException(409,'This visit is closed.')
        line=f"[{clinic_now().strftime('%Y-%m-%d %H:%M')} {CLINIC_TZ.key}] {data.notes.strip()}"
        notes=(visit['notes']+'\n' if visit['notes'] else '')+line
        db.execute("UPDATE visits SET notes=?,status=CASE WHEN status='Waiting' THEN 'With doctor' ELSE status END WHERE id=?",(notes,visit_id))
        audit(db,u['login'],'consultation_note',f'visit {visit_id}'); db.commit()
    return {'ok':True}

@router.post('/visits/{visit_id}/prescription')
def prescribe(visit_id:int,data:PrescriptionIn,cf_session:str|None=Cookie(default=None)):
    u=current_user(cf_session,{'doctor'})
    with closing(connect()) as db:
        visit=load_visit(db,visit_id); check_visit_access(db,u,visit)
        if visit['status']=='Closed': raise HTTPException(409,'This visit is closed.')
        cur=db.execute('INSERT INTO prescriptions(visit_id,patient_id,doctor_id,medicines,instructions,created_at) VALUES(?,?,?,?,?,?)',
                       (visit_id,visit['patient_id'],visit['doctor_id'],data.medicines.strip(),data.instructions.strip(),now()))
        audit(db,u['login'],'prescription_written',f'visit {visit_id}'); db.commit()
    return {'id':cur.lastrowid}

@router.post('/visits/{visit_id}/requests')
def request_test(visit_id:int,data:RequestIn,cf_session:str|None=Cookie(default=None)):
    u=current_user(cf_session,{'doctor'})
    if data.test_type not in TEST_TYPES: raise HTTPException(422,'Choose a test type from the list.')
    department=(data.department or TEST_TYPES[data.test_type]).strip()
    if not department: raise HTTPException(422,'Enter the department that should perform this test.')
    with closing(connect()) as db:
        visit=load_visit(db,visit_id); check_visit_access(db,u,visit)
        if visit['status']=='Closed': raise HTTPException(409,'This visit is closed.')
        cur=db.execute("INSERT INTO test_requests(visit_id,patient_id,doctor_id,test_type,department,note,status,created_at) VALUES(?,?,?,?,?,?,'Requested',?)",
                       (visit_id,visit['patient_id'],visit['doctor_id'],data.test_type,department,data.note.strip(),now()))
        db.execute("UPDATE visits SET status='Awaiting tests' WHERE id=?",(visit_id,))
        audit(db,u['login'],'test_requested',f'visit {visit_id}: {data.test_type} for {department}'); db.commit()
    return {'id':cur.lastrowid}

@router.post('/visits/{visit_id}/close')
def close_visit(visit_id:int,data:CloseIn,cf_session:str|None=Cookie(default=None)):
    u=current_user(cf_session,{'doctor'})
    with closing(connect()) as db:
        visit=load_visit(db,visit_id); check_visit_access(db,u,visit)
        if visit['status']=='Closed': raise HTTPException(409,'This visit is already closed.')
        if open_requests(db,visit_id): raise HTTPException(422,'Tests are still pending for this visit. Wait for the reports before closing.')
        db.execute("UPDATE visits SET status='Closed',outcome=?,closed_at=? WHERE id=?",(data.outcome,now(),visit_id))
        audit(db,u['login'],'visit_closed',f'visit {visit_id}: {data.outcome}'); db.commit()
    return {'ok':True}

# ---------- departments ----------
@router.get('/requests')
def requests_list(cf_session:str|None=Cookie(default=None)):
    u=current_user(cf_session,{'admin','doctor','department'})
    with closing(connect()) as db:
        base=('SELECT t.*,p.name AS patient_name,p.patient_code,v.reason AS visit_reason,v.status AS visit_status FROM test_requests t '
              'JOIN patients p ON p.id=t.patient_id JOIN visits v ON v.id=t.visit_id ')
        if u['role']=='admin': rows=db.execute(base+'ORDER BY t.id DESC LIMIT 200')
        elif u['role']=='department': rows=db.execute(base+'WHERE lower(t.department)=lower(?) ORDER BY t.id DESC LIMIT 200',(u['name'],))
        else:
            d=doctor_row(db,u)
            rows=db.execute(base+'WHERE t.doctor_id=? ORDER BY t.id DESC LIMIT 200',(d['id'],)) if d else []
        return [dict(r) for r in rows]

def _store_report(db,u,patient,test_type,title,results,request,upload):
    content=None; filename=None; mime=None; pdf_text=''; ocr_note=''
    if upload is not None:
        name=(upload.filename or 'upload').lower()
        ext=next((e for e in ALLOWED_UPLOADS if name.endswith(e)),None)
        if not ext: raise HTTPException(400,'Upload a PDF, PNG, JPG or CSV file.')
        content=upload.file.read(MAX_UPLOAD+1)
        if len(content)>MAX_UPLOAD: raise HTTPException(413,'File too large (5 MB maximum).')
        filename=upload.filename; mime=ALLOWED_UPLOADS[ext]
        if ext=='.pdf':
            try:
                import pymupdf
                with pymupdf.open(stream=content,filetype='pdf') as doc:
                    if len(doc)>30: raise HTTPException(413,'PDF has more than 30 pages.')
                    pdf_text='\n'.join(p.get_text() for p in doc)
            except HTTPException: raise
            except Exception: raise HTTPException(400,'Unable to read this PDF. Use a PDF, image or CSV file, or type the results.')
            if not pdf_text.strip():
                pdf_text,ocr_note=ocr.extract(content,mime)   # scanned PDF: read the page images
        elif ext=='.csv':
            pdf_text=content.decode('utf-8','replace')[:20000]
        else:
            pdf_text,ocr_note=ocr.extract(content,mime)       # photo or scan of a report
    if not results.strip() and not pdf_text.strip() and content is None:
        raise HTTPException(422,'Add the results as text or attach a file.')
    text=(results+'\n'+pdf_text).strip()
    analysis=analyse_text(text)
    if upload is not None and not text:
        analysis['summary']='The file was stored, but no text could be read from it. A clinician must read the report.'
    if ocr_note:
        analysis['notice']=ocr_note
    ai_text,ai_note=ai_explain.explain(text,analysis['summary'])
    if ai_text:
        analysis['ai_explanation']=ai_text; analysis['ai_model']=ai_explain.MODEL
    if ai_note:
        analysis['ai_note']=ai_note
    cur=db.execute('INSERT INTO reports(patient_id,visit_id,request_id,test_type,title,department,uploaded_by,uploaded_at,results,filename,mime,content,analysis) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                   (patient['id'],request['visit_id'] if request else None,request['id'] if request else None,test_type,title,u['name'],u['login'],now(),results.strip(),filename,mime,content,json.dumps(analysis)))
    if request is not None:
        db.execute("UPDATE test_requests SET status='Completed',report_id=? WHERE id=?",(cur.lastrowid,request['id']))
        if not open_requests(db,request['visit_id']):
            db.execute("UPDATE visits SET status='Ready for review' WHERE id=? AND status='Awaiting tests'",(request['visit_id'],))
    audit(db,u['login'],'report_uploaded',f"{patient['patient_code']}: {title}")
    return cur.lastrowid,analysis

@router.post('/reports')
def upload_report(patient_code:str=Form(...),test_type:str=Form(...),title:str=Form(...),results:str=Form(''),request_id:int|None=Form(None),file:UploadFile|None=File(None),cf_session:str|None=Cookie(default=None)):
    u=current_user(cf_session,{'department'})
    if len(title.strip())<3: raise HTTPException(422,'Give the report a title of at least 3 characters.')
    with closing(connect()) as db:
        patient=patient_code_for(db,patient_code)
        if not patient: raise HTTPException(404,'No patient with that ID.')
        request=None
        if request_id:
            request=db.execute('SELECT * FROM test_requests WHERE id=?',(request_id,)).fetchone()
            if not request or request['patient_id']!=patient['id'] or request['department'].lower()!=u['name'].lower() or request['status']!='Requested':
                raise HTTPException(422,'That test request is not open for your department and this patient.')
        report_id,analysis=_store_report(db,u,patient,test_type,title.strip(),results or '',request,file)
        db.commit()
    return {'id':report_id,'analysis':analysis}

@router.post('/reports/import')
def import_results(file:UploadFile=File(...),cf_session:str|None=Cookie(default=None)):
    """Excel results sheet from a department. Columns: Patient ID, Test type, Title, Results."""
    u=current_user(cf_session,{'department'})
    try: rows=clinic_sheets.read_first_sheet(file.file.read(MAX_UPLOAD+1))
    except ValueError as exc: raise HTTPException(400,str(exc))
    header=[str(c or '').strip().lower() for c in (rows[0] if rows else [])]
    need=['patient id','test type','title','results']
    if not all(n in header for n in need): raise HTTPException(422,'The first row must contain the columns: Patient ID, Test type, Title, Results.')
    idx={n:header.index(n) for n in need}
    created=[]; errors=[]
    with closing(connect()) as db:
        for line,row in enumerate(rows[1:],start=2):
            cells=[str(c).strip() if c is not None else '' for c in row]
            if not any(cells): continue
            code,ttype,title,results=(cells[idx[n]] if idx[n]<len(cells) else '' for n in need)
            patient=patient_code_for(db,code) if code else None
            if not patient: errors.append(f'Row {line}: no patient with ID "{code}".'); continue
            if len(title)<3 or not results: errors.append(f'Row {line}: title and results are required.'); continue
            report_id,analysis=_store_report(db,u,patient,ttype or 'Other',title,results,None,None)
            created.append({'row':line,'report_id':report_id,'patient_code':patient['patient_code'],'overall':analysis['overall']})
        db.commit()
    return {'created':created,'errors':errors}

@router.get('/reports')
def reports(cf_session:str|None=Cookie(default=None)):
    u=current_user(cf_session)
    with closing(connect()) as db:
        return report_rows(db,u)

@router.get('/reports/{report_id}/file')
def report_file(report_id:int,cf_session:str|None=Cookie(default=None)):
    u=current_user(cf_session)
    with closing(connect()) as db:
        visible_report(db,u,report_id)
        row=db.execute('SELECT content,mime,filename FROM reports WHERE id=?',(report_id,)).fetchone()
    if not row or row['content'] is None: raise HTTPException(404,'This report has no attached file.')
    safe=''.join(c for c in (row['filename'] or 'report') if c.isalnum() or c in '._- ')
    return RawResponse(row['content'],media_type=row['mime'] or 'application/octet-stream',
                       headers={'Content-Disposition':f'attachment; filename="{safe}"','X-Content-Type-Options':'nosniff','Cache-Control':'no-store'})

@router.get('/prescriptions')
def prescriptions(cf_session:str|None=Cookie(default=None)):
    u=current_user(cf_session,{'patient','doctor','admin'})
    with closing(connect()) as db:
        sql=('SELECT rx.*,p.name AS patient_name,p.patient_code,du.name AS doctor_name FROM prescriptions rx JOIN patients p ON p.id=rx.patient_id '
             'JOIN doctors d ON d.id=rx.doctor_id JOIN users du ON du.id=d.user_id ')
        if u['role']=='patient': rows=db.execute(sql+'WHERE p.user_id=? ORDER BY rx.id DESC',(u['id'],))
        elif u['role']=='doctor':
            d=doctor_row(db,u); rows=db.execute(sql+'WHERE rx.doctor_id=? ORDER BY rx.id DESC',(d['id'],)) if d else []
        else: rows=db.execute(sql+'ORDER BY rx.id DESC LIMIT 200')
        return [dict(r) for r in rows]

# ---------- Excel and Google Sheets ----------
INTAKE_HEADERS=['Name','Phone','Age','Sex','Patient ID','Reason','Details','Doctor code']

def export_sheets(db):
    visits_rows=[['Visit ID','Arrived (UTC)','Priority','Status','Outcome','Patient ID','Patient name','Age','Sex','Phone','Reason','Details','Doctor','Notes']]
    for v in db.execute('SELECT v.*,p.name AS patient_name,p.patient_code,p.age,p.sex,p.phone,du.name AS doctor_name FROM visits v JOIN patients p ON p.id=v.patient_id LEFT JOIN doctors d ON d.id=v.doctor_id LEFT JOIN users du ON du.id=d.user_id ORDER BY v.id'):
        visits_rows.append([v['id'],v['arrived_at'],v['priority'],v['status'],v['outcome'] or '',v['patient_code'],v['patient_name'],v['age'] or '',v['sex'] or '',v['phone'] or '',v['reason'],v['details'],v['doctor_name'] or '',v['notes']])
    patient_rows=[['Patient ID','Name','Age','Sex','Phone','Has login','Registered reason']]
    for p in db.execute('SELECT * FROM patients ORDER BY id'):
        patient_rows.append([p['patient_code'],p['name'],p['age'] or '',p['sex'] or '',p['phone'] or '','Yes' if p['user_id'] else 'No',p['reason']])
    report_rows_out=[['Report ID','Uploaded (UTC)','Patient ID','Patient name','Test type','Title','Department','Uploaded by','Results','Overall finding','Has file']]
    for r in db.execute('SELECT r.*,p.name AS patient_name,p.patient_code,(r.content IS NOT NULL) AS has_file FROM reports r JOIN patients p ON p.id=r.patient_id ORDER BY r.id'):
        a=json.loads(r['analysis'] or '{}')
        report_rows_out.append([r['id'],r['uploaded_at'],r['patient_code'],r['patient_name'],r['test_type'],r['title'],r['department'],r['uploaded_by'],r['results'],a.get('overall',''),'Yes' if r['has_file'] else 'No'])
    doctor_rows=[['Doctor code','Name','Specialty','Available','Start','End']]
    for d in db.execute('SELECT u.login,u.name,d.specialty,d.available,d.start_time,d.end_time FROM doctors d JOIN users u ON u.id=d.user_id ORDER BY u.name'):
        doctor_rows.append([d['login'],d['name'],d['specialty'],'Yes' if d['available'] else 'No',d['start_time'],d['end_time']])
    request_rows=[['Request ID','Created (UTC)','Patient ID','Test type','Department','Status','Visit ID']]
    for t in db.execute('SELECT t.*,p.patient_code FROM test_requests t JOIN patients p ON p.id=t.patient_id ORDER BY t.id'):
        request_rows.append([t['id'],t['created_at'],t['patient_code'],t['test_type'],t['department'],t['status'],t['visit_id']])
    rx_rows=[['Prescription ID','Created (UTC)','Patient ID','Visit ID','Medicines','Instructions']]
    for x in db.execute('SELECT rx.*,p.patient_code FROM prescriptions rx JOIN patients p ON p.id=rx.patient_id ORDER BY rx.id'):
        rx_rows.append([x['id'],x['created_at'],x['patient_code'],x['visit_id'],x['medicines'],x['instructions']])
    return {'Visits':visits_rows,'Patients':patient_rows,'Reports':report_rows_out,'Requests':request_rows,'Prescriptions':rx_rows,'Doctors':doctor_rows}

XLSX_TYPE='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'

@router.get('/export.xlsx')
def export_xlsx(cf_session:str|None=Cookie(default=None)):
    u=current_user(cf_session,{'admin'})
    with closing(connect()) as db:
        data=clinic_sheets.build_workbook(export_sheets(db))
        audit(db,u['login'],'excel_exported'); db.commit()
    return RawResponse(data,media_type=XLSX_TYPE,headers={'Content-Disposition':'attachment; filename="cardiofusion-records.xlsx"','Cache-Control':'no-store'})

@router.get('/intake-template.xlsx')
def intake_template(cf_session:str|None=Cookie(default=None)):
    current_user(cf_session,{'admin'})
    data=clinic_sheets.build_workbook({'Intake':[INTAKE_HEADERS,['Asha Rao','9876543210',54,'Female','','Fever','Three days of fever','DOC001']],'Reasons':[['Reason']]+[[r] for r in REASONS]})
    return RawResponse(data,media_type=XLSX_TYPE,headers={'Content-Disposition':'attachment; filename="intake-template.xlsx"'})

@router.post('/intake/import')
def intake_import(file:UploadFile=File(...),cf_session:str|None=Cookie(default=None)):
    """Reception spreadsheet of arrivals. Blank Patient ID creates a new patient; a known ID adds a visit."""
    u=current_user(cf_session,{'admin'})
    try: rows=clinic_sheets.read_first_sheet(file.file.read(MAX_UPLOAD+1))
    except ValueError as exc: raise HTTPException(400,str(exc))
    header=[str(c or '').strip() for c in (rows[0] if rows else [])]
    if not all(h in header for h in ['Name','Reason','Doctor code']): raise HTTPException(422,'The first row must contain at least: Name, Reason, Doctor code.')
    created=[]; errors=[]
    with closing(connect()) as db:
        doctors={r['login'].lower():r['id'] for r in db.execute('SELECT u.login,d.id FROM doctors d JOIN users u ON u.id=d.user_id')}
        for line,row in enumerate(rows[1:],start=2):
            cells={h:(str(row[i]).strip() if i<len(row) and row[i] is not None else '') for i,h in enumerate(header) if h}
            if not any(cells.values()): continue
            did=doctors.get(cells.get('Doctor code','').lower())
            if not did: errors.append(f"Row {line}: unknown doctor code \"{cells.get('Doctor code','')}\"."); continue
            try:
                age=int(float(cells['Age'])) if cells.get('Age') else None
                data=IntakeIn(name=cells.get('Name',''),phone=cells.get('Phone') or None,age=age,sex=cells.get('Sex') or None,
                              patient_code=cells.get('Patient ID') or None,reason=cells.get('Reason',''),details=cells.get('Details',''),doctor_id=did)
                result=create_intake(db,u,data)
                created.append({'row':line,**result})
            except HTTPException as exc: errors.append(f'Row {line}: {exc.detail}')
            except Exception: errors.append(f'Row {line}: check name, age and reason.')
        db.commit()
    return {'created':created,'errors':errors}

@router.get('/sync/google/status')
def sync_google_status(cf_session:str|None=Cookie(default=None)):
    """Checks access to the configured spreadsheet without writing anything."""
    current_user(cf_session,{'admin'})
    try:
        return {'configured':True,**clinic_sheets.check_connection()}
    except clinic_sheets.SheetsError as exc:
        return {'configured':'not configured' not in str(exc),'error':str(exc)}

@router.post('/sync/google')
def sync_google(cf_session:str|None=Cookie(default=None)):
    u=current_user(cf_session,{'admin'})
    with closing(connect()) as db:
        sheets=export_sheets(db)
    try:
        result=clinic_sheets.push_to_google(sheets)
    except clinic_sheets.SheetsError as exc:
        status=503 if 'not configured' in str(exc) else 502
        raise HTTPException(status,str(exc))
    with closing(connect()) as db:
        audit(db,u['login'],'google_sheets_synced',', '.join(f'{k} {v}' for k,v in result['rows'].items())); db.commit()
    return result
