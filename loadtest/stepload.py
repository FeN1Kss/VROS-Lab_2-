import argparse
import asyncio
import csv
import json
import math
import multiprocessing as mp
import os
import queue
import statistics
import time
from urllib.parse import urlsplit

REQUEST_TIMEOUT = 5.0
WARMUP_SECONDS = 10
STEP_SECONDS = 20
SKIP_SECONDS = 5
FLUSH_INTERVAL = 0.2
STATUS_TIMEOUT = -1
STATUS_CONNECTION_ERROR = 0


class Connection:
    def __init__(self, reader, writer):
        self.reader = reader
        self.writer = writer
        self.close_after = False


class HttpClient:
    def __init__(self, host: str, port: int):
        self._host = host
        self._port = port
        self._idle: list[Connection] = []
        self._head = f"Host: {host}:{port}\r\nConnection: keep-alive\r\n\r\n".encode()

    async def _open(self) -> Connection:
        reader, writer = await asyncio.open_connection(self._host, self._port)
        return Connection(reader, writer)

    async def _exchange(self, conn: Connection, path: str) -> int:
        conn.writer.write(b"GET " + path.encode() + b" HTTP/1.1\r\n" + self._head)
        header = await conn.reader.readuntil(b"\r\n\r\n")
        lines = header.split(b"\r\n")
        status = int(lines[0].split(b" ", 2)[1])
        length = 0
        close = False
        for line in lines[1:]:
            lowered = line.lower()
            if lowered.startswith(b"content-length:"):
                length = int(line.split(b":", 1)[1])
            elif lowered.startswith(b"connection:") and b"close" in lowered:
                close = True
        if length and status not in (204, 304):
            await conn.reader.readexactly(length)
        conn.close_after = close
        return status

    async def get(self, path: str) -> int:
        conn = self._idle.pop() if self._idle else None
        try:
            if conn is None:
                conn = await asyncio.wait_for(self._open(), REQUEST_TIMEOUT)
            status = await asyncio.wait_for(self._exchange(conn, path), REQUEST_TIMEOUT)
        except asyncio.TimeoutError:
            self._discard(conn)
            return STATUS_TIMEOUT
        except (OSError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ValueError, IndexError):
            self._discard(conn)
            return STATUS_CONNECTION_ERROR
        if conn.close_after:
            self._discard(conn)
        else:
            self._idle.append(conn)
        return status

    @staticmethod
    def _discard(conn) -> None:
        if conn is not None:
            try:
                conn.writer.close()
            except Exception:
                pass

    def close(self) -> None:
        for conn in self._idle:
            self._discard(conn)
        self._idle.clear()


async def _worker_main(index: int, procs: int, host: str, port: int, paths: list, t0: float, rate, stop, out) -> None:
    client = HttpClient(host, port)
    buffer: list = []
    pending: set = set()

    async def shoot(path: str, scheduled: float) -> None:
        sent = time.perf_counter()
        status = await client.get(path)
        buffer.append((scheduled - t0, sent - t0, time.perf_counter() - t0, status))

    async def flusher() -> None:
        while True:
            await asyncio.sleep(FLUSH_INTERVAL)
            now = time.perf_counter() - t0
            batch = buffer[:]
            del buffer[:]
            out.put((index, now, batch))

    flush_task = asyncio.create_task(flusher())
    while time.perf_counter() < t0:
        await asyncio.sleep(0.005)

    next_time = t0 + index / max(rate.value, 1.0)
    counter = index
    while not stop.is_set():
        current = rate.value
        if current <= 0:
            await asyncio.sleep(0.01)
            next_time = max(next_time, time.perf_counter())
            continue
        now = time.perf_counter()
        fired = 0
        while next_time <= now and fired < 2000:
            task = asyncio.create_task(shoot(paths[counter % len(paths)], next_time))
            pending.add(task)
            task.add_done_callback(pending.discard)
            counter += procs
            next_time += procs / current
            fired += 1
        if next_time > now:
            await asyncio.sleep(min(next_time - now, 0.002))
        else:
            await asyncio.sleep(0)

    if pending:
        await asyncio.wait(pending, timeout=REQUEST_TIMEOUT + 1)
    flush_task.cancel()
    out.put((index, time.perf_counter() - t0, buffer[:]))
    out.put((index, None, None))
    client.close()


def _worker(index, procs, host, port, paths, t0, rate, stop, out) -> None:
    asyncio.run(_worker_main(index, procs, host, port, paths, t0, rate, stop, out))


def _percentile(values: list, q: float) -> float:
    if not values:
        return float("nan")
    values = sorted(values)
    k = (len(values) - 1) * q
    lo = math.floor(k)
    hi = math.ceil(k)
    return values[lo] + (values[hi] - values[lo]) * (k - lo)


def per_second(records: list, schedule: dict, seconds: int) -> list:
    rows = []
    sent_by = [0] * seconds
    done_by = [[] for _ in range(seconds)]
    for scheduled, sent, done, status in records:
        s = int(sent)
        if 0 <= s < seconds:
            sent_by[s] += 1
        d = int(done)
        if 0 <= d < seconds:
            done_by[d].append(((done - scheduled) * 1000, status))
    for s in range(seconds):
        items = done_by[s]
        ok = sum(1 for _, st in items if 200 <= st < 300)
        conn = sum(1 for _, st in items if st == STATUS_CONNECTION_ERROR)
        bad = len(items) - ok - conn
        lat = [l for l, _ in items]
        rows.append(
            {
                "second": s,
                "target_rps": schedule.get(s, 0),
                "sent_rps": sent_by[s],
                "achieved_rps": ok,
                "ok_2xx": ok,
                "non_2xx": bad,
                "connection_errors": conn,
                "p50_ms": round(_percentile(lat, 0.50), 3),
                "p95_ms": round(_percentile(lat, 0.95), 3),
                "p99_ms": round(_percentile(lat, 0.99), 3),
            }
        )
    return rows


def step_window(step: int) -> tuple:
    start = WARMUP_SECONDS + step * STEP_SECONDS
    return start + SKIP_SECONDS, start + STEP_SECONDS


def step_summary(records: list, rows: list, step: int, target: float) -> dict:
    lo, hi = step_window(step)
    achieved = [rows[s]["achieved_rps"] for s in range(lo, hi) if s < len(rows)]
    in_window = [r for r in records if lo <= r[2] < hi]
    latencies = [(r[2] - r[0]) * 1000 for r in in_window]
    ok = sum(1 for r in in_window if 200 <= r[3] < 300)
    conn = sum(1 for r in in_window if r[3] == STATUS_CONNECTION_ERROR)
    responses = len(in_window) - conn
    sent = [rows[s]["sent_rps"] for s in range(lo, hi) if s < len(rows)]
    return {
        "step": step,
        "target_rps": target,
        "window_start_s": lo,
        "window_end_s": hi,
        "achieved_mean": statistics.fmean(achieved) if achieved else float("nan"),
        "achieved_std": statistics.stdev(achieved) if len(achieved) > 1 else float("nan"),
        "sent_mean": statistics.fmean(sent) if sent else float("nan"),
        "p50_ms": _percentile(latencies, 0.50),
        "p95_ms": _percentile(latencies, 0.95),
        "p99_ms": _percentile(latencies, 0.99),
        "non_2xx_share": (responses - ok) / responses if responses else float("nan"),
        "connection_errors": conn,
    }


def run(url: str, paths: list, procs: int, start_rate: int, increment: int, generator_limit: float | None, log) -> dict:
    parts = urlsplit(url)
    ctx = mp.get_context("spawn")
    out = ctx.Queue()
    stop = ctx.Event()
    rate = ctx.Value("d", float(start_rate))
    t0 = time.perf_counter() + 2.0
    wall_t0 = time.time() + 2.0
    workers = [
        ctx.Process(target=_worker, args=(k, procs, parts.hostname, parts.port or 80, paths, t0, rate, stop, out))
        for k in range(procs)
    ]
    for w in workers:
        w.start()

    records: list = []
    flushed_at = [0.0] * procs
    finished = set()

    def drain(until: float | None) -> None:
        while True:
            timeout = 0.05 if until is None else max(0.0, min(0.05, t0 + until - time.perf_counter()))
            try:
                index, stamp, batch = out.get(timeout=timeout)
            except queue.Empty:
                if until is None or time.perf_counter() >= t0 + until:
                    return
                continue
            if stamp is None:
                finished.add(index)
            else:
                records.extend(batch)
                flushed_at[index] = stamp

    schedule: dict = {}
    summaries: list = []
    step = 0
    low_streak = 0
    stop_reason = ""
    drain(0.0)
    while True:
        target = start_rate + step * increment
        begin = WARMUP_SECONDS + step * STEP_SECONDS
        if step == 0:
            for s in range(0, WARMUP_SECONDS):
                schedule[s] = start_rate
        rate.value = float(target)
        for s in range(begin, begin + STEP_SECONDS):
            schedule[s] = target
        end = begin + STEP_SECONDS
        drain(end)
        deadline = time.perf_counter() + 2.0
        while min(flushed_at) < end and time.perf_counter() < deadline:
            drain(None)
            if min(flushed_at) >= end:
                break
        seconds = end
        rows = per_second(records, schedule, seconds)
        summary = step_summary(records, rows, step, target)
        summaries.append(summary)
        log(
            f"крок {step} задана={target} досягнута={summary['achieved_mean']:.1f}±{summary['achieved_std']:.1f} "
            f"надсилання={summary['sent_mean']:.1f} p99={summary['p99_ms']:.0f}мс не-2xx={summary['non_2xx_share']:.3f}"
        )
        low_streak = low_streak + 1 if summary["achieved_mean"] < 0.9 * target else 0
        if low_streak >= 2:
            stop_reason = "на двох сходинках поспіль досягнута інтенсивність нижча за 0,9 заданої"
            break
        if generator_limit is not None and summary["achieved_mean"] >= 0.9 * generator_limit:
            stop_reason = "досягнуто межі генератора G"
            break
        step += 1

    rate.value = 0.0
    stop.set()
    while len(finished) < procs:
        drain(None)
    for w in workers:
        w.join()
    total_seconds = end + 8
    rows = per_second(records, schedule, total_seconds)
    summaries = [step_summary(records, rows, s["step"], s["target_rps"]) for s in summaries]
    return {
        "wall_start_epoch": wall_t0,
        "warmup_seconds": WARMUP_SECONDS,
        "step_seconds": STEP_SECONDS,
        "skip_seconds": SKIP_SECONDS,
        "procs": procs,
        "stop_reason": stop_reason,
        "generator_limit": generator_limit,
        "steps": summaries,
        "seconds": rows,
    }


def build_paths(base_path: str, ids_file: str | None) -> list:
    if ids_file is None:
        return [base_path]
    with open(ids_file, encoding="utf-8") as handle:
        ids = json.load(handle)
    return [f"{base_path}/{i}" for i in ids]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8082")
    parser.add_argument("--path", default="/telemed-sessions")
    parser.add_argument("--ids-file")
    parser.add_argument("--start-rate", type=int, default=200)
    parser.add_argument("--increment", type=int, default=200)
    parser.add_argument("--procs", type=int, default=4)
    parser.add_argument("--generator-limit", type=float)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    paths = build_paths(args.path, args.ids_file)
    result = run(args.url, paths, args.procs, args.start_rate, args.increment, args.generator_limit, lambda m: print(m, flush=True))

    base = args.out
    os.makedirs(os.path.dirname(os.path.abspath(base)), exist_ok=True)
    with open(base + ".json", "w", encoding="utf-8") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=1)
    with open(base + ".csv", "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(result["seconds"][0].keys()))
        writer.writeheader()
        writer.writerows(result["seconds"])
    print("зупинка:", result["stop_reason"])


if __name__ == "__main__":
    main()
