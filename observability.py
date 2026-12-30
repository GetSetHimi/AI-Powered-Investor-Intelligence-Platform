"""Small dependency-free Prometheus exposition for low-cardinality signals."""

from collections import defaultdict
from threading import Lock

_lock = Lock()
_requests: dict[tuple[str, str, str], int] = defaultdict(int)
_latency: dict[tuple[str, str], tuple[list[int], float, int]] = {}
_cache: dict[str, int] = defaultdict(int)

_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)


def record_request(method: str, route: str, status: int, seconds: float) -> None:
    key = (method, route, str(status))
    duration_key = (method, route)
    with _lock:
        _requests[key] += 1
        counts, total, observations = _latency.setdefault(
            duration_key, ([0] * (len(_BUCKETS) + 1), 0.0, 0)
        )
        duration = max(0.0, seconds)
        for index, bucket in enumerate(_BUCKETS):
            if duration <= bucket:
                counts[index] += 1
        counts[-1] += 1
        _latency[duration_key] = (counts, total + duration, observations + 1)


def record_cache(result: str) -> None:
    if result not in {"hit", "miss", "error", "write"}:
        return
    with _lock:
        _cache[result] += 1


def exposition(job_states: dict[str, int] | None = None) -> str:
    with _lock:
        requests = dict(_requests)
        latency = {
            key: (list(counts), total, observations)
            for key, (counts, total, observations) in _latency.items()
        }
        cache = dict(_cache)

    lines = [
        "# HELP investor_http_requests_total Completed HTTP requests.",
        "# TYPE investor_http_requests_total counter",
    ]
    for (method, route, status), value in sorted(requests.items()):
        lines.append(
            f'investor_http_requests_total{{method="{method}",route="{route}",status="{status}"}} {value}'
        )
    lines += [
        "# HELP investor_http_request_duration_seconds HTTP request duration.",
        "# TYPE investor_http_request_duration_seconds histogram",
    ]
    for (method, route), (counts, total, observations) in sorted(latency.items()):
        label = f'method="{method}",route="{route}"'
        for index, bucket in enumerate(_BUCKETS):
            lines.append(
                f'investor_http_request_duration_seconds_bucket{{{label},le="{bucket:g}"}} {counts[index]}'
            )
        lines.append(
            f'investor_http_request_duration_seconds_bucket{{{label},le="+Inf"}} {observations}'
        )
        lines.append(
            f"investor_http_request_duration_seconds_sum{{{label}}} {total:.9f}"
        )
        lines.append(
            f"investor_http_request_duration_seconds_count{{{label}}} {observations}"
        )
    lines += [
        "# HELP investor_answer_cache_events_total Exact answer cache events.",
        "# TYPE investor_answer_cache_events_total counter",
    ]
    for result, value in sorted(cache.items()):
        lines.append(f'investor_answer_cache_events_total{{result="{result}"}} {value}')
    lines += [
        "# HELP investor_ingestion_jobs Current persistent ingestion jobs by state.",
        "# TYPE investor_ingestion_jobs gauge",
    ]
    for state, value in sorted((job_states or {}).items()):
        lines.append(f'investor_ingestion_jobs{{state="{state}"}} {value}')
    return "\n".join(lines) + "\n"
