"""On a live page, Suspense content is not revealed sooner than suspense_throttle
after a fallback appeared (React's 300 ms), so sections loading close together
show at once rather than one by one."""
import asyncio
import time

from reaction import Root, Suspense, component, html, use_data, use_state

setters = {}


def slow(delay, text):
    @component
    def Slow():
        async def load():
            await asyncio.sleep(delay)
            return text

        return html.p(use_data(load))

    return Slow


A, B = slow(0.05, "a"), slow(0.15, "b")


@component
def App():
    on, set_on = use_state(False)
    setters["on"] = set_on
    if not on:
        return html.div("off")
    return html.div(Suspense(A(), fallback=html.i("..a")), Suspense(B(), fallback=html.i("..b")))


def reveal_times(throttle):
    async def main():
        root = Root(App(), suspense_throttle=throttle)
        times = {}
        start = time.monotonic()

        def sink(message):
            # A boundary is revealed when its content's box loses "hidden"; the
            # content itself goes into that hidden box as soon as it loads.
            for op in message["ops"]:
                if op[0] == "p" and op[2] == "hidden" and op[3] is None:
                    times.setdefault(op[1], time.monotonic() - start)

        root.attach(sink)
        await root.settle()
        start = time.monotonic()
        setters["on"](True)
        await root.settle()
        root.close()
        return times

    return asyncio.run(main())


def test_close_sections_are_revealed_together_after_the_throttle():
    times = reveal_times(0.3)
    first, second = sorted(times.values())
    assert first >= 0.28, times  # "a" loaded at 0.05 s, held to the throttle
    assert second - first < 0.05, times


def test_no_throttle_reveals_each_as_it_loads():
    times = reveal_times(0)
    first, second = sorted(times.values())
    assert first < 0.12 and second - first > 0.07, times
