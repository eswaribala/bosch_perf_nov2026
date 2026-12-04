
"""Discover a recent reference trace automatically,
or select by trace/correlation ID."""

import argparse
import json
import os
import re
import time

from getpass import getpass
from pathlib import Path

from elasticsearch import Elasticsearch, ApiError
from elastic_transport import RequestsHttpNode, TransportError


ROOT = Path(__file__).resolve().parents[1]

CAT = json.loads(
    (ROOT / "config/api_contract.json").read_text(
        encoding="utf-8"
    )
)


# ==================================================
# Elasticsearch Authentication Configuration
# ==================================================

ES_USERNAME = os.getenv("ES_USERNAME")
ES_PASSWORD = os.getenv("ES_PASSWORD")

APM_INDEX = os.getenv(
    "APM_INDEX", "traces-apm-*"
)

APM_ENV = os.getenv(
    "APM_ENV", "factory-lab"
)

APM_LOOKBACK = os.getenv(
    "APM_LOOKBACK", "now-30m"
)

elastic_client = None


# ==================================================
# Connect to Elasticsearch
# ==================================================

def connect_elasticsearch():

    global elastic_client

    username = ES_USERNAME or input(
        "Elasticsearch username: "
    )

    password = ES_PASSWORD or getpass(
        "Elasticsearch password: "
    )

    elastic_client = Elasticsearch(
        hosts=[{
            "host": "bsh-mes-elastic-prod.kb.rb-ece.rbesz01.com",
            "port": 9243,
            "scheme": "https",
        }],
        basic_auth=(username, password),
        node_class=RequestsHttpNode,
        verify_certs=False,
        ssl_show_warn=False,
        request_timeout=30,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
    )

    print("Elasticsearch client initialized")
    print("Authentication: Basic Authentication")
    print("Username:", username)
    print("APM Index:", APM_INDEX)
    print("APM Environment:", APM_ENV)

    return elastic_client


# ==================================================
# Verify Authentication and Index Access
# ==================================================

def verify_connection():

    try:

        auth = elastic_client.security.authenticate()

        print("Authentication successful")
        print("Authenticated user:", auth["username"])
        print("Roles:", auth.get("roles", []))

        result = elastic_client.search(
            index=APM_INDEX,
            body={
                "size": 0,
                "track_total_hits": True,
                "query": {
                    "match_all": {}
                }
            }
        )

        print("APM index access successful")
        print(
            "Total documents:",
            result["hits"]["total"]["value"]
        )

    except ApiError as exc:

        if exc.status_code == 401:
            raise SystemExit(
                "401 Unauthorized: Invalid username/password"
            )

        if exc.status_code == 403:
            raise SystemExit(
                "403 Forbidden: Missing APM read permissions"
            )

        raise SystemExit(
            f"Elasticsearch API error: {exc}"
        )

    except TransportError as exc:

        raise SystemExit(
            f"Elasticsearch connection failed: {exc}"
        )


# ==================================================
# Search APM Trace Data
# ==================================================

def search(filters, size=200, sort=None):

    body = {
        "size": size,
        "track_total_hits": True,
        "query": {
            "bool": {
                "filter": filters
            }
        }
    }

    if sort:
        body["sort"] = sort

    result = elastic_client.search(
        index=APM_INDEX,
        body=body
    )

    if (
        not sort
        and result["hits"]["total"]["value"] > size
    ):
        raise ValueError(
            "Trace exceeds configured search size"
        )

    return [
        hit["_source"]
        for hit in result["hits"]["hits"]
    ]


# ==================================================
# Build Service Dependency Topology
# ==================================================

def build(docs, trace):

    tx = {
        d["transaction"]["id"]: d
        for d in docs
        if d.get("processor", {}).get("event")
        == "transaction"
    }

    spans = {
        d["span"]["id"]: d
        for d in docs
        if d.get("processor", {}).get("event")
        == "span"
    }

    edges = set()

    services = CAT["services"]

    cids = set()

    for d in tx.values():

        name = d["service"]["name"]

        if name not in services:
            continue

        if d["trace"]["id"] != trace:
            raise ValueError("Trace ID mismatch")

        cid = d.get("labels", {}).get(
            "correlation_id"
        )

        if not cid:

            raise ValueError(
                f"Missing correlation label: {name}"
            )

        cids.add(cid)

        parent = d.get("parent", {}).get("id")

        upstream = (
            spans.get(parent) or tx.get(parent)
        )

        if (
            upstream
            and upstream["service"]["name"] != name
        ):

            edges.add(
                (
                    upstream["service"]["name"],
                    name
                )
            )

    expected = set(
        zip(services, services[1:])
    )

    actual_services = {
        d["service"]["name"]
        for d in tx.values()
    }

    if (
        edges != expected
        or len(cids) != 1
        or len(tx) != len(services)
        or actual_services != set(services)
    ):

        raise ValueError(
            "Incomplete or unexpected topology/correlation"
        )

    if any(
        d.get("event", {}).get("outcome") == "failure"
        for d in tx.values()
    ):

        raise ValueError(
            "Failed reference transaction"
        )

    return {
        "traceId": trace,

        "sourceCorrelationId": next(iter(cids)),

        "services": services,

        "edges": [
            list(e)
            for e in zip(services, services[1:])
        ],

        "entrypoint": CAT["entrypoint"],

        "method": CAT["method"],

        "quantity": CAT["payload"]["quantity"],

        "payload": CAT["payload"],

        "apis": [
            {
                "id": i + 1,

                "service": s,

                "path": CAT["routes"][s],

                "method": "POST",

                "dependsOn": [i] if i else [],

                "invokedBy": (
                    "locust" if i == 0
                    else "application"
                )
            }

            for i, s in enumerate(services)
        ],

        "correlationStrategy": "fresh-per-journey"
    }


# ==================================================
# Generate Executable API Contract
# ==================================================

def executable(contract, mode):

    contract["executionMode"] = mode

    for api in contract["apis"]:

        api["url"] = (
            CAT["base_urls"][api["service"]]
            + api["path"]
        )

        if mode == "dependency-driven":

            api["invokedBy"] = "locust"

            if api["dependsOn"]:

                api["payloadFrom"] = (
                    api["dependsOn"][0]
                )

            else:

                api["payload"] = contract["payload"]

    return contract


# ==================================================
# Main Discovery Execution
# ==================================================

def main():

    p = argparse.ArgumentParser()

    g = p.add_mutually_exclusive_group()

    g.add_argument("--trace-id")

    g.add_argument("--correlation-id")

    p.add_argument(
        "--mode",
        choices=[
            "end-to-end",
            "dependency-driven"
        ],
        default="end-to-end"
    )

    p.add_argument(
        "--check-connection",
        action="store_true"
    )

    a = p.parse_args()

    if a.trace_id and not re.fullmatch(
        "[0-9a-f]{32}",
        a.trace_id
    ):

        p.error("Expected 32 hex characters")

    # Connect to authenticated Elasticsearch

    connect_elasticsearch()

    try:

        # Verify authentication and APM access

        verify_connection()

        if a.check_connection:
            return

        # Discover recent reference traces

        for attempt in range(30):

            try:

                filters = [
                    {
                        "term": {
                            "service.name":
                                CAT["entry_service"]
                        }
                    },
                    {
                        "term": {
                            "processor.event":
                                "transaction"
                        }
                    },
                    {
                        "term": {
                            "event.outcome":
                                "success"
                        }
                    },
                    {
                        "range": {
                            "@timestamp": {
                                "gte": APM_LOOKBACK
                            }
                        }
                    },
                    {
                        "exists": {
                            "field":
                                "labels.correlation_id"
                        }
                    }
                ]

                if APM_ENV:

                    filters.append({
                        "term": {
                            "service.environment":
                                APM_ENV
                        }
                    })

                if a.correlation_id:

                    filters.append({
                        "term": {
                            "labels.correlation_id":
                                a.correlation_id
                        }
                    })

                candidates = (
                    [a.trace_id]
                    if a.trace_id
                    else list(dict.fromkeys(
                        d["trace"]["id"]

                        for d in search(
                            filters,
                            20,
                            [{"@timestamp": "desc"}]
                        )
                    ))
                )

                print(
                    f"Attempt {attempt + 1}: "
                    f"{len(candidates)} candidate traces"
                )

                for trace in candidates:

                    print("Inspecting trace:", trace)

                    try:

                        contract = build(
                            search(
                                [{
                                    "term": {
                                        "trace.id": trace
                                    }
                                }],
                                size=5000
                            ),
                            trace
                        )

                    except (
                        ValueError,
                        AssertionError
                    ) as exc:

                        print(
                            "Skipping trace:", trace
                        )

                        print("Reason:", exc)

                        continue

                    contract = executable(
                        contract,
                        a.mode
                    )

                    out = ROOT / "config/journey.json"

                    out.write_text(
                        json.dumps(contract, indent=2),
                        encoding="utf-8"
                    )

                    print(
                        json.dumps(contract, indent=2)
                    )

                    print(
                        "Journey generated successfully:",
                        out
                    )

                    return

            except ApiError as exc:

                if exc.status_code == 401:

                    raise SystemExit(
                        "Authentication failed"
                    )

                if exc.status_code == 403:

                    raise SystemExit(
                        "Insufficient APM permissions"
                    )

                if exc.status_code not in (
                    429, 502, 503, 504
                ):

                    raise SystemExit(
                        f"Elasticsearch API error: {exc}"
                    )

                print("Waiting for APM:", exc)

            except TransportError as exc:

                print(
                    "Waiting for Elasticsearch:", exc
                )

            time.sleep(2)

        raise SystemExit(
            "No complete reference trace found. "
            "Check APM ingestion, environment, "
            "service names and correlation labels."
        )

    finally:

        elastic_client.close()


if __name__ == "__main__":

    main()
