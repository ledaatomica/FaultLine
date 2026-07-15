from pathlib import Path

import yaml

RESILIENCE_FILTER_NAMES = {"CircuitBreaker", "Retry", "RateLimiter", "Bulkhead", "TimeLimiter"}


def _deep_get(d: dict, *keys):
    for k in keys:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def _parse_shorthand_filter(s: str) -> dict | None:
    if "=" not in s:
        return None
    name, _, rest = s.partition("=")
    if name not in RESILIENCE_FILTER_NAMES:
        return None
    args = {}
    for pair in rest.split(","):
        if "=" in pair:
            k, v = pair.split("=", 1)
            args[k] = v
    return {"name": name, "args": args}


def _parse_filter_entry(entry) -> dict | None:
    if isinstance(entry, str):
        return _parse_shorthand_filter(entry)
    if isinstance(entry, dict) and entry.get("name") in RESILIENCE_FILTER_NAMES:
        return {"name": entry["name"], "args": entry.get("args", {})}
    return None


def extract_gateway_filters(yaml_path: Path) -> list[dict]:
    """Extract CircuitBreaker/Retry/etc. filters from a Spring Cloud Gateway application.yml."""
    with yaml_path.open() as f:
        docs = list(yaml.safe_load_all(f))

    findings = []
    for doc in docs:
        gateway = _deep_get(doc, "spring", "cloud", "gateway")
        if not isinstance(gateway, dict):
            continue

        server = gateway.get("server")
        webflux = server.get("webflux") if isinstance(server, dict) else None
        section = webflux if isinstance(webflux, dict) else gateway

        for entry in section.get("default-filters") or []:
            parsed = _parse_filter_entry(entry)
            if parsed:
                findings.append({"scope": "default", "route_id": None, **parsed})

        for route in section.get("routes") or []:
            route_id = route.get("id") if isinstance(route, dict) else None
            for entry in (route.get("filters") or []) if isinstance(route, dict) else []:
                parsed = _parse_filter_entry(entry)
                if parsed:
                    findings.append({"scope": "route", "route_id": route_id, **parsed})

    return findings
