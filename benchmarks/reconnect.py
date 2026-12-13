"""How long a page is unreachable when ``reaction dev`` restarts after a save.

    uv run python benchmarks/reconnect.py

Starts ``reaction dev`` on a small project, connects a page, edits the app file, and
times how long until the old connection closes and a new page is served. A browser
adds its own reconnect delay (client.js: 250 ms doubling, with jitter) on top.
"""

import asyncio
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import websockets

PORT = 8792
URL = f"ws://127.0.0.1:{PORT}/_pyreaction/ws?p=/"
APP = "from reaction import component, html\n\n@component\ndef App():\n    return html.p('hello')\n"
PROJECT = '[project]\nname = "reconnect"\nversion = "0"\n[tool.pyreaction]\napp = "app:App"\n'


async def once(app_file):
    ws = await websockets.connect(URL)
    await ws.recv()
    started = time.perf_counter()
    with app_file.open("a") as f:
        f.write("# edit\n")
    try:
        while True:
            await ws.recv()
    except websockets.ConnectionClosed:
        closed = time.perf_counter() - started
    while True:
        try:
            page = await websockets.connect(URL, open_timeout=1)
            await page.recv()
            await page.close()
            return closed, time.perf_counter() - started
        except (OSError, TimeoutError, websockets.WebSocketException):
            await asyncio.sleep(0.02)


def main():
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / "app.py").write_text(APP)
        (Path(folder) / "pyproject.toml").write_text(PROJECT)
        for run in range(3):
            server = subprocess.Popen(
                [sys.executable, "-m", "reaction.cli", "dev", "--port", str(PORT)], cwd=folder, stdout=subprocess.DEVNULL
            )
            try:
                time.sleep(4)
                closed, back = asyncio.run(once(Path(folder) / "app.py"))
                print(f"run {run + 1}: old page closed after {closed * 1000:4.0f} ms, new page served after {back * 1000:4.0f} ms")
            finally:
                server.terminate()
                server.wait()


if __name__ == "__main__":
    main()
