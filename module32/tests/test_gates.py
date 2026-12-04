from factory_ci.gates import evaluate
from fastapi.testclient import TestClient
from factory_ci.api import app

def test_pass(): assert evaluate([{'ms':100,'failed':False}]*6000)['passed']
def test_empty(): assert not evaluate([])['passed']
def test_latency_boundary(): assert not evaluate([{'ms':500,'failed':False}]*6000)['passed']
def test_error_boundary(): assert not evaluate([{'ms':100,'failed':True}]*60+[{'ms':100,'failed':False}]*5940)['passed']
def test_rps_boundary(): assert not evaluate([{'ms':100,'failed':False}]*5999)['passed']
def test_oee():
    response=TestClient(app).post('/factory/oee',json={})
    assert response.status_code==200
    assert abs(response.json()['oee']-70.8333333333)<.001
