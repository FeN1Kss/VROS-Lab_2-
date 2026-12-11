import json
import math
import os
import re
import urllib.parse
import urllib.request

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RESULTS = os.path.join(HERE, "results")
IMG = os.path.join(ROOT, "report", "img")
PROM = "http://127.0.0.1:9090"
PATH_SELECTOR = 'path="/telemed-sessions/{session_id}",method="GET"'
BOUNDS_MS = [2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000]
POD_LIMIT_CPUS = 1.0
REPEATS = (1, 2, 3)
MAIN = 2


def fetch(query: str, at: float) -> list:
    url = f"{PROM}/api/v1/query?" + urllib.parse.urlencode({"query": query, "time": f"{at:.3f}"})
    with urllib.request.urlopen(url) as response:
        data = json.load(response)
    return data["data"]["result"]


def raw_series(metric: str, selector: str, start: float, end: float) -> dict:
    span = int(end - start + 60)
    query = f"{metric}{{{selector}}}[{span}s]" if selector else f"{metric}[{span}s]"
    out: dict = {}
    for item in fetch(query, end + 30):
        key = tuple(sorted((k, v) for k, v in item["metric"].items() if k not in ("__name__",)))
        out[key] = [(float(t), float(v)) for t, v in item["values"]]
    return out


def interpolate(points: list, moment: float) -> float:
    if moment <= points[0][0]:
        return points[0][1]
    if moment >= points[-1][0]:
        return points[-1][1]
    lo, hi = 0, len(points) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if points[mid][0] <= moment:
            lo = mid
        else:
            hi = mid
    (t0, v0), (t1, v1) = points[lo], points[hi]
    return v0 + (v1 - v0) * (moment - t0) / (t1 - t0)


def instance_of(key: tuple) -> str:
    return dict(key).get("instance", "?")


class RunData:
    def __init__(self, instances: int, tag: str):
        self.instances = instances
        self.tag = tag
        with open(os.path.join(RESULTS, tag, "run.json"), encoding="utf-8") as handle:
            self.run = json.load(handle)
        self.start = self.run["wall_start_epoch"]
        self.end = self.start + len(self.run["seconds"])
        self.buckets = raw_series("http_request_duration_seconds_bucket", PATH_SELECTOR, self.start, self.end)
        self.counts = raw_series("http_request_duration_seconds_count", PATH_SELECTOR, self.start, self.end)
        self.cpu = raw_series("process_cpu_seconds_total", "", self.start, self.end)
        self.progress = raw_series("http_requests_in_progress", "", self.start, self.end)
        self.requests = raw_series("http_requests_total", PATH_SELECTOR + ',code="200"', self.start, self.end)

    def cumulative(self, moment: float) -> dict:
        totals: dict = {}
        for key, points in self.buckets.items():
            le = dict(key)["le"]
            totals[le] = totals.get(le, 0.0) + interpolate(points, moment)
        return totals

    def window_buckets(self, lo: float, hi: float) -> list:
        a = self.cumulative(self.start + lo)
        b = self.cumulative(self.start + hi)
        out = []
        for bound in BOUNDS_MS:
            label = format_le(bound / 1000)
            out.append((bound, b.get(label, 0.0) - a.get(label, 0.0)))
        total = b.get("+Inf", 0.0) - a.get("+Inf", 0.0)
        return out, total

    def cpu_cores(self, lo: float, hi: float) -> dict:
        out = {}
        for key, points in self.cpu.items():
            used = interpolate(points, self.start + hi) - interpolate(points, self.start + lo)
            out[instance_of(key)] = used / (hi - lo)
        return out

    def in_progress(self, lo: float, hi: float) -> dict:
        out = {}
        for key, points in self.progress.items():
            values = [v for t, v in points if self.start + lo <= t <= self.start + hi]
            if values:
                out[instance_of(key)] = sum(values) / len(values)
        return out

    def rps(self, lo: float, hi: float) -> dict:
        out = {}
        for key, points in self.requests.items():
            out[instance_of(key)] = (interpolate(points, self.start + hi) - interpolate(points, self.start + lo)) / (hi - lo)
        return out


def format_le(seconds: float) -> str:
    text = repr(float(seconds))
    return text


def quantile(buckets: list, total: float, q: float) -> tuple:
    rank = q * total
    prev_bound, prev_count = 0.0, 0.0
    for bound, count in buckets:
        if prev_count < rank <= count:
            value = prev_bound + (bound - prev_bound) * (rank - prev_count) / (count - prev_count)
            return value, prev_bound, bound
        prev_bound, prev_count = bound, count
    return float(buckets[-1][0]), None, None


def active_series(data: dict, lo: float, hi: float, start: float) -> dict:
    return {k: v for k, v in data.items() if v and v[-1][0] >= start + lo}


def analyze_run(rd: RunData) -> list:
    rows = []
    for step in rd.run["steps"]:
        lo, hi = step["window_start_s"], step["window_end_s"]
        buckets, total = rd.window_buckets(lo, hi)
        p99, b_lo, b_hi = quantile(buckets, total, 0.99)
        cpu = rd.cpu_cores(lo, hi)
        prog = rd.in_progress(lo, hi)
        rps = rd.rps(lo, hi)
        busy = [v for v in rps.values() if v > 1]
        rows.append(
            {
                "step": step["step"],
                "target": step["target_rps"],
                "achieved": step["achieved_mean"],
                "std": step["achieved_std"],
                "client_p99_ms": step["p99_ms"],
                "server_p99_ms": p99,
                "server_bucket": (b_lo, b_hi),
                "server_total": total,
                "non_2xx_share": step["non_2xx_share"],
                "cpu_mean_cores": sum(cpu[i] for i in rps if i in cpu and rps[i] > 1) / max(1, len(busy)),
                "in_progress_mean": sum(prog[i] for i in rps if i in prog and rps[i] > 1) / max(1, len(busy)),
                "buckets": buckets,
            }
        )
    return rows


def fit_usl(points: list, x1: float) -> dict:
    rows = []
    for n, x in points:
        c = x / x1
        rows.append((n, c, n / c - 1, n - 1, n * (n - 1)))
    suv = sum(u * u for *_, u, v in rows)
    svv = sum(v * v for *_, u, v in rows)
    suvv = sum(u * v for *_, u, v in rows)
    suy = sum(u * y for _, _, y, u, _ in rows)
    svy = sum(v * y for _, _, y, _, v in rows)
    den = suv * svv - suvv**2
    sigma = (svv * suy - suvv * svy) / den
    kappa = (suv * svy - suvv * suy) / den
    note = "двопараметрична"
    if sigma < 0 or kappa < 0:
        if sigma < 0:
            sigma, kappa, note = 0.0, svy / svv, "σ<0, прирівняно до 0"
        else:
            sigma, kappa, note = suy / suv, 0.0, "κ<0, прирівняно до 0"
        if kappa < 0:
            kappa = 0.0
        if sigma < 0:
            sigma = 0.0
    nstar = math.sqrt((1 - sigma) / kappa) if kappa > 0 and sigma < 1 else None
    return {"rows": rows, "sigma": sigma, "kappa": kappa, "nstar": nstar, "note": note}


def usl(n: float, x1: float, sigma: float, kappa: float) -> float:
    return x1 * n / (1 + sigma * (n - 1) + kappa * n * (n - 1))


def plot_run(rd: RunData, analysis: list, path: str) -> None:
    seconds = rd.run["seconds"]
    t = [r["second"] for r in seconds]
    fig, axes = plt.subplots(4, 1, figsize=(10, 12), sharex=True)
    ax = axes[0]
    ax.step(t, [r["target_rps"] for r in seconds], where="post", label="задана")
    ax.plot(t, [r["achieved_rps"] for r in seconds], label="досягнута")
    ax.set_ylabel("req/s")
    ax.legend(loc="upper left")
    ax.set_title(f"{rd.instances} екз.: інтенсивність")

    ax = axes[1]
    ax.plot(t, [min(r["p99_ms"], 20000) for r in seconds], label="p99 клієнта (за секунду)", alpha=0.7)
    ticks, values = [], []
    for moment in range(15, len(seconds), 5):
        buckets, total = rd.window_buckets(moment - 15, moment)
        if total > 0:
            ticks.append(moment)
            values.append(quantile(buckets, total, 0.99)[0])
    ax.plot(ticks, values, label="p99 сервера (вікно 15 с, крок 5 с)")
    ax.set_yscale("log")
    ax.set_ylabel("мс")
    ax.legend(loc="upper left")

    colors = {}
    ax = axes[2]
    for key, points in rd.requests.items():
        inst = instance_of(key)
        xs, ys = [], []
        for moment in range(5, len(seconds)):
            xs.append(moment)
            ys.append(interpolate(points, rd.start + moment) - interpolate(points, rd.start + moment - 1))
        (line,) = ax.plot(xs, ys, label=inst)
        colors[inst] = line.get_color()
    ax.set_ylabel("запитів за секунду")
    ax.legend(loc="upper left", fontsize=7)

    ax = axes[3]
    ax2 = ax.twinx()
    for key, points in rd.cpu.items():
        inst = instance_of(key)
        xs, ys = [], []
        for moment in range(10, len(seconds)):
            xs.append(moment)
            ys.append((interpolate(points, rd.start + moment) - interpolate(points, rd.start + moment - 5)) / 5 * 100)
        if inst in colors:
            ax.plot(xs, ys, color=colors[inst])
    for key, points in rd.progress.items():
        inst = instance_of(key)
        if inst in colors:
            xs = [p[0] - rd.start for p in points]
            ax2.plot(xs, [p[1] for p in points], color=colors[inst], linestyle="--", alpha=0.7)
    ax.set_ylabel("CPU, % ядра (суцільна)")
    ax2.set_ylabel("в обробці (пунктир)")
    ax.set_xlabel("час від початку прогону, с")
    ax.set_xlim(0, len(seconds))
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


def parse_mem(text: str) -> float:
    value = text.split("/")[0].strip()
    match = re.match(r"([\d.]+)(\w+)", value)
    factor = {"B": 1 / 1048576, "KiB": 1 / 1024, "MiB": 1, "GiB": 1024}[match.group(2)]
    return float(match.group(1)) * factor


def usage_for_window(tag: str, lo: float, hi: float) -> dict:
    with open(os.path.join(RESULTS, tag, "usage.json"), encoding="utf-8") as handle:
        usage = json.load(handle)
    with open(os.path.join(RESULTS, tag, "run.json"), encoding="utf-8") as handle:
        start = json.load(handle)["wall_start_epoch"]
    a, b = start + lo, start + hi
    groups: dict = {}
    for sample in usage["docker"]:
        if a <= sample["time"] <= b:
            for row in sample["rows"]:
                name = re.sub(r"-\d+$", "", row["Name"]) if "web" in row["Name"] else row["Name"]
                groups.setdefault(name, []).append((float(row["CPUPerc"].strip("%")), parse_mem(row["MemUsage"])))
    docker = {
        name: {"cpu_percent": sum(x[0] for x in v) / len(v), "mem_mib": sum(x[1] for x in v) / len(v), "samples": len(v)}
        for name, v in groups.items()
    }
    gen = [g for g in usage["generator"] if a <= g["time"] <= b]
    host = [h for h in usage["host"] if a <= h["time"] <= b]
    vm = []
    for first, second in zip(host, host[1:]):
        delta = [y - x for x, y in zip(first["vm_proc_stat"], second["vm_proc_stat"])]
        total = sum(delta[:8])
        idle = delta[3] + delta[4]
        if total > 0:
            vm.append(100 * (total - idle) / total)
    return {
        "docker": docker,
        "generator_cpu_percent_of_core": sum(g["cpu_percent_sum"] for g in gen) / len(gen) if gen else None,
        "generator_rss_mib": sum(g["rss_bytes"] for g in gen) / len(gen) / 1048576 if gen else None,
        "host_cpu_percent": sum(h["host_cpu_percent"] for h in host) / len(host) if host else None,
        "vm_cpu_percent": sum(vm) / len(vm) if vm else None,
    }


def process_series(repeat: int, with_charts: bool) -> dict:
    data = {n: RunData(n, f"n{n}_r{repeat}") for n in (1, 2, 3, 4)}
    analysis = {n: analyze_run(rd) for n, rd in data.items()}
    best = {n: max(rows, key=lambda r: r["achieved"]) for n, rows in analysis.items()}
    x1 = best[1]["achieved"]
    fit = fit_usl([(n, best[n]["achieved"]) for n in (2, 3, 4)], x1)
    return {"data": data, "analysis": analysis, "best": best, "fit": fit, "x1": x1}


def median(values: list) -> float:
    ordered = sorted(values)
    mid = len(ordered) // 2
    return ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2


def main() -> None:
    os.makedirs(IMG, exist_ok=True)
    series = {r: process_series(r, r == MAIN) for r in REPEATS}
    main_series = series[MAIN]
    data, analysis, best, fit, x1 = (main_series[k] for k in ("data", "analysis", "best", "fit", "x1"))
    limit = data[1].run["generator_limit"]

    first = analysis[1][0]
    threshold = min(BOUNDS_MS, key=lambda b: (abs(b - first["server_p99_ms"]), -b))

    m4 = {}
    for n in (1, 4):
        points = []
        for row in analysis[n]:
            total = row["server_total"]
            below = dict(row["buckets"])[threshold]
            points.append((row["target"], below / total if total else float("nan")))
        m4[n] = points

    repeats = {}
    for r, item in series.items():
        repeats[r] = {
            "x": {n: item["best"][n]["achieved"] for n in item["best"]},
            "std": {n: item["best"][n]["std"] for n in item["best"]},
            "best_step": {n: item["best"][n]["step"] for n in item["best"]},
            "fit": {k: v for k, v in item["fit"].items() if k != "rows"},
        }
    median_x = {n: median([repeats[r]["x"][n] for r in repeats]) for n in (1, 2, 3, 4)}
    median_fit = fit_usl([(n, median_x[n]) for n in (2, 3, 4)], median_x[1])

    step11_row = best[4]
    usage = usage_for_window("n4_r%d" % MAIN, step11_row["target"] and data[4].run["steps"][step11_row["step"]]["window_start_s"], data[4].run["steps"][step11_row["step"]]["window_end_s"])

    out = {
        "generator_limit": limit,
        "x": {n: best[n]["achieved"] for n in best},
        "best_step": {n: best[n]["step"] for n in best},
        "fit": {k: v for k, v in fit.items() if k != "rows"},
        "fit_rows": fit["rows"],
        "threshold_ms": threshold,
        "m4": m4,
        "repeats": repeats,
        "median_x": median_x,
        "median_fit": {k: v for k, v in median_fit.items() if k != "rows"},
        "median_fit_rows": median_fit["rows"],
        "usage_x4": usage,
        "analysis": {n: [{k: v for k, v in r.items() if k != "buckets"} for r in rows] for n, rows in analysis.items()},
    }
    with open(os.path.join(RESULTS, "analysis.json"), "w", encoding="utf-8") as handle:
        json.dump(out, handle, ensure_ascii=False, indent=1, default=str)

    for n in (1, 4):
        plot_run(data[n], analysis[n], os.path.join(IMG, f"run_n{n}.png"))

    fig, ax = plt.subplots(figsize=(8, 5))
    ns = [1, 2, 3, 4]
    ax.errorbar(ns, [best[n]["achieved"] for n in ns], yerr=[best[n]["std"] for n in ns], fmt="o", capsize=4, label="виміряна X(N), основна серія")
    grid = [1 + i * 0.05 for i in range(0, 121)]
    ax.plot(grid, [usl(g, x1, fit["sigma"], fit["kappa"]) for g in grid], label=f"закон: σ={fit['sigma']:.3f}, κ={fit['kappa']:.3f}")
    ax.plot(grid, [x1 * g for g in grid], linestyle="--", label="лінійна λN")
    ax.set_xlabel("N, екземплярів")
    ax.set_ylabel("X(N), req/s")
    ax.set_xticks(ns)
    ax.legend()
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(os.path.join(IMG, "usl.png"), dpi=130)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(8, 5))
    for n in (1, 4):
        ax.plot([p[0] for p in m4[n]], [p[1] * 100 for p in m4[n]], marker="o", label=f"{n} екз.")
    ax.set_xlabel("задана інтенсивність, req/s")
    ax.set_ylabel(f"частка запитів ≤ {threshold} мс, %")
    ax.legend()
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(os.path.join(IMG, "m4.png"), dpi=130)
    plt.close(fig)

    print(json.dumps({k: out[k] for k in ("generator_limit", "x", "best_step", "fit", "threshold_ms", "m4", "repeats", "median_x", "median_fit", "usage_x4")}, ensure_ascii=False, indent=1, default=str))


if __name__ == "__main__":
    main()
