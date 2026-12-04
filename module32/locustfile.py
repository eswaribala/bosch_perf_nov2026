from locust import HttpUser, task, constant_throughput, events

import os
import time
import json
import math
import logging
from pathlib import Path

logger = logging.getLogger(__name__)


class FactoryUser(HttpUser):

    wait_time = constant_throughput(5)

    @task
    def calculate(self):

        payload = {
            "planned": 480,
            "downtime": 60,
            "ideal_seconds": 30,
            "total": 700,
            "good": 680
        }

        expected_oee = 70.8333333333

        with self.client.post(
            "/factory/oee",
            json=payload,
            catch_response=True,
            name="/factory/oee"
        ) as response:

            # 1. Connection validation
            if response.status_code == 0:

                response.failure(
                    f"Connection failure: {response.error}"
                )
                return

            # 2. HTTP status validation
            if response.status_code != 200:

                response.failure(
                    f"HTTP {response.status_code}: "
                    f"{response.text[:200]}"
                )
                return

            # 3. JSON and business validation
            try:

                data = response.json()

                actual_oee = float(data["oee"])

                if not math.isfinite(actual_oee):

                    response.failure("Non-finite OEE value")
                    return

                if abs(actual_oee - expected_oee) > 0.001:

                    response.failure(
                        f"OEE mismatch: "
                        f"Expected={expected_oee}, "
                        f"Actual={actual_oee}"
                    )
                    return

                # 4. Deliberate failure injection
                if os.getenv("LAB_MODE", "normal") == "failure":

                    response.failure(
                        "Deliberate business validation failure"
                    )
                    return

                # 5. Successful business transaction
                response.success()

            except (ValueError, KeyError, TypeError) as e:

                response.failure(
                    f"Invalid response: {str(e)}"
                )


# ==========================================
# PERFORMANCE METRIC COLLECTION
# ==========================================

started = 0
stream = None
error_count = 0


@events.test_start.add_listener
def begin(environment, **kwargs):

    global started, stream, error_count

    started = time.monotonic()
    error_count = 0

    logger.info(
        "Target host: %s",
        environment.host
    )

    logger.info(
        "LAB_MODE: %s",
        os.getenv("LAB_MODE", "normal")
    )

    path = os.getenv("LAB_EVENTS")

    if path:

        Path(path).parent.mkdir(
            parents=True,
            exist_ok=True
        )

        stream = open(
            path,
            "w",
            encoding="utf-8"
        )


@events.request.add_listener
def sample(
    request_type,
    name,
    response_time,
    exception,
    **kwargs
):

    global error_count

    elapsed = time.monotonic() - started

    # Log first 10 failures for diagnosis
    if exception is not None:

        error_count += 1

        if error_count <= 10:

            logger.error(
                "Request failed: %s %s | %s ms | %s",
                request_type,
                name,
                response_time,
                exception
            )

    # Collect steady-state metrics
    if stream and 10 <= elapsed < 40:

        stream.write(
            json.dumps({
                "ms": response_time,
                "failed": exception is not None
            }) + "\n"
        )


@events.test_stop.add_listener
def end(environment, **kwargs):

    global stream

    if stream:

        stream.close()
        stream = None

    logger.info(
        "Performance test completed. Errors: %s",
        error_count
    )