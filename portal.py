"""Local demonstration portal. Not suitable for real patient information."""
import hashlib, hmac, secrets, sqlite3
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from contextlib import closing
from fastapi import APIRouter, Cookie, HTTPException, Response
from pydantic import BaseModel, Field

router=APIRouter(prefix='/api/portal')
DB=Path(__file__).resolve().parent/'portal-demo.sqlite3'
HOURS_START=time(9,0); HOURS_END=time(18,0)

def utc_now():
    # Naive UTC timestamp, same format as before, without the deprecated datetime.utcnow().
    return datetime.now(timezone.utc).replace(tzinfo=None)

def connect():
    db=sqlite3.connect(DB,timeout=10);db.row_factory=sqlite3.Row;db.execute('PRAGMA foreign_keys=ON');return db

def taken(db,table,value,column='login'):
    # Only the table/column names above are interpolated; values are always bound parameters.
    return db.execute(f'SELECT 1 FROM {table} WHERE lower({column})=lower(?)',(value,)).fetchone() is not None

def hash_password(password,salt=None):
    salt=salt or secrets.token_hex(16); digest=hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),310000).hex();return salt+'$'+digest

def verify_password(password,stored):
    salt=stored.split('$')[0];return hmac.compare_digest(hash_password(password,salt),stored)

def init_db():
    with closing(connect()) as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, login TEXT UNIQUE NOT NULL, password TEXT NOT NULL, role TEXT NOT NULL, name TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS doctors(id INTEGER PRIMARY KEY, user_id INTEGER UNIQUE REFERENCES users(id), specialty TEXT NOT NULL, available INTEGER NOT NULL DEFAULT 1, start_time TEXT NOT NULL DEFAULT '09:00', end_time TEXT NOT NULL DEFAULT '17:00');
        CREATE TABLE IF NOT EXISTS patients(id INTEGER PRIMARY KEY, patient_code TEXT UNIQUE NOT NULL, user_id INTEGER UNIQUE REFERENCES users(id), name TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '');
        CREATE TABLE IF NOT EXISTS patient_assignments(patient_id INTEGER NOT NULL REFERENCES patients(id),doctor_id INTEGER NOT NULL REFERENCES doctors(id),PRIMARY KEY(patient_id,doctor_id));
        CREATE TABLE IF NOT EXISTS appointments(id INTEGER PRIMARY KEY, patient_id INTEGER NOT NULL REFERENCES patients(id), doctor_id INTEGER NOT NULL REFERENCES doctors(id), appointment_date TEXT NOT NULL, appointment_time TEXT NOT NULL, reason TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Scheduled', UNIQUE(doctor_id,appointment_date,appointment_time));
        CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), expires_at TEXT NOT NULL);
        ''')
        db.execute('BEGIN IMMEDIATE')
        if not db.execute('SELECT 1 FROM users LIMIT 1').fetchone():
            users=[('admin','admin123','admin','Reception Admin'),('DOC001','doctor123','doctor','Dr. Ananya Rao'),('DOC002','doctor123','doctor','Dr. Arjun Menon'),('PAT001','patient123','patient','Arun Kumar')]
            for login,password,role,name in users: db.execute('INSERT INTO users(login,password,role,name) VALUES(?,?,?,?)',(login,hash_password(password),role,name))
            for login,specialty in [('DOC001','Cardiology'),('DOC002','General medicine')]:
                uid=db.execute('SELECT id FROM users WHERE login=?',(login,)).fetchone()['id'];db.execute('INSERT INTO doctors(user_id,specialty) VALUES(?,?)',(uid,specialty))
            uid=db.execute('SELECT id FROM users WHERE login=?',('PAT001',)).fetchone()['id'];db.execute('INSERT INTO patients(patient_code,user_id,name,reason) VALUES(?,?,?,?)',('PAT001',uid,'Arun Kumar','Routine consultation'))
        db.commit()

def current_user(token,roles=None):
    if not token: raise HTTPException(401,'Please sign in.')
    with closing(connect()) as db:
        user=db.execute('SELECT u.id,u.login,u.role,u.name FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=? AND s.expires_at>?',(hashlib.sha256(token.encode()).hexdigest(),utc_now().isoformat())).fetchone()
    if not user: raise HTTPException(401,'Session expired. Please sign in again.')
    if roles and user['role'] not in roles: raise HTTPException(403,'Access not permitted.')
    return dict(user)

class Login(BaseModel):
    login:str=Field(min_length=1,max_length=80);password:str=Field(min_length=1,max_length=128);role:str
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

@router.post('/login')
def login(data:Login,response:Response):
    with closing(connect()) as db:
        user=db.execute('SELECT * FROM users WHERE lower(login)=lower(?) AND role=?',(data.login.strip(),data.role)).fetchone()
        if not user or not verify_password(data.password,user['password']):raise HTTPException(401,'Incorrect ID or password.')
        token=secrets.token_urlsafe(32);db.execute('DELETE FROM sessions WHERE expires_at<=?',(utc_now().isoformat(),));db.execute('INSERT INTO sessions VALUES(?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),user['id'],(utc_now()+timedelta(hours=8)).isoformat()));db.commit()
    response.set_cookie('cf_session',token,httponly=True,samesite='strict',max_age=28800,path='/');return {'role':user['role'],'name':user['name'],'login':user['login']}

@router.post('/register')
def register(data:Register):
    name=data.name.strip();login=data.login.strip()
    if len(name)<2 or len(login)<3:raise HTTPException(422,'Enter a valid name and ID.')
    with closing(connect()) as db:
        # Login is matched case-insensitively, so IDs must be unique ignoring case.
        if taken(db,'users',login) or taken(db,'patients',login,'patient_code'): raise HTTPException(409,'This patient ID is already in use.')
        try:
            cur=db.execute('INSERT INTO users(login,password,role,name) VALUES(?,?,?,?)',(login,hash_password(data.password),'patient',name));db.execute('INSERT INTO patients(patient_code,user_id,name) VALUES(?,?,?)',(login,cur.lastrowid,name));db.commit()
        except sqlite3.IntegrityError:raise HTTPException(409,'This patient ID is already in use.')
    return {'message':'Account created. Please sign in.'}

@router.post('/logout')
def logout(response:Response,cf_session:str|None=Cookie(default=None)):
    if cf_session:
        with closing(connect()) as db:db.execute('DELETE FROM sessions WHERE token_hash=?',(hashlib.sha256(cf_session.encode()).hexdigest(),));db.commit()
    response.delete_cookie('cf_session',path='/');return {'ok':True}

@router.get('/me')
def me(cf_session:str|None=Cookie(default=None)):return current_user(cf_session)

@router.get('/doctors')
def doctors(cf_session:str|None=Cookie(default=None)):
    current_user(cf_session)
    with closing(connect()) as db:return [dict(x) for x in db.execute('SELECT d.id,u.login AS doctor_code,u.name,d.specialty,d.available,d.start_time,d.end_time FROM doctors d JOIN users u ON u.id=d.user_id ORDER BY u.name')]

@router.patch('/doctors/{doctor_id}')
def update_doctor(doctor_id:int,data:DoctorUpdate,cf_session:str|None=Cookie(default=None)):
    current_user(cf_session,{'admin'})
    if not (HOURS_START<=data.start_time<data.end_time<=HOURS_END):raise HTTPException(422,'Choose hours between 09:00 and 18:00.')
    with closing(connect()) as db:
        cur=db.execute('UPDATE doctors SET available=?,start_time=?,end_time=? WHERE id=?',(int(data.available),data.start_time.strftime('%H:%M'),data.end_time.strftime('%H:%M'),doctor_id));db.commit()
        if not cur.rowcount:raise HTTPException(404,'Doctor not found.')
    return {'ok':True}

@router.post('/doctors')
def add_doctor(data:DoctorCreate,cf_session:str|None=Cookie(default=None)):
    current_user(cf_session,{'admin'});code=data.doctor_code.strip();name=data.name.strip();specialty=data.specialty.strip()
    if len(code)<3 or len(name)<3 or len(specialty)<2:raise HTTPException(422,'Complete all doctor fields.')
    with closing(connect()) as db:
        if taken(db,'users',code): raise HTTPException(409,'Doctor ID already exists.')
        try:
            cur=db.execute('INSERT INTO users(login,password,role,name) VALUES(?,?,?,?)',(code,hash_password(data.password),'doctor',name));db.execute('INSERT INTO doctors(user_id,specialty) VALUES(?,?)',(cur.lastrowid,specialty));db.commit()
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
    current_user(cf_session,{'admin'});code=data.patient_code.strip();name=data.name.strip();reason=data.reason.strip()
    if len(code)<2 or len(name)<2 or len(reason)<3:raise HTTPException(422,'Complete all patient fields.')
    with closing(connect()) as db:
        if not db.execute('SELECT 1 FROM doctors WHERE id=?',(data.doctor_id,)).fetchone():raise HTTPException(422,'Select a valid doctor.')
        if taken(db,'patients',code,'patient_code'): raise HTTPException(409,'Patient ID already exists.')
        try:
            cur=db.execute('INSERT INTO patients(patient_code,name,reason) VALUES(?,?,?)',(code,name,reason));db.execute('INSERT INTO patient_assignments(patient_id,doctor_id) VALUES(?,?)',(cur.lastrowid,data.doctor_id));db.commit()
        except sqlite3.IntegrityError:raise HTTPException(409,'Patient ID already exists.')
    return {'ok':True}

@router.get('/appointments')
def appointments(cf_session:str|None=Cookie(default=None)):
    u=current_user(cf_session)
    sql='SELECT a.id,a.appointment_date,a.appointment_time,a.reason,a.status,p.name AS patient_name,p.patient_code,u.name AS doctor_name,d.specialty FROM appointments a JOIN patients p ON p.id=a.patient_id JOIN doctors d ON d.id=a.doctor_id JOIN users u ON u.id=d.user_id'
    clause={'admin':('',()),'doctor':(' WHERE d.user_id=?',(u['id'],)),'patient':(' WHERE p.user_id=?',(u['id'],))}[u['role']]
    with closing(connect()) as db:return [dict(r) for r in db.execute(sql+clause[0]+' ORDER BY a.appointment_date,a.appointment_time',clause[1])]

@router.post('/appointments')
def book(data:AppointmentCreate,cf_session:str|None=Cookie(default=None)):
    u=current_user(cf_session,{'patient'});reason=data.reason.strip();day=data.appointment_date;slot=data.appointment_time
    if len(reason)<3:raise HTTPException(422,'Please enter a reason for the visit.')
    if day<date.today():raise HTTPException(422,'Choose today or a future date.')
    if slot.second or slot.minute not in (0,30):raise HTTPException(422,'Choose a half-hour time slot.')
    if day==date.today() and slot<=datetime.now().time():raise HTTPException(422,'Choose a future time.')
    with closing(connect()) as db:
        d=db.execute('SELECT * FROM doctors WHERE id=?',(data.doctor_id,)).fetchone();p=db.execute('SELECT id FROM patients WHERE user_id=?',(u['id'],)).fetchone()
        if not d or not d['available']:raise HTTPException(409,'Doctor is currently unavailable.')
        # Compare full datetimes: .time() on the slot end wraps past midnight (23:30 + 30 min -> 00:00) and would pass.
        slot_start=datetime.combine(day,slot);slot_end=slot_start+timedelta(minutes=30)
        if not (time.fromisoformat(d['start_time'])<=slot and slot_end<=datetime.combine(day,time.fromisoformat(d['end_time']))):raise HTTPException(422,'Choose a time within the doctor’s availability.')
        try:db.execute('INSERT INTO appointments(patient_id,doctor_id,appointment_date,appointment_time,reason) VALUES(?,?,?,?,?)',(p['id'],d['id'],day.isoformat(),slot.strftime('%H:%M'),reason));db.commit()
        except sqlite3.IntegrityError:raise HTTPException(409,'That appointment time is already booked.')
    return {'message':'Appointment booked.'}
