from datetime import datetime, timedelta
from fastapi.testclient import TestClient
import portal
from server import app

SECURITY_HEADER={'X-Requested-With':'cardiofusion-web'}

def client(): return TestClient(app,headers=SECURITY_HEADER)

def fresh_db(tmp_path,monkeypatch,demo='1',name='test.sqlite3'):
    monkeypatch.setenv('CARDIOFUSION_DEMO',demo)
    monkeypatch.setattr(portal,'DB',tmp_path/name)
    portal._failures.clear()
    portal.init_db()

def sign_in(c,role,login,password):
    return c.post('/api/portal/login',json={'role':role,'login':login,'password':password})

def tomorrow(): return (portal.clinic_now().date()+timedelta(days=1)).isoformat()

def doctor_id(c,code='DOC001'):
    return next(d['id'] for d in c.get('/api/portal/doctors').json() if d['doctor_code']==code)

def test_roles_and_booking(tmp_path,monkeypatch):
    fresh_db(tmp_path,monkeypatch)
    patient=client();doctor=client();admin=client()
    assert patient.get('/api/portal/patients').status_code==401
    assert sign_in(patient,'patient','PAT001','wrong').status_code==401
    assert sign_in(patient,'patient','PAT001','patient123').status_code==200
    assert sign_in(doctor,'doctor','DOC001','doctor123').status_code==200
    assert sign_in(admin,'admin','admin','admin123').status_code==200
    assert patient.get('/api/portal/patients').status_code==403
    did=doctor_id(patient)
    assert doctor.post('/api/portal/patients',json={'patient_code':'PAT9','name':'Sample Name','reason':'Checkup','doctor_id':did}).status_code==403
    assert admin.post('/api/portal/patients',json={'patient_code':'PAT9','name':'Sample Name','reason':'Checkup','doctor_id':did}).status_code==200
    assert any(p['patient_code']=='PAT9' for p in doctor.get('/api/portal/patients').json())
    body={'doctor_id':did,'appointment_date':tomorrow(),'appointment_time':'10:00','reason':'Routine visit'}
    assert patient.post('/api/portal/appointments',json=body).status_code==200
    assert patient.post('/api/portal/appointments',json=body).status_code==409
    assert len(patient.get('/api/portal/appointments').json())==1
    assert any(p['patient_code']=='PAT001' for p in doctor.get('/api/portal/patients').json())
    assert admin.patch(f'/api/portal/doctors/{did}',json={'available':False,'start_time':'09:00','end_time':'17:00'}).status_code==200
    assert patient.post('/api/portal/appointments',json={**body,'appointment_time':'11:00'}).status_code==409
    assert patient.post('/api/portal/logout').status_code==200
    assert patient.get('/api/portal/me').status_code==401

def test_security_header_required_for_changes(tmp_path,monkeypatch):
    fresh_db(tmp_path,monkeypatch)
    bare=TestClient(app)
    assert bare.post('/api/portal/login',json={'role':'patient','login':'PAT001','password':'patient123'}).status_code==403
    assert bare.get('/api/portal/config').status_code==200

def test_booking_must_fit_doctor_hours(tmp_path,monkeypatch):
    fresh_db(tmp_path,monkeypatch)
    patient=client(); sign_in(patient,'patient','PAT001','patient123')
    did=doctor_id(patient)
    def book(slot): return patient.post('/api/portal/appointments',json={'doctor_id':did,'appointment_date':tomorrow(),'appointment_time':slot,'reason':'Routine visit'}).status_code
    # 17:00 is the doctor's end time; 23:30 must not wrap around midnight and be accepted.
    assert book('23:30')==422
    assert book('17:00')==422
    assert book('08:30')==422
    assert book('16:30')==200

def test_booking_uses_clinic_clock(tmp_path,monkeypatch):
    fresh_db(tmp_path,monkeypatch)
    fixed=datetime(2026,6,10,10,0)
    monkeypatch.setattr(portal,'clinic_now',lambda: fixed)
    patient=client(); sign_in(patient,'patient','PAT001','patient123')
    did=doctor_id(patient)
    def book(day,slot): return patient.post('/api/portal/appointments',json={'doctor_id':did,'appointment_date':day,'appointment_time':slot,'reason':'Routine visit'}).status_code
    assert book('2026-06-09','11:00')==422      # yesterday in clinic time
    assert book('2026-06-10','09:30')==422      # earlier today
    assert book('2026-06-10','10:00')==422      # already started
    assert book('2026-06-10','10:30')==200

def test_changing_hours_flags_existing_appointments(tmp_path,monkeypatch):
    fresh_db(tmp_path,monkeypatch)
    patient=client(); sign_in(patient,'patient','PAT001','patient123')
    admin=client(); sign_in(admin,'admin','admin','admin123')
    did=doctor_id(patient)
    patient.post('/api/portal/appointments',json={'doctor_id':did,'appointment_date':tomorrow(),'appointment_time':'09:00','reason':'Early visit'})
    r=admin.patch(f'/api/portal/doctors/{did}',json={'available':True,'start_time':'10:00','end_time':'17:00'})
    assert r.status_code==200 and r.json()['flagged']==1
    assert patient.get('/api/portal/appointments').json()[0]['status']=='Needs rescheduling'
    r=admin.patch(f'/api/portal/doctors/{did}',json={'available':True,'start_time':'09:00','end_time':'17:00'})
    assert r.json()['flagged']==0
    assert patient.get('/api/portal/appointments').json()[0]['status']=='Scheduled'
    r=admin.patch(f'/api/portal/doctors/{did}',json={'available':False,'start_time':'09:00','end_time':'17:00'})
    assert r.json()['flagged']==1

def test_patient_can_cancel_only_own_appointment(tmp_path,monkeypatch):
    fresh_db(tmp_path,monkeypatch)
    patient=client(); sign_in(patient,'patient','PAT001','patient123')
    other=client(); other.post('/api/portal/register',json={'name':'Second Patient','login':'PAT002','password':'password123'}); sign_in(other,'patient','PAT002','password123')
    did=doctor_id(patient)
    patient.post('/api/portal/appointments',json={'doctor_id':did,'appointment_date':tomorrow(),'appointment_time':'12:00','reason':'Routine visit'})
    appt_id=patient.get('/api/portal/appointments').json()[0]['id']
    assert other.delete(f'/api/portal/appointments/{appt_id}').status_code==404
    assert patient.delete(f'/api/portal/appointments/{appt_id}').status_code==200
    assert patient.get('/api/portal/appointments').json()==[]
    # The freed slot can be booked again.
    assert patient.post('/api/portal/appointments',json={'doctor_id':did,'appointment_date':tomorrow(),'appointment_time':'12:00','reason':'Routine visit'}).status_code==200

def test_login_ids_are_unique_ignoring_case(tmp_path,monkeypatch):
    fresh_db(tmp_path,monkeypatch)
    c=client()
    assert c.post('/api/portal/register',json={'name':'Case Test','login':'pat001','password':'password123'}).status_code==409
    assert c.post('/api/portal/register',json={'name':'New Person','login':'NEWPAT1','password':'password123'}).status_code==200
    assert sign_in(c,'patient','newpat1','password123').status_code==200
    admin=client(); sign_in(admin,'admin','admin','admin123')
    assert admin.post('/api/portal/patients',json={'patient_code':'pat001','name':'Dup Case','reason':'Checkup','doctor_id':1}).status_code==409
    assert admin.post('/api/portal/doctors',json={'doctor_code':'doc001','name':'Dup Doctor','specialty':'Cardiology','password':'doctor123'}).status_code==409

def test_repeated_failures_are_rate_limited(tmp_path,monkeypatch):
    fresh_db(tmp_path,monkeypatch)
    c=client()
    for _ in range(5):
        assert sign_in(c,'patient','PAT001','wrong').status_code==401
    locked=sign_in(c,'patient','PAT001','patient123')
    assert locked.status_code==429 and 'Retry-After' in locked.headers
    # A different account is not affected.
    assert sign_in(c,'doctor','DOC001','doctor123').status_code==200

def test_audit_log_is_admin_only(tmp_path,monkeypatch):
    fresh_db(tmp_path,monkeypatch)
    patient=client(); sign_in(patient,'patient','PAT001','patient123')
    patient.post('/api/portal/appointments',json={'doctor_id':doctor_id(patient),'appointment_date':tomorrow(),'appointment_time':'13:00','reason':'Routine visit'})
    assert patient.get('/api/portal/audit').status_code==403
    admin=client(); sign_in(admin,'admin','admin','admin123')
    actions=[a['action'] for a in admin.get('/api/portal/audit').json()]
    assert 'appointment_booked' in actions and 'login' in actions
    assert not any('password' in str(a).lower() for a in admin.get('/api/portal/audit').json())

def test_demo_accounts_only_in_demo_mode(tmp_path,monkeypatch):
    fresh_db(tmp_path,monkeypatch,demo='0',name='prod.sqlite3')
    c=client()
    assert c.get('/api/portal/config').json()['demo'] is False
    assert sign_in(c,'patient','PAT001','patient123').status_code==401
    assert sign_in(c,'admin','admin','admin123').status_code==401

def test_admin_bootstrap_from_environment(tmp_path,monkeypatch):
    monkeypatch.setenv('CF_ADMIN_PASSWORD','a-strong-test-pass')
    fresh_db(tmp_path,monkeypatch,demo='0',name='boot.sqlite3')
    c=client()
    assert sign_in(c,'admin','admin','a-strong-test-pass').status_code==200

def test_https_mode_sets_secure_cookie(tmp_path,monkeypatch):
    fresh_db(tmp_path,monkeypatch)
    monkeypatch.setenv('CF_HTTPS','1')
    c=client()
    r=sign_in(c,'patient','PAT001','patient123')
    assert 'secure' in r.headers['set-cookie'].lower() and 'httponly' in r.headers['set-cookie'].lower()
    monkeypatch.setenv('CF_HTTPS','0')
