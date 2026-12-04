"""Benchmark the `data/multi_detail/` endpoint against a Valohai installation.

Subcommands:

- `pick`: choose datum IDs once and save them, so every run uses the same IDs.
  Two sets: `few` (datums from the 2 executions with the most outputs) and
  `many` (datums spread evenly over task executions).
- `baseline`: measure the endpoint as it is before `no_truncate` exists:
  single requests of 100 IDs, and fetching 1000 datums as 10 sequential 100-ID requests.
- `run`: measure `no_truncate=true` with growing numbers of IDs. Stops before a larger size
  when a size was slow or failed, so a slow endpoint is not hit with ever larger requests.

Uses only the standard library. The API token is read from an environment variable and never printed.
"""

import argparse
import gzip
import json
import os
import random
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

OUT_DIR = Path(__file__).parent / "out"
IDS_FILE = OUT_DIR / "ids.json"
REQUEST_TIMEOUT = 180  # seconds; nginx gives up after 120 s


class Api:
    """Make authenticated requests to the Valohai API."""

    def __init__(self, host: str, token: str) -> None:
        self.base = host.rstrip("/") + "/api/v0"
        self.token = token

    def request(self, method: str, path: str, *, query: dict | None = None, body: dict | None = None) -> dict:
        """Send a request and return timing, sizes, headers and the decoded JSON body."""
        url = f"{self.base}/{path.lstrip('/')}"
        if query:
            url += "?" + urllib.parse.urlencode(query)
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Authorization", f"Token {self.token}")
        req.add_header("Accept", "application/json")
        req.add_header("Accept-Encoding", "gzip")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        start = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
                wire = resp.read()
                status, headers = resp.status, resp.headers
        except urllib.error.HTTPError as err:
            wire = err.read()
            status, headers = err.code, err.headers
        except (TimeoutError, urllib.error.URLError) as err:
            return {"status": None, "error": str(err), "seconds": time.perf_counter() - start}
        seconds = time.perf_counter() - start
        raw = gzip.decompress(wire) if headers.get("Content-Encoding") == "gzip" else wire
        try:
            payload = json.loads(raw)
        except ValueError:
            payload = None
        return {
            "status": status,
            "seconds": seconds,
            "wire_bytes": len(wire),
            "raw_bytes": len(raw),
            "gzipped": headers.get("Content-Encoding") == "gzip",
            "x_truncated": headers.get("X-Truncated"),
            "payload": payload,
        }

    def list_all(self, path: str, query: dict, page_size: int = 500, max_results: int | None = None) -> list[dict]:
        """Fetch the results of a paginated list endpoint, all of them or at most `max_results`."""
        results: list[dict] = []
        offset = 0
        while max_results is None or len(results) < max_results:
            limit = page_size if max_results is None else min(page_size, max_results - len(results))
            print(f"  listing {path} offset {offset} ...", flush=True)
            resp = self.request("GET", path, query={**query, "limit": limit, "offset": offset, "no_count": 1})
            if resp["status"] != 200:
                sys.exit(f"Listing {path} failed with status {resp['status']}")
            page = resp["payload"]["results"]
            results.extend(page)
            if len(page) < limit:
                break
            offset += limit
        return results


def pick_ids(api: Api, project: str, total: int, seed: int) -> dict:
    """Choose the `few` and `many` ID sets and return them with a description."""
    executions = api.list_all("executions/", {"project": project, "only": "id,counter,n_outputs,task"})
    executions = [e for e in executions if e.get("n_outputs")]
    task_executions = [e for e in executions if e.get("task")]
    largest = sorted(executions, key=lambda e: e["n_outputs"], reverse=True)[:2]
    print(f"{len(executions)} executions with outputs, {len(task_executions)} of them in tasks")

    few: list[str] = []
    for execution in largest:
        need = (total + 1) // 2
        rows = api.list_all(
            "data/", {"output_execution": execution["id"], "only": "id"}, page_size=1000, max_results=need
        )
        few.extend(r["id"] for r in rows)
    few = few[:total]

    per_execution = -(-total // len(task_executions))  # ceiling division
    many: list[str] = []
    for execution in task_executions:
        resp = api.request(
            "GET", "data/", query={"output_execution": execution["id"], "only": "id", "limit": per_execution}
        )
        many.extend(r["id"] for r in resp["payload"]["results"])
    random.Random(seed).shuffle(many)
    many = many[:total]

    return {
        "project": project,
        "few": {"execution_count": len(largest), "ids": few},
        "many": {"execution_count": len(task_executions), "ids": many},
    }


def multi_detail(api: Api, ids: list[str], query: dict | None = None) -> dict:
    """POST one `multi_detail` request and return its measurements (without the payload)."""
    resp = api.request("POST", "data/multi_detail/", query=query, body={"ids": ids})
    payload = resp.pop("payload", None)
    resp["datums"] = len(payload) if isinstance(payload, dict) and resp.get("status") == 200 else None
    if resp.get("status") != 200 and payload is not None:
        resp["error"] = json.dumps(payload)[:300]
    return resp


def summarize(label: str, results: list[dict]) -> dict:
    """Print and return a one-line summary of repeated measurements."""
    ok = [r for r in results if r.get("status") == 200]
    seconds = [r["seconds"] for r in ok]
    summary = {
        "label": label,
        "requests": len(results),
        "ok": len(ok),
        "median_s": statistics.median(seconds) if seconds else None,
        "min_s": min(seconds) if seconds else None,
        "max_s": max(seconds) if seconds else None,
        "datums": ok[0]["datums"] if ok else None,
        "raw_kb": ok[0]["raw_bytes"] / 1000 if ok else None,
        "wire_kb": ok[0]["wire_bytes"] / 1000 if ok else None,
        "gzipped": ok[0]["gzipped"] if ok else None,
        "x_truncated": ok[0].get("x_truncated") if ok else None,
        "errors": [r.get("error") or r.get("status") for r in results if r.get("status") != 200],
    }
    if seconds:
        print(
            f"{label}: median {summary['median_s']:.2f} s (min {summary['min_s']:.2f}, max {summary['max_s']:.2f}), "
            f"{summary['datums']} datums, {summary['raw_kb']:.0f} kB raw, {summary['wire_kb']:.0f} kB on the wire"
            f"{' (gzip)' if summary['gzipped'] else ''}, X-Truncated={summary['x_truncated']}"
            f"{', errors: ' + str(summary['errors']) if summary['errors'] else ''}",
        )
    else:
        print(f"{label}: all {len(results)} requests failed: {summary['errors']}")
    return summary


def save(kind: str, summaries: list[dict]) -> None:
    """Append the summaries to a JSON lines file in the output directory."""
    path = OUT_DIR / f"{kind}.jsonl"
    with path.open("a") as f:
        for summary in summaries:
            f.write(json.dumps({"time": time.strftime("%Y-%m-%dT%H:%M:%S"), **summary}) + "\n")
    print(f"Saved to {path}")


def run_baseline(api: Api, id_sets: dict, repeats: int) -> None:
    """Measure 100-ID requests, and fetching 1000 datums as 10 sequential requests."""
    summaries = []
    for name in ("few", "many"):
        ids = id_sets[name]["ids"]
        summaries.append(summarize(f"{name}: 100 IDs", [multi_detail(api, ids[:100]) for _ in range(repeats)]))
        chunks = [ids[i : i + 100] for i in range(0, 1000, 100)]
        start = time.perf_counter()
        chunk_results = [multi_detail(api, chunk) for chunk in chunks]
        total = time.perf_counter() - start
        datums = sum(r["datums"] or 0 for r in chunk_results)
        failed = [r.get("error") or r.get("status") for r in chunk_results if r.get("status") != 200]
        print(
            f"{name}: 1000 datums as 10 x 100 IDs: {total:.2f} s in total, {datums} datums, failures: {failed or 'none'}"
        )
        summaries.append({"label": f"{name}: 1000 as 10 x 100", "total_s": total, "datums": datums, "errors": failed})
    save("baseline", summaries)


def run_no_truncate(api: Api, id_sets: dict, sizes: list[int], repeats: int, stop_seconds: float, exclude: str) -> None:
    """Measure `no_truncate=true` with growing sizes, stopping early if a size is slow or fails."""
    query = {"no_truncate": "true", **({"exclude": exclude} if exclude else {})}
    summaries = []
    for name in ("few", "many"):
        ids = id_sets[name]["ids"]
        for size in sizes:
            label = f"{name}: {size} IDs, no_truncate{', exclude=' + exclude if exclude else ''}"
            summary = summarize(label, [multi_detail(api, ids[:size], query) for _ in range(repeats)])
            summaries.append(summary)
            if summary["errors"] or summary["median_s"] is None or summary["median_s"] > stop_seconds:
                print(f"{name}: stopping before larger sizes (errors, or median over {stop_seconds} s)")
                break
    save("no_truncate", summaries)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--host", required=True, help="Valohai installation, e.g. https://app.valohai.com")
    parser.add_argument("--token-env", default="VH_API_TOKEN", help="environment variable holding the API token")
    sub = parser.add_subparsers(dest="command", required=True)
    pick = sub.add_parser("pick", help="choose and save the datum IDs")
    pick.add_argument("--project", required=True, help="ID of the project to pick datums from")
    pick.add_argument("--total", type=int, default=10000)
    pick.add_argument("--seed", type=int, default=0)
    baseline = sub.add_parser("baseline", help="measure the endpoint before no_truncate exists")
    baseline.add_argument("--repeats", type=int, default=5)
    run = sub.add_parser("run", help="measure no_truncate=true with growing sizes")
    run.add_argument("--sizes", type=int, nargs="+", default=[1000, 5000, 10000])
    run.add_argument("--repeats", type=int, default=3)
    run.add_argument(
        "--stop-seconds", type=float, default=15.0, help="do not try larger sizes if the median is above this"
    )
    run.add_argument("--exclude", default="", help="value for the exclude parameter, e.g. metadata")
    args = parser.parse_args()

    token = os.environ.get(args.token_env)
    if not token:
        sys.exit(f"Set the API token in ${args.token_env}")
    api = Api(args.host, token)
    OUT_DIR.mkdir(exist_ok=True)

    if args.command == "pick":
        id_sets = pick_ids(api, args.project, args.total, args.seed)
        IDS_FILE.write_text(json.dumps(id_sets))
        print(
            f"Saved {len(id_sets['few']['ids'])} 'few' IDs from {id_sets['few']['execution_count']} executions and "
            f"{len(id_sets['many']['ids'])} 'many' IDs from {id_sets['many']['execution_count']} executions to {IDS_FILE}",
        )
        return

    id_sets = json.loads(IDS_FILE.read_text())
    if args.command == "baseline":
        run_baseline(api, id_sets, args.repeats)
    else:
        run_no_truncate(api, id_sets, args.sizes, args.repeats, args.stop_seconds, args.exclude)


if __name__ == "__main__":
    main()
