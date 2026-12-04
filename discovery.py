
"""Discover reference traces from authenticated Elastic APM."""

import argparse
import json
import os
import re
import time
from pathlib import Path

import requests


ROOT = Path(__file__).resolve().parents[1]

CAT = json.loads(
    (ROOT / "config/api_contract.json").read_text()
)

# -----------------------------------------------
# Elasticsearch configuration
# -----------------------------------------------

ES = os.getenv("ES_URL", "").rstrip("/")

ES_API_KEY = os.getenv("ES_API_KEY")
ES_ACCESS_TOKEN = os.getenv("ES_ACCESS_TOKEN")
ES_CA_CERT = os.getenv("ES_CA_CERT")

APM_INDEX = os.getenv("APM_INDEX", "traces-apm-*")
APM_ENV = os.getenv("APM_ENV", "factory-lab")
APM_LOOKBACK = os.getenv("APM_LOOKBACK", "now-30m")

SESSION = requests.Session()


# -----------------------------------------------
# Authenticated Elasticsearch connection
# -----------------------------------------------

def configure_connection():

    if not ES:
        raise SystemExit(
            "Set ES_URL to your Elasticsearch endpoint."
        )

    SESSION.headers.update({
        "Content-Type": "application/json",
        "Accept": "application/json"
    })

    if ES_API_KEY:
        SESSION.headers["Authorization"] = (
            f"ApiKey {ES_API_KEY}"
        )
        auth_mode = "API Key"

    elif ES_ACCESS_TOKEN:
        SESSION.headers["Authorization"] = (
            f"Bearer {ES_ACCESS_TOKEN}"
        )
        auth_mode = "Bearer Token"

    else:
        raise SystemExit(
            "Set ES_API_KEY or ES_ACCESS_TOKEN."
        )

    # Keep TLS certificate validation enabled.
    SESSION.verify = ES_CA_CERT if ES_CA_CERT else True

    if not ES.startswith("https://"):
        raise SystemExit(
            "HTTPS is required for authenticated discovery."
        )

    print("Elasticsearch:", ES)
    print("Authentication:", auth_mode)
    print("APM index:", APM_INDEX)
    print("APM environment:", APM_ENV)


# -----------------------------------------------
# Elasticsearch request helper
# -----------------------------------------------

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
            "401 Unauthorized: Invalid or expired "
            "API key/access token."
        )

    if response.status_code == 403:
        raise SystemExit(
            "403 Forbidden: Check APM index privileges."
        )

    if 300 <= response.status_code < 400:
        raise SystemExit(
            "Unexpected redirect. Check whether ES_URL "
            "points to Kibana or a SAML login gateway."
        )

    response.raise_for_status()

    try:
        return response.json()
    except ValueError:
        raise SystemExit(
            "Expected Elasticsearch JSON response. "
            "Verify the configured ES_URL."
        )


# -----------------------------------------------
# Verify authenticated connection
# -----------------------------------------------

def verify_connection():

    identity = es_request(
        "GET",
        "/_security/_authenticate"
    )

    print("Authenticated as:", identity.get("username"))
    print("Authentication type:",
          identity.get("authentication_type"))

    result = es_request(
        "POST",
        f"/{APM_INDEX}/_search",
        json={
            "size": 0,
            "query": {
                "match_all": {}
            }
        }
    )

    print("APM index access successful.")
    print("Matching documents:", result["hits"]["total"])


# -----------------------------------------------
# Search APM traces
# -----------------------------------------------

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

    hits = result["hits"]["hits"]

    total = result["hits"]["total"]["value"]

    if total > size and not sort:
        raise ValueError(
            f"Trace exceeds configured search size: {size}"
        )

    return [hit["_source"] for hit in hits]


# -----------------------------------------------
# Build service dependency topology
# -----------------------------------------------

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
            raise ValueError("Unexpected trace ID")

        cid = d.get("labels", {}).get(
            "correlation_id"
        )

        if not cid:
            raise ValueError(
                f"Missing correlation label: {name}"
            )

        cids.add(cid)

        parent = d.get("parent", {}).get("id")

        upstream = spans.get(parent) or tx.get(parent)

        if upstream:
            upstream_service = upstream["service"]["name"]

            if upstream_service != name:
                edges.add((upstream_service, name))

    expected = set(zip(services, services[1:]))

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
            list(edge)
            for edge in zip(services, services[1:])
        ],

        "entrypoint": CAT["entrypoint"],
        "method": CAT["method"],
        "quantity": CAT["payload"]["quantity"],
        "payload": CAT["payload"],

        "apis": [
            {
                "id": i + 1,
                "service": service,
                "path": CAT["routes"][service],
                "method": "POST",
                "dependsOn": [i] if i else [],
                "invokedBy": (
                    "locust" if i == 0
                    else "application"
                )
            }
            for i, service in enumerate(services)
        ],

        "correlationStrategy": "fresh-per-journey"
    }


# -----------------------------------------------
# Generate executable performance contract
# -----------------------------------------------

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
                api["payloadFrom"] = api["dependsOn"][0]
            else:
                api["payload"] = contract["payload"]

    return contract


# -----------------------------------------------
# Main discovery execution
# -----------------------------------------------

def main():

    parser = argparse.ArgumentParser()

    group = parser.add_mutually_exclusive_group()

    group.add_argument("--trace-id")
    group.add_argument("--correlation-id")

    parser.add_argument(
        "--mode",
        choices=["end-to-end", "dependency-driven"],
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
    verify_connection()

    if args.check_connection:
        return

    for attempt in range(30):

        try:

            filters = [
                {"term": {
                    "service.name": CAT["entry_service"]
                }},
                {"term": {
                    "processor.event": "transaction"
                }},
                {"term": {
                    "event.outcome": "success"
                }},
                {"range": {
                    "@timestamp": {
                        "gte": APM_LOOKBACK
                    }
                }},
                {"exists": {
                    "field": "labels.correlation_id"
                }}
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

                documents = search(
                    filters,
                    20,
                    [{"@timestamp": "desc"}]
                )

                candidates = list(dict.fromkeys(
                    d["trace"]["id"]
                    for d in documents
                ))

            print(
                f"Attempt {attempt + 1}: "
                f"{len(candidates)} candidate traces"
            )

            for trace in candidates:

                try:

                    docs = search(
                        [{"term": {"trace.id": trace}}],
                        size=5000
                    )

                    contract = build(docs, trace)

                except (ValueError, AssertionError) as exc:

                    print(
                        f"Skipping trace {trace}: {exc}"
                    )

                    continue

                contract = executable(
                    contract,
                    args.mode
                )

                out = ROOT / "config/journey.json"

                out.write_text(
                    json.dumps(contract, indent=2)
                )

                print(json.dumps(contract, indent=2))
                print("Journey generated:", out)

                return

        except requests.exceptions.SSLError as exc:

            raise SystemExit(
                f"TLS certificate validation failed: {exc}"
            )

        except requests.RequestException as exc:

            print("Waiting for APM:", exc)

        time.sleep(2)

    raise SystemExit(
        "No complete reference trace found. "
        "Check APM ingestion, service names, "
        "environment and correlation labels."
    )


if __name__ == "__main__":
    main()
