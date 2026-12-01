from locust import HttpUser, task, between, events
from locust.runners import WorkerRunner
import logging

@events.init.add_listener
def on_locust_init(environment, **kwargs):
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s [%(levelname)s] %(message)s",
                        datefmt="%Y-%m-%d %H:%M:%S")


@events.test_start.add_listener
def bosch_start(environment, **kwargs):
    logging.info("Test started: %s", type(environment.runner).__name__)

@events.request.add_listener
def bosch_request(request_type, name, response_time, response_length,
            exception, **kwargs):
    if exception:
        logging.warning("Failed %s %s: %s", request_type, name, exception)

@events.spawning_complete.add_listener
def bosch_spawning_complete(environment, **kwargs):
    logging.info("Spawning complete: %s users", environment.runner.user_count)

@events.user_error.add_listener
def bosch_user_error(request_type, name, response_time, exception, **kwargs):
    logging.error("User error %s %s: %s", request_type, name, exception)

@events.cpu_warning.add_listener
def bosch_cpu_warning(environment, **kwargs):
    logging.warning("CPU usage is high: %s%%", environment.runner.cpu_warning_threshold)

@events.memory_warning.add_listener
def bosch_memory_warning(environment, **kwargs):
    logging.warning("Memory usage is high: %s%%", environment.runner.memory_warning_threshold)

@events.usage_monitoring.add_listener
def bosch_usage_monitoring(environment, **kwargs):
    logging.info("CPU usage: %s%%, Memory usage: %s%%", environment.runner.cpu_usage, environment.runner.memory_usage)


@events.test_stop.add_listener
def bosch_stop(environment, **kwargs):
    logging.info("Test stopped: %s", type(environment.runner).__name__)
    if not isinstance(environment.runner, WorkerRunner):
        s = environment.stats.total
        logging.info("Requests=%s failures=%s p95=%s ms",
                     s.num_requests, s.num_failures,
                     s.get_response_time_percentile(0.95))
@events.quitting.add_listener
def bosch_validate_sla(environment, **kwargs):
    logging.info("Validating SLA")
    if not isinstance(environment.runner, WorkerRunner):
        s = environment.stats.total
        p95 = s.get_response_time_percentile(0.95)
        if p95 > 10:
            logging.error("SLA violation: p95=%s ms", p95)
            environment.process_exit_code = 1
        elif s.num_failures > 0:
            logging.error("SLA violation: failures=%s", s.num_failures)
            environment.process_exit_code = 1
        else:
            logging.info("SLA met: p95=%s ms, failures=%s",
                         p95, s.num_failures)
@events.quit.add_listener
def bosch_quit(environment, **kwargs):
    logging.info("Quitting test")


class StationUser(HttpUser):
    wait_time = between(1, 2)

    @task(4)
    def read(self):
        self.client.get("/orders/DEMO", name="GET order")

    @task(1)
    def fail(self):
        self.client.get("/orders/MISSING", name="unexpected missing")
