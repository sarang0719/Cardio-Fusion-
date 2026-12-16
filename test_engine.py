from fastapi.testclient import TestClient
from server import app

client=TestClient(app)
sample={'age':58,'sex':1,'cp':2,'trestbps':130,'chol':230,'fbs':0,'restecg':0,'thalach':150,'exang':0,'oldpeak':1.0,'slope':2,'ca':0,'thal':3}

def test_prediction():
    response=client.post('/api/predict',json=sample)
    assert response.status_code==200
    result=response.json()
    assert 0<=result['probability']<=1
    assert 'stacking' in result['model_predictions']
    assert result['clinical_review_required']

def test_invalid_prediction():
    assert client.post('/api/predict',json={**sample,'thal':4}).status_code==422
    assert client.post('/api/predict',json={**sample,'age':500}).status_code==422

def test_waveform_validation():
    data='lead1\n'+'\n'.join(str(i) for i in range(20))
    r=client.post('/api/ecg/inspect',files={'file':('test.csv',data,'text/csv')})
    assert r.status_code==200 and r.json()['samples']==20
    assert client.post('/api/ecg/inspect',files={'file':('test.png',b'bad','image/png')}).status_code==400
