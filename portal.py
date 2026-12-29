"""Local demonstration portal. Not suitable for real patient information.

Configuration (environment variables):
  CARDIOFUSION_DEMO=1      seed fictional demo accounts and show their passwords on the login page
  CF_ADMIN_PASSWORD=...    when not in demo mode, create the reception 'admin' account with this password
  CF_HTTPS=1               production mode behind a TLS-terminating proxy: Secure cookies, HSTS, HTTP->HTTPS redirect
  CLINIC_TIMEZONE=...      IANA zone for "today" and "now" checks (default Asia/Kolkata)
"""
import hashlib, hmac, os, secrets, sqlite3, threading, time as clock
from collections import defaultdict, deque
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from contextlib import closing
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

def csrf_guard(request:Request):
    # Cross-site forms cannot add custom headers without a CORS preflight, which this API never grants.
    if request.method not in ('GET','HEAD','OPTIONS') and request.headers.get(CSRF_HEADER)!=CSRF_VALUE:
        raise HTTPException(403,'Request blocked: missing security header.')

router=APIRouter(prefix='/api/portal',dependencies=[Depends(csrf_guard)])
ROOT=Path(__file__).resolve().parent
DB=ROOT/'portal-demo.sqlite3'
HOURS_START=time(9,0); HOURS_END=time(18,0)
SESSION_HOURS=8
CLINIC_TZ=ZoneInfo(os.environ.get('CLINIC_TIMEZONE','Asia/Kolkata'))
CSRF_HEADER='x-requested-with'; CSRF_VALUE='cardiofusion-web'
LOGIN_WINDOW=900; LOGIN_MAX_FAILURES=5   # seconds; failures allowed per window per (client, login)

def https_mode(): return os.environ.get('CF_HTTPS','0')=='1'
def demo_mode(): return os.environ.get('CARDIOFUSION_DEMO','0')=='1'

def utc_now():
    # Naive UTC timestamp for session expiry (stored as ISO text).
    return datetime.now(timezone.utc).replace(tzinfo=None)

def clinic_now():
    # Naive wall-clock time in the clinic's timezone, used for "today" and "now" booking checks.
    return datetime.now(CLINIC_TZ).replace(tzinfo=None)

def connect():
    db=sqlite3.connect(DB,timeout=10);db.row_factory=sqlite3.Row;db.execute('PRAGMA foreign_keys=ON');return db

def taken(db,table,value,column='login'):
    # Only the table/column names above are interpolated; values are always bound parameters.
    return db.execute(f'SELECT 1 FROM {table} WHERE lower({column})=lower(?)',(value,)).fetchone() is not None

def audit(db,actor,action,target=''):
    db.execute('INSERT INTO audit_log(at,actor,action,target) VALUES(?,?,?,?)',(utc_now().isoformat(timespec='seconds'),actor or 'anonymous',action,target[:300]))

def hash_password(password,salt=None):
    salt=salt or secrets.token_hex(16); digest=hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),310000).hex();return salt+'$'+digest

def verify_password(password,stored):
    salt=stored.split('$')[0];return hmac.compare_digest(hash_password(password,salt),stored)

# --- login rate limiting (in-memory; per process) ---
_failures=defaultdict(deque); _failures_lock=threading.Lock()

def _limit_key(request:Request,login:str):
    return f"{request.client.host if request.client else 'unknown'}|{login.strip().lower()}"

def login_locked(key):
    with _failures_lock:
        q=_failures[key]; cutoff=clock.monotonic()-LOGIN_WINDOW
        while q and q[0]<cutoff: q.popleft()
        if len(q)>=LOGIN_MAX_FAILURES:
            wait=int(LOGIN_WINDOW-(clock.monotonic()-q[0]))+1
            return max(wait,1)
    return 0

def record_failure(key):
    with _failures_lock: _failures[key].append(clock.monotonic())

def clear_failures(key):
    with _failures_lock: _failures.pop(key,None)

def init_db():
    with closing(connect()) as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, login TEXT UNIQUE NOT NULL, password TEXT NOT NULL, role TEXT NOT NULL, name TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS doctors(id INTEGER PRIMARY KEY, user_id INTEGER UNIQUE REFERENCES users(id), specialty TEXT NOT NULL, available INTEGER NOT NULL DEFAULT 1, start_time TEXT NOT NULL DEFAULT '09:00', end_time TEXT NOT NULL DEFAULT '17:00');
        CREATE TABLE IF NOT EXISTS patients(id INTEGER PRIMARY KEY, patient_code TEXT UNIQUE NOT NULL, user_id INTEGER UNIQUE REFERENCES users(id), name TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '');
        CREATE TABLE IF NOT EXISTS patient_assignments(patient_id INTEGER NOT NULL REFERENCES patients(id),doctor_id INTEGER NOT NULL REFERENCES doctors(id),PRIMARY KEY(patient_id,doctor_id));
        CREATE TABLE IF NOT EXISTS appointments(id INTEGER PRIMARY KEY, patient_id INTEGER NOT NULL REFERENCES patients(id), doctor_id INTEGER NOT NULL REFERENCES doctors(id), appointment_date TEXT NOT NULL, appointment_time TEXT NOT NULL, reason TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Scheduled', UNIQUE(doctor_id,appointment_date,appointment_time));
        CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), expires_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS audit_log(id INTEGER PRIMARY KEY, at TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, target TEXT NOT NULL DEFAULT '');
        ''')
        db.execute('BEGIN IMMEDIATE')
        if demo_mode() and not db.execute('SELECT 1 FROM users LIMIT 1').fetchone():
            users=[('admin','admin123','admin','Reception Admin'),('DOC001','doctor123','doctor','Dr. Ananya Rao'),('DOC002','doctor123','doctor','Dr. Arjun Menon'),('PAT001','patient123','patient','Arun Kumar')]
            for login,password,role,name in users: db.execute('INSERT INTO users(login,password,role,name) VALUES(?,?,?,?)',(login,hash_password(password),role,name))
            for login,specialty in [('DOC001','Cardiology'),('DOC002','General medicine')]:
                uid=db.execute('SELECT id FROM users WHERE login=?',(login,)).fetchone()['id'];db.execute('INSERT INTO doctors(user_id,specialty) VALUES(?,?)',(uid,specialty))
            uid=db.execute('SELECT id FROM users WHERE login=?',('PAT001',)).fetchone()['id'];db.execute('INSERT INTO patients(patient_code,user_id,name,reason) VALUES(?,?,?,?)',('PAT001',uid,'Arun Kumar','Routine consultation'))
        elif not demo_mode() and os.environ.get('CF_ADMIN_PASSWORD') and not db.execute("SELECT 1 FROM users WHERE role='admin' LIMIT 1").fetchone():
            db.execute('INSERT INTO users(login,password,role,name) VALUES(?,?,?,?)',('admin',hash_password(os.environ['CF_ADMIN_PASSWORD']),'admin','Reception Admin'))
        db.commit()

def current_user(token,roles=None):
    if not token: raise HTTPException(401,'Please sign in.')
    with closing(connect()) as db:
        user=db.execute('SELECT u.id,u.login,u.role,u.name FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=? AND s.expires_at>?',(hashlib.sha256(token.encode()).hexdigest(),utc_now().isoformat())).fetchone()
    if not user: raise HTTPException(401,'Session expired. Please sign in again.')
    if roles and user['role'] not in roles: raise HTTPException(403,'Access not permitted.')
    return dict(user)

def flag_conflicts(db,doctor_id,available,start,end):
    """Mark upcoming appointments that fall outside the doctor's new availability; restore them if they fit again."""
    today=clinic_now().date().isoformat()
    flagged=0
    for r in db.execute("SELECT id,appointment_date,appointment_time,status FROM appointments WHERE doctor_id=? AND appointment_date>=? AND status IN ('Scheduled','Needs rescheduling')",(doctor_id,today)).fetchall():
        d=date.fromisoformat(r['appointment_date']); slot=time.fromisoformat(r['appointment_time'])
        fits=available and start<=slot and datetime.combine(d,slot)+timedelta(minutes=30)<=datetime.combine(d,end)
        new_status='Scheduled' if fits else 'Needs rescheduling'
        if new_status!=r['status']: db.execute('UPDATE appointments SET status=? WHERE id=?',(new_status,r['id']))
        if not fits: flagged+=1
    return flagged

class Login(BaseModel):
    login:str=Field(min_length=1,max_length=80);password:str=Field(min_length=1,max_length=128);role:str=Field(max_length=20)
class Register(BaseModel):
    name:str=Field(min_length=2,max_length=100);login:str=Field(min_length=3,max_length=80);password:str=Field(min_length=8,max_length=128)
class DoctorUpdate(BaseModel):
    available:bool;start_time:time;end_time:time
class DoctorCreate(BaseModel):
    doctor_code:str=Field(min_length=3,max_length=30);name:str=Field(min_length=3,max_length=100);specialty:str=Field(min_length=2,max_length=80);password:str=Field(min_length=8,max_length=128)
class AppointmentCreate(BaseModel):
    doctor_id:int;appointment_date:date;appointment_time:time;reason:str=Field(min_length=3,max_length=240)
class ReceptionPatient(BaseModel):
    patient_code:str=Field(min_length=2,max_length=30);name:str=Field(min_length=2,max_length=100);reason:str=Field(min_length=3,max_length=240);doctor_id:int

@router.get('/config')
def config(): return {'demo':demo_mode(),'timezone':str(CLINIC_TZ),'hours':'09:00 – 18:00'}

@router.post('/login')
def login(data:Login,request:Request,response:Response):
    key=_limit_key(request,data.login)
    wait=login_locked(key)
    if wait: raise HTTPException(429,f'Too many failed attempts. Try again in about {max(1,round(wait/60))} minute(s).',headers={'Retry-After':str(wait)})
    with closing(connect()) as db:
        user=db.execute('SELECT * FROM users WHERE lower(login)=lower(?) AND role=?',(data.login.strip(),data.role)).fetchone()
        if not user or not verify_password(data.password,user['password']):
            record_failure(key); audit(db,data.login.strip(),'login_failed',data.role); db.commit()
            raise HTTPException(401,'Incorrect ID or password.')
        clear_failures(key)
        token=secrets.token_urlsafe(32)
        db.execute('DELETE FROM sessions WHERE expires_at<=?',(utc_now().isoformat(),))
        db.execute('INSERT INTO sessions VALUES(?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),user['id'],(utc_now()+timedelta(hours=SESSION_HOURS)).isoformat()))
        audit(db,user['login'],'login'); db.commit()
    response.set_cookie('cf_session',token,httponly=True,samesite='strict',secure=https_mode(),max_age=SESSION_HOURS*3600,path='/')
    return {'role':user['role'],'name':user['name'],'login':user['login']}

@router.post('/register')
def register(data:Register):
    name=data.name.strip();login=data.login.strip()
    if len(name)<2 or len(login)<3:raise HTTPException(422,'Enter a valid name and ID.')
    with closing(connect()) as db:
        # Login is matched case-insensitively, so IDs must be unique ignoring case.
        if taken(db,'users',login) or taken(db,'patients',login,'patient_code'): raise HTTPException(409,'This patient ID is already in use.')
        try:
            cur=db.execute('INSERT INTO users(login,password,role,name) VALUES(?,?,?,?)',(login,hash_password(data.password),'patient',name))
            db.execute('INSERT INTO patients(patient_code,user_id,name) VALUES(?,?,?)',(login,cur.lastrowid,name))
            audit(db,login,'patient_registered'); db.commit()
        except sqlite3.IntegrityError:raise HTTPException(409,'This patient ID is already in use.')
    return {'message':'Account created. Please sign in.'}

@router.post('/logout')
def logout(response:Response,cf_session:str|None=Cookie(default=None)):
    if cf_session:
        with closing(connect()) as db:
            row=db.execute('SELECT u.login FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=?',(hashlib.sha256(cf_session.encode()).hexdigest(),)).fetchone()
            db.execute('DELETE FROM sessions WHERE token_hash=?',(hashlib.sha256(cf_session.encode()).hexdigest(),))
            if row: audit(db,row['login'],'logout')
            db.commit()
    response.delete_cookie('cf_session',path='/');return {'ok':True}

@router.get('/me')
def me(cf_session:str|None=Cookie(default=None)):return current_user(cf_session)

@router.get('/doctors')
def doctors(cf_session:str|None=Cookie(default=None)):
    current_user(cf_session)
    with closing(connect()) as db:return [dict(x) for x in db.execute('SELECT d.id,u.login AS doctor_code,u.name,d.specialty,d.available,d.start_time,d.end_time FROM doctors d JOIN users u ON u.id=d.user_id ORDER BY u.name')]

@router.patch('/doctors/{doctor_id}')
def update_doctor(doctor_id:int,data:DoctorUpdate,cf_session:str|None=Cookie(default=None)):
    u=current_user(cf_session,{'admin'})
    if not (HOURS_START<=data.start_time<data.end_time<=HOURS_END):raise HTTPException(422,'Choose hours between 09:00 and 18:00, with the start before the end.')
    start=data.start_time.strftime('%H:%M');end=data.end_time.strftime('%H:%M')
    with closing(connect()) as db:
        if not db.execute('SELECT 1 FROM doctors WHERE id=?',(doctor_id,)).fetchone():raise HTTPException(404,'Doctor not found.')
        db.execute('UPDATE doctors SET available=?,start_time=?,end_time=? WHERE id=?',(int(data.available),start,end,doctor_id))
        flagged=flag_conflicts(db,doctor_id,data.available,data.start_time,data.end_time)
        audit(db,u['login'],'doctor_availability_changed',f'doctor {doctor_id}: available={data.available}, {start}-{end}, {flagged} appointment(s) need rescheduling')
        db.commit()
    return {'ok':True,'flagged':flagged}

@router.post('/doctors')
def add_doctor(data:DoctorCreate,cf_session:str|None=Cookie(default=None)):
    u=current_user(cf_session,{'admin'});code=data.doctor_code.strip();name=data.name.strip();specialty=data.specialty.strip()
    if len(code)<3 or len(name)<3 or len(specialty)<2:raise HTTPException(422,'Complete all doctor fields.')
    with closing(connect()) as db:
        if taken(db,'users',code): raise HTTPException(409,'Doctor ID already exists.')
        try:
            cur=db.execute('INSERT INTO users(login,password,role,name) VALUES(?,?,?,?)',(code,hash_password(data.password),'doctor',name))
            db.execute('INSERT INTO doctors(user_id,specialty) VALUES(?,?)',(cur.lastrowid,specialty))
            audit(db,u['login'],'doctor_added',code); db.commit()
        except sqlite3.IntegrityError:raise HTTPException(409,'Doctor ID already exists.')
    return {'ok':True}

@router.get('/patients')
def patients(cf_session:str|None=Cookie(default=None)):
    u=current_user(cf_session,{'admin','doctor'})
    with closing(connect()) as db:
        if u['role']=='admin': rows=db.execute('SELECT patient_code,name,reason FROM patients ORDER BY name').fetchall()
        else: rows=db.execute('SELECT DISTINCT p.patient_code,p.name,p.reason FROM patients p WHERE EXISTS (SELECT 1 FROM appointments a JOIN doctors d ON d.id=a.doctor_id WHERE a.patient_id=p.id AND d.user_id=?) OR EXISTS (SELECT 1 FROM patient_assignments pa JOIN doctors d ON d.id=pa.doctor_id WHERE pa.patient_id=p.id AND d.user_id=?) ORDER BY p.name',(u['id'],u['id'])).fetchall()
        return [dict(x) for x in rows]

@router.post('/patients')
def add_patient(data:ReceptionPatient,cf_session:str|None=Cookie(default=None)):
    u=current_user(cf_session,{'admin'});code=data.patient_code.strip();name=data.name.strip();reason=data.reason.strip()
    if len(code)<2 or len(name)<2 or len(reason)<3:raise HTTPException(422,'Complete all patient fields.')
    with closing(connect()) as db:
        if not db.execute('SELECT 1 FROM doctors WHERE id=?',(data.doctor_id,)).fetchone():raise HTTPException(422,'Select a valid doctor.')
        if taken(db,'patients',code,'patient_code'): raise HTTPException(409,'Patient ID already exists.')
        try:
            cur=db.execute('INSERT INTO patients(patient_code,name,reason) VALUES(?,?,?)',(code,name,reason))
            db.execute('INSERT INTO patient_assignments(patient_id,doctor_id) VALUES(?,?)',(cur.lastrowid,data.doctor_id))
            audit(db,u['login'],'patient_added',code); db.commit()
        except sqlite3.IntegrityError:raise HTTPException(409,'Patient ID already exists.')
    return {'ok':True}

@router.get('/appointments')
def appointments(cf_session:str|None=Cookie(default=None)):
    u=current_user(cf_session)
    sql='SELECT a.id,a.appointment_date,a.appointment_time,a.reason,a.status,p.name AS patient_name,p.patient_code,u.name AS doctor_name,d.specialty FROM appointments a JOIN patients p ON p.id=a.patient_id JOIN doctors d ON d.id=a.doctor_id JOIN users u ON u.id=d.user_id'
    clause={'admin':('',()),'doctor':(' WHERE d.user_id=?',(u['id'],)),'patient':(' WHERE p.user_id=?',(u['id'],))}.get(u['role'],(' WHERE 1=0',()))
    with closing(connect()) as db:return [dict(r) for r in db.execute(sql+clause[0]+' ORDER BY a.appointment_date,a.appointment_time',clause[1])]

@router.post('/appointments')
def book(data:AppointmentCreate,cf_session:str|None=Cookie(default=None)):
    u=current_user(cf_session,{'patient'});reason=data.reason.strip();day=data.appointment_date;slot=data.appointment_time
    if len(reason)<3:raise HTTPException(422,'Please enter a reason for the visit.')
    now=clinic_now()
    if day<now.date():raise HTTPException(422,'Choose today or a future date.')
    if slot.second or slot.minute not in (0,30):raise HTTPException(422,'Choose a half-hour time slot.')
    if day==now.date() and slot<=now.time():raise HTTPException(422,'Choose a future time.')
    with closing(connect()) as db:
        d=db.execute('SELECT * FROM doctors WHERE id=?',(data.doctor_id,)).fetchone();p=db.execute('SELECT id FROM patients WHERE user_id=?',(u['id'],)).fetchone()
        if not p: raise HTTPException(403,'No patient record is linked to this account.')
        if not d or not d['available']:raise HTTPException(409,'Doctor is currently unavailable.')
        # Compare full datetimes: .time() on the slot end wraps past midnight (23:30 + 30 min -> 00:00) and would pass.
        slot_start=datetime.combine(day,slot);slot_end=slot_start+timedelta(minutes=30)
        if not (time.fromisoformat(d['start_time'])<=slot and slot_end<=datetime.combine(day,time.fromisoformat(d['end_time']))):raise HTTPException(422,'Choose a time within the doctor’s availability.')
        try:
            db.execute('INSERT INTO appointments(patient_id,doctor_id,appointment_date,appointment_time,reason) VALUES(?,?,?,?,?)',(p['id'],d['id'],day.isoformat(),slot.strftime('%H:%M'),reason))
            audit(db,u['login'],'appointment_booked',f"doctor {d['id']} {day.isoformat()} {slot.strftime('%H:%M')}"); db.commit()
        except sqlite3.IntegrityError:raise HTTPException(409,'That appointment time is already booked.')
    return {'message':'Appointment booked.'}

@router.delete('/appointments/{appointment_id}')
def cancel_appointment(appointment_id:int,cf_session:str|None=Cookie(default=None)):
    u=current_user(cf_session,{'patient','admin'})
    with closing(connect()) as db:
        if u['role']=='patient':
            cur=db.execute('DELETE FROM appointments WHERE id=? AND patient_id=(SELECT id FROM patients WHERE user_id=?)',(appointment_id,u['id']))
        else:
            cur=db.execute('DELETE FROM appointments WHERE id=?',(appointment_id,))
        if not cur.rowcount: raise HTTPException(404,'Appointment not found.')
        audit(db,u['login'],'appointment_cancelled',f'appointment {appointment_id}'); db.commit()
    return {'ok':True}

@router.get('/audit')
def audit_log(limit:int=Query(50,ge=1,le=200),cf_session:str|None=Cookie(default=None)):
    current_user(cf_session,{'admin'})
    with closing(connect()) as db:
        return [dict(r) for r in db.execute('SELECT at,actor,action,target FROM audit_log ORDER BY id DESC LIMIT ?',(limit,))]
