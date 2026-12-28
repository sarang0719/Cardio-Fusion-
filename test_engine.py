import pytest
from fastapi.testclient import TestClient
from server import app, ROOT

client=TestClient(app)
sample={'age':58,'sex':1,'cp':2,'trestbps':130,'chol':230,'fbs':0,'restecg':0,'thalach':150,'exang':0,'oldpeak':1.0,'slope':2,'ca':0,'thal':3}

# The trained artifact is not committed; see README for training with train_engine.py.
requires_model=pytest.mark.skipif(not (ROOT/'artifacts'/'clinical.joblib').exists(),reason='trained model artifact not present; run train_engine.py first')

@requires_model
def test_prediction():
    response=client.post('/api/predict',json=sample)
    assert response.status_code==200
    result=response.json()
    assert 0<=result['probability']<=1
    assert 'stacking' in result['model_predictions']
    assert result['clinical_review_required']

def test_prediction_reports_untrained_model_clearly():
    if (ROOT/'artifacts'/'clinical.joblib').exists(): pytest.skip('model is trained here')
    r=client.post('/api/predict',json=sample)
    assert r.status_code==503 and 'train_engine.py' in r.json()['detail']

def test_invalid_prediction():
    assert client.post('/api/predict',json={**sample,'thal':4}).status_code==422
    assert client.post('/api/predict',json={**sample,'age':500}).status_code==422

def test_waveform_with_header():
    data='lead1\n'+'\n'.join(str(i) for i in range(20))
    r=client.post('/api/ecg/inspect',files={'file':('test.csv',data,'text/csv')})
    assert r.status_code==200 and r.json()['samples']==20
    assert r.json()['header_found'] is True and r.json()['leads']==['lead1']
    assert client.post('/api/ecg/inspect',files={'file':('test.png',b'bad','image/png')}).status_code==400

def test_waveform_without_header_keeps_every_sample():
    data='\n'.join(str(i) for i in range(20))
    r=client.post('/api/ecg/inspect',files={'file':('bare.csv',data,'text/csv')})
    body=r.json()
    assert r.status_code==200 and body['samples']==20
    assert body['header_found'] is False and body['leads']==['lead1']
    assert body['preview']['lead1'][0]==0

def test_security_headers_present():
    r=client.get('/')
    assert r.headers['x-frame-options']=='DENY'
    assert r.headers['x-content-type-options']=='nosniff'
    assert "default-src 'self'" in r.headers['content-security-policy']
    assert 'strict-transport-security' not in r.headers  # only sent when CF_HTTPS=1
