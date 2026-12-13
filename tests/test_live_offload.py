"""A live page whose renders are slow renders them in a worker thread, so the event
loop (every other page on it) keeps running meanwhile."""
import asyncio
import time

from reaction import Root, component, html, use_state

setters = {}


@component
def Big():
    n, set_n = use_state(0)
    setters["n"] = set_n
    return html.ul([html.li(f"{n} row {i}", key=i) for i in range(80_000)])


def test_a_slow_live_render_leaves_the_event_loop():
    async def main():
        root = Root(Big())
        sent = []
        root.attach(sent.append)
        setters["n"](1)
        await root.settle()  # first update: measured on the loop
        assert root._last_render >= 0.005, "the page must count as slow for this test"
        sent.clear()
        gaps = []
        stop = False

        async def ticker():
            last = time.perf_counter()
            while not stop:
                await asyncio.sleep(0.001)
                now = time.perf_counter()
                gaps.append(now - last)
                last = now

        tick = asyncio.create_task(ticker())
        await asyncio.sleep(0.01)
        setters["n"](2)
        await root.settle()
        stop = True
        await tick
        assert any("2 row 0" in str(op) for m in sent for op in m["ops"])
        
        # The GIL hands the loop the interpreter every few ms, so its longest stall is a
        # fraction of the render, not all of it as when the render ran on the loop.
        assert max(gaps) < root._last_render * 0.5, (max(gaps), root._last_render)
        root.close()

    asyncio.run(main())
