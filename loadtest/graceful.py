import json
import os
import subprocess
import threading
import time

import series
import stepload

HERE = os.path.dirname(os.path.abspath(__file__))
STOP_AFTER = 16.0
WINDOW = 10


def inspect_exit(name: str) -> str:
    return subprocess.run(
        ["docker", "inspect", "--format", "{{.State.ExitCode}}", name], capture_output=True, text=True
    ).stdout.strip()


def main() -> None:
    series.compose("up", "-d", "--no-recreate", "--scale", "web=2")
    series.wait_targets("http://127.0.0.1:9090", 2)
    series.compose("restart", "lb")
    time.sleep(5)
    series.wait_idle("http://127.0.0.1:9090")

    names = subprocess.run(
        ["docker", "ps", "--filter", "name=lab2-web", "--format", "{{.Names}}"], capture_output=True, text=True
    ).stdout.split()
    victim = sorted(names)[0]
    event: dict = {}

    def stopper() -> None:
        time.sleep(STOP_AFTER)
        event["stop_epoch"] = time.time()
        subprocess.run(["docker", "stop", victim], capture_output=True)
        event["done_epoch"] = time.time()
        event["exit_code"] = inspect_exit(victim)

    thread = threading.Thread(target=stopper)
    thread.start()
    with open(os.path.join(HERE, "ids.json"), encoding="utf-8") as handle:
        ids = json.load(handle)
    paths = [f"/telemed-sessions/{i}" for i in ids]
    result = stepload.run("http://127.0.0.1:8082", paths, 4, 200, 0, 1.0, lambda m: print(m, flush=True))
    thread.join()

    rel = event["stop_epoch"] - result["wall_start_epoch"]
    rows = [r for r in result["seconds"] if rel - WINDOW <= r["second"] <= rel + WINDOW]
    summary = {
        "container": victim,
        "exit_code": event["exit_code"],
        "stop_command_seconds": event["done_epoch"] - event["stop_epoch"],
        "stop_second": rel,
        "window_non_2xx": sum(r["non_2xx"] for r in rows),
        "window_connection_errors": sum(r["connection_errors"] for r in rows),
        "window_ok": sum(r["ok_2xx"] for r in rows),
        "max_p99_ms_in_window": max(r["p99_ms"] for r in rows),
        "rows": rows,
    }
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    with open(os.path.join(HERE, "results", "graceful.json"), "w", encoding="utf-8") as handle:
        json.dump(summary, handle, ensure_ascii=False, indent=1)
    print({k: v for k, v in summary.items() if k != "rows"})


if __name__ == "__main__":
    main()
