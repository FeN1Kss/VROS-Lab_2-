import argparse
import json
import os
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

import psutil

import stepload

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
COMPOSE = ["docker", "compose", "-f", os.path.join(ROOT, "docker", "docker-compose.yml"), "--env-file", os.path.join(ROOT, ".env")]


def compose(*args: str) -> None:
    subprocess.run([*COMPOSE, *args], check=True, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def targets_up(prom: str) -> int:
    with urllib.request.urlopen(f"{prom}/api/v1/targets") as response:
        data = json.load(response)
    return sum(1 for t in data["data"]["activeTargets"] if t["health"] == "up")


def wait_targets(prom: str, count: int, timeout: float = 90) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        active = targets_up(prom)
        if active == count:
            return
        time.sleep(2)
    raise RuntimeError(f"очікувалось {count} цілей UP")


def prom_query(prom: str, query: str) -> list:
    url = f"{prom}/api/v1/query?" + urllib.parse.urlencode({"query": query})
    with urllib.request.urlopen(url) as response:
        return json.load(response)["data"]["result"]


def wait_idle(prom: str, timeout: float = 300, quiet_checks: int = 4) -> None:
    deadline = time.time() + timeout
    quiet = 0
    while time.time() < deadline:
        cpu = [float(r["value"][1]) for r in prom_query(prom, "rate(process_cpu_seconds_total[20s])")]
        busy = [float(r["value"][1]) for r in prom_query(prom, "http_requests_in_progress")]
        if cpu and max(cpu) < 0.03 and max(busy) == 0:
            quiet += 1
            if quiet >= quiet_checks:
                return
        else:
            quiet = 0
        time.sleep(5)
    raise RuntimeError("екземпляри не заспокоїлись")


def sample_stats(stop: threading.Event, out: list) -> None:
    while not stop.is_set():
        moment = time.time()
        raw = subprocess.run(
            ["docker", "stats", "--no-stream", "--format", "{{json .}}"], capture_output=True, text=True, encoding="utf-8"
        ).stdout
        rows = [json.loads(line) for line in raw.splitlines() if line.strip().startswith("{")]
        out.append({"time": moment, "rows": [r for r in rows if r["Name"].startswith("lab2-")]})


def sample_generator(proc: subprocess.Popen, stop: threading.Event, out: list) -> None:
    root = psutil.Process(proc.pid)
    tracked: dict = {}
    while not stop.is_set():
        try:
            family = root.children(recursive=True)
        except psutil.NoSuchProcess:
            return
        for child in family:
            if child.pid not in tracked:
                tracked[child.pid] = child
                child.cpu_percent(None)
        total = 0.0
        mem = 0
        for pid, item in list(tracked.items()):
            try:
                total += item.cpu_percent(None)
                mem += item.memory_info().rss
            except psutil.NoSuchProcess:
                tracked.pop(pid)
        out.append({"time": time.time(), "cpu_percent_sum": total, "rss_bytes": mem, "processes": len(tracked)})
        time.sleep(2)


def sample_host(stop: threading.Event, out: list) -> None:
    psutil.cpu_percent(None)
    while not stop.is_set():
        time.sleep(2)
        raw = subprocess.run(
            ["docker", "exec", "vmstat", "sh", "-c", "head -1 /proc/stat"], capture_output=True, text=True
        ).stdout.split()
        out.append({"time": time.time(), "host_cpu_percent": psutil.cpu_percent(None), "vm_proc_stat": [int(x) for x in raw[1:]]})


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--instances", type=int, required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--url", default="http://127.0.0.1:8082")
    parser.add_argument("--prom", default="http://127.0.0.1:9090")
    parser.add_argument("--limit", required=True)
    parser.add_argument("--procs", default="4")
    args = parser.parse_args()

    compose("up", "-d", "--no-recreate", "--scale", f"web={args.instances}")
    wait_targets(args.prom, args.instances)
    compose("restart", "lb")
    time.sleep(5)
    wait_idle(args.prom)
    with open(os.path.join(HERE, "ids.json"), encoding="utf-8") as handle:
        paths = [f"/telemed-sessions/{i}" for i in json.load(handle)]
    stepload.run(args.url, paths, 2, 100, 0, 1.0, lambda m: print("прогрів:", m, flush=True))
    out_dir = os.path.join(HERE, "results", args.tag)
    os.makedirs(out_dir, exist_ok=True)

    subprocess.run(["docker", "rm", "-f", "vmstat"], capture_output=True)
    subprocess.run(["docker", "run", "-d", "--name", "vmstat", "alpine", "sleep", "1800"], capture_output=True)
    stats: list = []
    generator: list = []
    host: list = []
    stop = threading.Event()
    proc = subprocess.Popen(
        [
            sys.executable, "-X", "utf8", os.path.join(HERE, "stepload.py"), "--url", args.url,
            "--ids-file", os.path.join(HERE, "ids.json"), "--procs", args.procs, "--generator-limit", args.limit,
            "--out", os.path.join(out_dir, "run"),
        ]
    )
    threads = [
        threading.Thread(target=sample_stats, args=(stop, stats)),
        threading.Thread(target=sample_generator, args=(proc, stop, generator)),
        threading.Thread(target=sample_host, args=(stop, host)),
    ]
    for t in threads:
        t.start()
    try:
        code = proc.wait()
    finally:
        stop.set()
        for t in threads:
            t.join()
        subprocess.run(["docker", "rm", "-f", "vmstat"], capture_output=True)
    if code != 0:
        raise RuntimeError("генератор завершився з помилкою")
    with open(os.path.join(out_dir, "usage.json"), "w", encoding="utf-8") as handle:
        json.dump({"docker": stats, "generator": generator, "host": host}, handle, ensure_ascii=False)


if __name__ == "__main__":
    main()
