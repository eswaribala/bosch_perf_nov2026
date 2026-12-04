from locust import HttpUser, task, constant_throughput
import os, time
class FactoryUser(HttpUser):
    wait_time = constant_throughput(5)
    @task
    def calculate(self):
        with self.client.post('/factory/oee', json={'planned':480,'downtime':60,'ideal_seconds':30,'total':700,'good':680}, catch_response=True, name='/factory/oee') as response:
            try:
                if response.status_code != 200 or abs(response.json()['oee']-70.8333333333)>0.001:
                    response.failure('OEE validation failed')
                elif os.getenv('LAB_MODE') == 'failure':
                    response.failure('Deliberate business validation failure')
            except (ValueError, KeyError, TypeError):
                response.failure('Invalid response')

from locust import events
import json
from pathlib import Path
started = 0
stream = None
@events.test_start.add_listener
def begin(environment, **kwargs):
    global started, stream
    started = time.monotonic()
    path = os.getenv('LAB_EVENTS')
    if path:
        stream = open(path, 'w', encoding='utf-8')
@events.request.add_listener
def sample(request_type, name, response_time, exception, **kwargs):
    elapsed = time.monotonic()-started
    if stream and 10 <= elapsed < 40:
        stream.write(json.dumps({'ms':response_time,'failed':exception is not None})+'\n')
@events.test_stop.add_listener
def end(environment, **kwargs):
    global stream
    if stream:
        stream.close()
        stream = None
