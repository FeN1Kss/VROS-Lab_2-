import json
import os
import subprocess
import threading
import time

import series
import stepload

HERE = os.path.dirname(os.path.abspath(__file__))
QUERY = "select count(*) from pg_stat_activity where datname='telemed' and backend_type='client backend' and application_name=''"


def main() -> None:
    series.compose("restart", "lb")
    time.sleep(5)
    series.wait_idle("http://127.0.0.1:9090")
    with open(os.path.join(HERE, "ids.json"), encoding="utf-8") as handle:
        paths = [f"/telemed-sessions/{i}" for i in json.load(handle)]
    peak = [0]
    stop = threading.Event()

    def monitor() -> None:
        while not stop.is_set():
            out = subprocess.run(
                ["docker", "exec", "lab2-db-1", "psql", "-U", "app", "-d", "telemed", "-tAc", QUERY],
                capture_output=True, text=True,
            ).stdout.strip()
            if out.isdigit():
                peak[0] = max(peak[0], int(out))

    thread = threading.Thread(target=monitor)
    thread.start()
    stepload.run("http://127.0.0.1:8082", paths, 4, 800, 0, 1.0, lambda m: print(m, flush=True))
    stop.set()
    thread.join()
    instances = len(subprocess.run(["docker", "ps", "--filter", "name=lab2-web", "-q"], capture_output=True, text=True).stdout.split())
    result = {"instances": instances, "pool_size": 10, "peak_connections": peak[0]}
    with open(os.path.join(HERE, "results", "pool_check.json"), "w", encoding="utf-8") as handle:
        json.dump(result, handle)
    print(result)


if __name__ == "__main__":
    main()
