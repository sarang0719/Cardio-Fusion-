from datetime import date,timedelta
from fastapi.testclient import TestClient
import portal
from server import app

def test_roles_and_booking(tmp_path,monkeypatch):
    monkeypatch.setattr(portal,'DB',tmp_path/'test.sqlite3');portal.init_db()
    patient=TestClient(app);doctor=TestClient(app);admin=TestClient(app)
    assert patient.get('/api/portal/patients').status_code==401
    assert patient.post('/api/portal/login',json={'role':'patient','login':'PAT001','password':'wrong'}).status_code==401
    assert patient.post('/api/portal/login',json={'role':'patient','login':'PAT001','password':'patient123'}).status_code==200
    assert doctor.post('/api/portal/login',json={'role':'doctor','login':'DOC001','password':'doctor123'}).status_code==200
    assert admin.post('/api/portal/login',json={'role':'admin','login':'admin','password':'admin123'}).status_code==200
    assert patient.get('/api/portal/patients').status_code==403
    assert doctor.post('/api/portal/patients',json={'patient_code':'PAT9','name':'Sample Name','reason':'Checkup','doctor_id':1}).status_code==403
    doctors=patient.get('/api/portal/doctors').json();doctor_id=next(d['id'] for d in doctors if d['doctor_code']=='DOC001')
    assert admin.post('/api/portal/patients',json={'patient_code':'PAT9','name':'Sample Name','reason':'Checkup','doctor_id':doctor_id}).status_code==200
    assert any(p['patient_code']=='PAT9' for p in doctor.get('/api/portal/patients').json())
    body={'doctor_id':doctor_id,'appointment_date':(date.today()+timedelta(days=1)).isoformat(),'appointment_time':'10:00','reason':'Routine visit'}
    assert patient.post('/api/portal/appointments',json=body).status_code==200
    assert patient.post('/api/portal/appointments',json=body).status_code==409
    assert len(patient.get('/api/portal/appointments').json())==1
    assert any(p['patient_code']=='PAT001' for p in doctor.get('/api/portal/patients').json())
    assert admin.patch(f'/api/portal/doctors/{doctor_id}',json={'available':False,'start_time':'09:00','end_time':'17:00'}).status_code==200
    assert patient.post('/api/portal/appointments',json={**body,'appointment_time':'11:00'}).status_code==409
    assert patient.post('/api/portal/logout').status_code==200
    assert patient.get('/api/portal/me').status_code==401

def test_booking_must_fit_doctor_hours(tmp_path,monkeypatch):
    monkeypatch.setattr(portal,'DB',tmp_path/'hours.sqlite3');portal.init_db()
    patient=TestClient(app)
    patient.post('/api/portal/login',json={'role':'patient','login':'PAT001','password':'patient123'})
    doctor_id=next(d['id'] for d in patient.get('/api/portal/doctors').json() if d['doctor_code']=='DOC001')
    day=(date.today()+timedelta(days=1)).isoformat()
    def book(slot): return patient.post('/api/portal/appointments',json={'doctor_id':doctor_id,'appointment_date':day,'appointment_time':slot,'reason':'Routine visit'}).status_code
    # 17:00 is the doctor's end time; 23:30 must not wrap around midnight and be accepted.
    assert book('23:30')==422
    assert book('17:00')==422
    assert book('08:30')==422
    assert book('16:30')==200

def test_login_ids_are_unique_ignoring_case(tmp_path,monkeypatch):
    monkeypatch.setattr(portal,'DB',tmp_path/'case.sqlite3');portal.init_db()
    client=TestClient(app)
    assert client.post('/api/portal/register',json={'name':'Case Test','login':'pat001','password':'password123'}).status_code==409
    assert client.post('/api/portal/register',json={'name':'New Person','login':'NEWPAT1','password':'password123'}).status_code==200
    assert client.post('/api/portal/login',json={'role':'patient','login':'newpat1','password':'password123'}).status_code==200
    admin=TestClient(app);admin.post('/api/portal/login',json={'role':'admin','login':'admin','password':'admin123'})
    assert admin.post('/api/portal/patients',json={'patient_code':'pat001','name':'Dup Case','reason':'Checkup','doctor_id':1}).status_code==409
    assert admin.post('/api/portal/doctors',json={'doctor_code':'doc001','name':'Dup Doctor','specialty':'Cardiology','password':'doctor123'}).status_code==409
