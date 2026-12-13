"""Concurrent pages on a real server: memory per page, clicks per second, and how
long a click takes to come back, as the number of open pages grows.

    uv run python benchmarks/load.py 100 500 1000

Starts a server of its own and opens that many WebSocket pages (100 rows each),
each clicking about once a second. Client and server share this machine, so the
latency is the server's processing time with no network in it.
"""

import asyncio
import json
import random
import resource
import statistics
import subprocess
import sys
import tempfile
import textwrap
import time
from pathlib import Path

import websockets

PORT = 8791
APP = textwrap.dedent(
    """
    import uvicorn
    from reaction import component, html, use_state
    from reaction.server.app import create_app

    @component
    def Row(i):
        v, set_v = use_state(0)
        return html.li(f"row {i}: {v}", html.button("+", on_click=lambda: set_v(v + 1)))

    @component
    def App():
        n, set_n = use_state(0)
        return html.div(html.button("go", on_click=lambda: set_n(n + 1)), html.p(f"n={n}"),
                        html.ul(*[Row(i, key=i) for i in range(100)]))

    uvicorn.run(create_app(App, compress=False), host="127.0.0.1", port=%d, log_level="warning")
    """
) % PORT


def ps(pid, field):
    return subprocess.check_output(["ps", "-o", f"{field}=", "-p", str(pid)]).decode().strip()


def rss_mib(pid):
    return int(ps(pid, "rss")) / 1024


def cpu_seconds(pid):
    seconds = 0.0
    for part in ps(pid, "time").split(":"):
        seconds = seconds * 60 + float(part)
    return seconds


async def client(latencies, sizes, stop, ready):
    async with websockets.connect(f"ws://127.0.0.1:{PORT}/_pyreaction/ws?p=/", max_size=None) as ws:
        init = json.loads(await ws.recv())
        buttons = [op[1] for op in init["ops"] if op[0] == "c" and op[2] == "button"]
        ready.append(1)
        await asyncio.sleep(random.random())
        seq = 0
        while not stop.is_set():
            seq += 1
            started = time.perf_counter()
            await ws.send(json.dumps([seq, random.choice(buttons), "click", {}]))
            while True:
                raw = await ws.recv()
                if json.loads(raw).get("ack", 0) >= seq:
                    latencies.append(time.perf_counter() - started)
                    sizes.append(len(raw))
                    break
            await asyncio.sleep(0.8 + random.random() * 0.4)


async def run(pages, seconds, pid):
    latencies, sizes, stop, ready = [], [], asyncio.Event(), []
    before = rss_mib(pid)
    tasks = [asyncio.create_task(client(latencies, sizes, stop, ready)) for _ in range(pages)]
    waited = time.time()
    while len(ready) < pages and time.time() - waited < 60:
        await asyncio.sleep(0.2)
    held = rss_mib(pid)
    cpu0, wall0 = cpu_seconds(pid), time.time()
    await asyncio.sleep(seconds)
    stop.set()
    cpu1, wall1 = cpu_seconds(pid), time.time()
    await asyncio.gather(*tasks, return_exceptions=True)
    latencies.sort()

    def at(p):
        return latencies[min(len(latencies) - 1, int(len(latencies) * p))] * 1000

    print(
        f"{pages:5d} pages: {(held - before) / max(len(ready), 1) * 1024:6.0f} KiB/page (process memory) | "
        f"{len(latencies) / seconds:5.0f} clicks/s | latency p50 {at(.5):5.1f} ms, p95 {at(.95):5.1f} ms, "
        f"p99 {at(.99):5.1f} ms | server cpu {(cpu1 - cpu0) / (wall1 - wall0) * 100:4.0f}% | "
        f"reply {statistics.median(sizes):.0f} B"
    )


def main():
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (min(hard, 20_000), hard))  # a socket per page
    sizes = [int(n) for n in sys.argv[1:]] or [100, 500]
    with tempfile.TemporaryDirectory() as folder:
        script = Path(folder) / "serve.py"
        script.write_text(APP)
        server = subprocess.Popen([sys.executable, str(script)])
        try:
            time.sleep(3)
            for pages in sizes:  # memory per page is clearest on the first, smallest run
                asyncio.run(run(pages, 15, server.pid))
        finally:
            server.terminate()
            server.wait()


if __name__ == "__main__":
    main()
