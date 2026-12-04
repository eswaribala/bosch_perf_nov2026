from behave import given, when, then
from urllib.request import urlopen
from factory_ci.runner import run
import json
@given('the factory API is healthy')
def healthy(context):
    with urlopen('http://127.0.0.1:8000/health', timeout=5) as response:
        assert json.load(response)['status']=='UP'
@when('the peak performance workload runs')
def workload(context): context.report = run()
@then('the performance gate must pass')
def gate(context): assert context.report['passed'], json.dumps(context.report)
