
"""Discover APM traces using Elasticsearch Basic Authentication."""

import argparse
import json
import os
import re
import time
from getpass import getpass
from pathlib import Path

import requests
from requests.auth import HTTPBasicAuth


ROOT = Path(__file__).resolve().parents[1]

CAT = json.loads(
    (ROOT / "config/api_contract.json").read_text()
)

# ==============================================
# Elasticsearch configuration
# ==============================================

ES = os.getenv(
    "ES_URL", "https://127.0.0.1:9200"
).rstrip("/")

ES_USERNAME = os.getenv("ES_USERNAME", "elastic")
ES_PASSWORD = os.getenv("ES_PASSWORD")

ES_CA_CERT = os.getenv("ES_CA_CERT")

APM_INDEX = os.getenv("APM_INDEX", "traces-apm-*")
APM_ENV = os.getenv("APM_ENV", "factory-lab")

SESSION = requests.Session()


# ==============================================
# Basic Authentication
# ==============================================

def configure_connection():

    password = ES_PASSWORD or getpass(
        "Elasticsearch password: "
    )

    if not ES.startswith("https://"):
        raise SystemExit(
            "Use HTTPS for Basic Authentication."
        )

    SESSION.auth = HTTPBasicAuth(
        ES_USERNAME,
        password
    )

    SESSION.headers.update({
        "Content-Type": "application/json",
        "Accept": "application/json"
    })

    SESSION.verify = ES_CA_CERT or True

    print("Elasticsearch URL:", ES)
    print("Username:", ES_USERNAME)
    print("Authentication: Basic")
    print("APM Index:", APM_INDEX)
    print("APM Environment:", APM_ENV)


# ==============================================
# Elasticsearch request handler
# ==============================================

def es_request(method, path, **kwargs):

    response = SESSION.request(
        method,
        f"{ES}/{path.lstrip('/')}",
        timeout=30,
        allow_redirects=False,
        **kwargs
    )

    if response.status_code == 401:
        raise SystemExit(
            "401 Unauthorized: Check username/password"
        )

    if response.status_code == 403:
        raise SystemExit(
            "403 Forbidden: Check APM index permissions"
        )

    if 300 <= response.status_code < 400:
        raise SystemExit(
            "Unexpected redirect. Check Elasticsearch URL."
        )

    response.raise_for_status()

    try:
        return response.json()

    except ValueError:
        raise SystemExit(
            "Invalid Elasticsearch JSON response"
        )


# ==============================================
# Verify Elasticsearch connection
# ==============================================

def verify_connection():

    result = es_request(
        "GET",
        "/_security/_authenticate"
    )

    print("Authentication successful")
    print("Authenticated user:", result.get("username"))
    print("Roles:", result.get("roles"))

    result = es_request(
        "POST",
        f"/{APM_INDEX}/_search",
        json={
            "size": 0,
            "query": {"match_all": {}}
        }
    )

    print("APM trace index accessible")
    print("Documents:", result["hits"]["total"])


# ==============================================
# Search APM traces
# ==============================================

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

    result = es_request(
        "POST",
        f"/{APM_INDEX}/_search",
        json=body
    )

    if not sort and result["hits"]["total"]["value"] > size:
        raise ValueError("Trace exceeds search size")

    return [
        hit["_source"]
        for hit in result["hits"]["hits"]
    ]


# ==============================================
# Discover and validate service dependencies
# ==============================================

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

        if upstream:

            upstream_name = upstream["service"]["name"]

            if upstream_name != name:
                edges.add((upstream_name, name))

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


# ==============================================
# Generate executable journey
# ==============================================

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


# ==============================================
# Main
# ==============================================

def main():

    parser = argparse.ArgumentParser()

    group = parser.add_mutually_exclusive_group()

    group.add_argument("--trace-id")

    group.add_argument("--correlation-id")

    parser.add_argument(
        "--mode",
        choices=[
            "end-to-end",
            "dependency-driven"
        ],
        default="end-to-end"
    )

    parser.add_argument(
        "--check-connection",
        action="store_true"
    )

    args = parser.parse_args()

    if args.trace_id and not re.fullmatch(
        "[0-9a-f]{32}", args.trace_id
    ):
        parser.error("Expected 32 hex characters")

    configure_connection()

    try:
        verify_connection()

    except requests.exceptions.SSLError as exc:
        raise SystemExit(f"TLS error: {exc}")

    except requests.RequestException as exc:
        raise SystemExit(f"Connection failed: {exc}")

    if args.check_connection:
        return

    for attempt in range(30):

        try:

            filters = [
                {
                    "term": {
                        "service.name": CAT["entry_service"]
                    }
                },
                {
                    "term": {
                        "processor.event": "transaction"
                    }
                },
                {
                    "term": {
                        "event.outcome": "success"
                    }
                },
                {
                    "range": {
                        "@timestamp": {
                            "gte": "now-30m"
                        }
                    }
                },
                {
                    "exists": {
                        "field": "labels.correlation_id"
                    }
                }
            ]

            if APM_ENV:
                filters.append({
                    "term": {
                        "service.environment": APM_ENV
                    }
                })

            if args.correlation_id:

                filters.append({
                    "term": {
                        "labels.correlation_id":
                            args.correlation_id
                    }
                })

            if args.trace_id:

                candidates = [args.trace_id]

            else:

                candidates = list(dict.fromkeys(
                    d["trace"]["id"]
                    for d in search(
                        filters,
                        20,
                        [{"@timestamp": "desc"}]
                    )
                ))

            print(
                f"Attempt {attempt + 1}: "
                f"{len(candidates)} traces found"
            )

            for trace in candidates:

                try:

                    docs = search(
                        [{"term": {"trace.id": trace}}],
                        size=5000
                    )

                    contract = build(docs, trace)

                except (ValueError, AssertionError) as exc:

                    print("Skipping trace:", trace)
                    print("Reason:", exc)

                    continue

                contract = executable(
                    contract,
                    args.mode
                )

                out = ROOT / "config/journey.json"

                out.write_text(
                    json.dumps(contract, indent=2),
                    encoding="utf-8"
                )

                print(json.dumps(contract, indent=2))

                print("Journey generated:", out)

                return

        except requests.exceptions.SSLError as exc:

            raise SystemExit(f"TLS error: {exc}")

        except requests.RequestException as exc:

            if (
                exc.response is not None
                and 400 <= exc.response.status_code < 500
                and exc.response.status_code != 429
            ):
                raise SystemExit(f"Search failed: {exc}")

            print("Waiting for APM:", exc)

        time.sleep(2)

    raise SystemExit(
        "No complete reference trace found. "
        "Check APM ingestion and service dependencies."
    )


if __name__ == "__main__":
    main()

