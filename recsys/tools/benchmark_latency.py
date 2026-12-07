import argparse
import http.client
import json
import math
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit


def connection_for(url: str):
    parsed = urlsplit(url)
    if parsed.scheme == "https":
        return http.client.HTTPSConnection(parsed.hostname, parsed.port or 443, timeout=5)
    if parsed.scheme == "http":
        return http.client.HTTPConnection(parsed.hostname, parsed.port or 80, timeout=5)
    raise ValueError(f"esquema de URL no soportado: {parsed.scheme}")


def request_json(url: str, path: str) -> tuple[float, int, str | None]:
    connection = connection_for(url)
    started = time.perf_counter()
    try:
        connection.request("GET", path, headers={"Accept": "application/json"})
        response = connection.getresponse()
        body = response.read()
        elapsed_ms = (time.perf_counter() - started) * 1000
        if response.status != 200:
            return elapsed_ms, response.status, body[:200].decode("utf-8", errors="replace")
        return elapsed_ms, response.status, None
    except (OSError, http.client.HTTPException, TimeoutError) as exc:
        return (time.perf_counter() - started) * 1000, 0, str(exc)
    finally:
        connection.close()


def request_on_connection(connection, path: str) -> tuple[float, int, str | None]:
    started = time.perf_counter()
    try:
        connection.request("GET", path, headers={"Accept": "application/json"})
        response = connection.getresponse()
        body = response.read()
        elapsed_ms = (time.perf_counter() - started) * 1000
        if response.status != 200:
            return elapsed_ms, response.status, body[:200].decode("utf-8", errors="replace")
        return elapsed_ms, response.status, None
    except (OSError, http.client.HTTPException, TimeoutError) as exc:
        return (time.perf_counter() - started) * 1000, 0, str(exc)


def percentile(values: list[float], quantile: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(quantile * len(ordered)) - 1)]


def run_scenario(name: str, url: str, path_for_worker, concurrency: int, duration: float) -> dict:
    failures = []
    latencies = []
    lock = threading.Lock()
    start = threading.Event()
    ready = threading.Barrier(concurrency + 1)
    stop_at = [0.0]

    def worker(worker_id: int) -> None:
        path = path_for_worker(worker_id)
        connection = connection_for(url)
        warmup = request_on_connection(connection, path)
        warmup_failed = warmup[1] != 200
        if warmup_failed:
            with lock:
                failures.append({"status": warmup[1], "detail": warmup[2]})
        ready.wait()
        if warmup_failed:
            connection.close()
            return
        start.wait()
        try:
            while time.monotonic() < stop_at[0]:
                elapsed_ms, status, detail = request_on_connection(connection, path)
                with lock:
                    if status == 200:
                        latencies.append(elapsed_ms)
                    else:
                        failures.append({"status": status, "detail": detail})
                        connection.close()
                        connection = connection_for(url)
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        workers = [executor.submit(worker, worker_id) for worker_id in range(concurrency)]
        ready.wait()
        stop_at[0] = time.monotonic() + duration
        start.set()
        for worker in workers:
            worker.result()

    if not latencies:
        return {
            "scenario": name,
            "requests": 0,
            "errors": len(failures),
            "failure_samples": failures[:3],
        }

    return {
        "scenario": name,
        "requests": len(latencies),
        "requests_per_second": round(len(latencies) / duration, 2),
        "errors": len(failures),
        "mean_ms": round(statistics.fmean(latencies), 2),
        "p50_ms": round(percentile(latencies, 0.50), 2),
        "p95_ms": round(percentile(latencies, 0.95), 2),
        "p99_ms": round(percentile(latencies, 0.99), 2),
        "max_ms": round(max(latencies), 2),
        "failure_samples": failures[:3],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Mide la latencia del motor de recomendaciones")
    parser.add_argument("--gateway-url", default="http://gateway:8000")
    parser.add_argument("--recsys-url", default="http://recsys:8000")
    parser.add_argument("--concurrency", type=int, default=10)
    parser.add_argument("--duration-seconds", type=float, default=10)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--target-ms", type=float, default=100)
    args = parser.parse_args()
    if args.concurrency < 1 or args.duration_seconds <= 0 or not 1 <= args.limit <= 20:
        parser.error("concurrency, duration-seconds o limit fuera de rango")

    _, status, detail = request_json(args.gateway_url, "/api/movies?size=1")
    if status != 200:
        raise RuntimeError(f"no se pudo obtener una película de prueba: HTTP {status} {detail}")
    sample_connection = connection_for(args.gateway_url)
    try:
        sample_connection.request("GET", "/api/movies?size=1")
        sample_response = sample_connection.getresponse()
        sample_movie = json.loads(sample_response.read())
    finally:
        sample_connection.close()
    if not sample_movie.get("items"):
        raise RuntimeError("el catálogo no contiene una película para la prueba")
    movie_id = sample_movie["items"][0]["id"]

    scenarios = [
        (
            "diagnostic_gateway_status",
            args.gateway_url,
            lambda _worker_id: "/api/status",
        ),
        (
            "gateway_recommendations",
            args.gateway_url,
            lambda worker_id: (
                f"/api/recommendations?user_id=usr_{worker_id + 1:04d}&limit={args.limit}"
            ),
        ),
        (
            "recsys_recommendations",
            args.recsys_url,
            lambda worker_id: (
                f"/recommendations?user_id=usr_{worker_id + 1:04d}&limit={args.limit}"
            ),
        ),
        (
            "gateway_similar",
            args.gateway_url,
            lambda _worker_id: f"/api/movies/{movie_id}/similar?limit={args.limit}",
        ),
        (
            "recsys_similar",
            args.recsys_url,
            lambda _worker_id: f"/movies/{movie_id}/similar?limit={args.limit}",
        ),
    ]

    results = [
        run_scenario(name, url, path_for_worker, args.concurrency, args.duration_seconds)
        for name, url, path_for_worker in scenarios
    ]
    report = {
        "acceptance": {
            "criterion": "gateway p95 below target",
            "target_ms": args.target_ms,
            "concurrency": args.concurrency,
            "duration_seconds_per_scenario": args.duration_seconds,
            "limit": args.limit,
        },
        "results": results,
    }
    print(json.dumps(report, indent=2))

    gateway_results = [
        row
        for row in results
        if row["scenario"] in ("gateway_recommendations", "gateway_similar")
    ]
    passed = all(
        row.get("errors", 0) == 0 and row.get("p95_ms", float("inf")) < args.target_ms
        for row in gateway_results
    )
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
