"""Where a render's time goes, and what a page costs to serve.

    uv run python benchmarks/bench.py

Covers: mounting and updating a 10,000-row table (component calls, reconciling,
encoding the ops), the first HTML and the snapshot a connecting browser gets, bytes
on the wire per interaction, many small components, debug-mode cost, memory per
open page, and how soon an urgent update goes out while a long transition renders.
``load.py`` (concurrent pages on a real server) and ``reconnect.py`` (``reaction
dev`` restarts) are separate, since they start processes.

The numbers decide whether any part is worth moving to Rust.
"""

import asyncio
import gc
import random
import time
import tracemalloc

from reaction import Root, VirtualList, component, html, memo, use_page_store, use_state, use_store
from reaction.core.hooks import IN_TRANSITION
from reaction.core.ssr import render_to_string
from reaction.server.app import _dumps  # what the server sends with: orjson when installed

ROWS = 10_000
setters = {}


@memo
def Row(i, label, selected):
    return html.tr(html.td(i), html.td(label), class_name="selected" if selected else None)


@component
def Table():
    rows, set_rows = use_state([(i, f"row {i}") for i in range(ROWS)])
    selected, set_selected = use_state(-1)
    setters.update(rows=set_rows, selected=set_selected)
    return html.table(html.tbody([Row(i, label, i == selected, key=i) for i, label in rows]))


@memo
def StoreRow(i, label, selection):
    selected = use_store(selection, lambda s: s == i)  # re-renders only when this row's answer changes
    return html.tr(html.td(i), html.td(label), class_name="selected" if selected else None)


@component
def StoreTable():
    rows, _ = use_state([(i, f"row {i}") for i in range(ROWS)])
    selection = use_page_store(-1)
    setters["selection"] = selection
    return html.table(html.tbody([StoreRow(i, label, selection, key=i) for i, label in rows]))


COUNTERS = 2_000
counters = {}


@component
def Counter(i):
    n, set_n = use_state(0)
    counters[i] = set_n
    return html.li(f"{i}: {n}")


@component
def Counters():
    return html.ul([Counter(i, key=i) for i in range(COUNTERS)])


@component
def PageRow(i):
    v, set_v = use_state(0)
    return html.li(f"row {i}: {v}", html.button("+", on_click=lambda: set_v(v + 1)))


@component
def Page(rows):
    n, set_n = use_state(0)
    return html.div(html.button("go", on_click=lambda: set_n(n + 1)), html.p(f"n={n}"),
                    html.ul(*[PageRow(i, key=i) for i in range(rows)]))


def kib(n):
    return f"{n / 1024:,.1f} KiB"


def memory_per_page(rows, pages=100):
    return asyncio.run(_memory_per_page(rows, pages))


async def _memory_per_page(rows, pages):
    gc.collect()
    tracemalloc.start()
    before = tracemalloc.get_traced_memory()[0]
    roots = []
    for _ in range(pages):
        root = Root(Page(rows))
        root.attach(lambda message: None)
        roots.append(root)
    gc.collect()
    used = tracemalloc.get_traced_memory()[0] - before
    for root in roots:
        root.close()
    tracemalloc.stop()
    return used / pages


BIG = 20_000
header = {}


@component
def Header():
    n, set_n = use_state(0)
    header["set"] = set_n
    return html.h1(f"updates: {n}")


@component
def Mixed():
    """An urgent part (the header) beside a list of many small components."""
    return html.div(Header(), html.ul([Counter(i, key=i) for i in range(BIG)]))


@component
def VirtualTable():
    """The same 10,000 rows, through VirtualList: only those in view render."""
    rows, set_rows = use_state([(i, f"row {i}") for i in range(ROWS)])
    selected, set_selected = use_state(-1)
    setters.update(rows=set_rows, selected=set_selected)
    return VirtualList(rows, lambda row, i: Row(row[0], row[1], row[0] == selected), row_height=24, height=600,
                       key=lambda row: row[0])


def shuffle_rows():
    setters["rows"](lambda rows: random.sample(rows, len(rows)))


def bump_all():
    for i in range(BIG):
        counters[i](lambda v: v + 1)


async def urgent_latency(draft, make, transition, urgent):
    """Seconds from an urgent update arriving (2 ms into a long transition) to its
    message going out, to everything being sent, and how many drafts were aborted."""
    root = Root(make())
    arrivals = []
    root.attach(lambda message: arrivals.append((time.perf_counter(), message)))
    await root.settle()
    arrivals.clear()
    # A draft follows a long transition pass that rendered many components.
    root._last_low, root._last_low_count = (1.0, 99) if draft else (0.0, 0)
    fired = []
    token = IN_TRANSITION.set(True)
    transition()
    IN_TRANSITION.reset(token)
    start = time.perf_counter()  # the transition is queued: its render starts now

    def fire():
        fired.append(time.perf_counter())
        urgent()

    asyncio.get_running_loop().call_later(0.002, fire)
    await root.settle()  # may finish in one step: the timer has not run yet
    while not fired:
        await asyncio.sleep(0.001)
    await root.settle()
    after = [t for t, message in arrivals if t >= fired[0] and message["ops"]]
    reached = (after[0] if after else arrivals[-1][0]) - (start + 0.002)
    done = arrivals[-1][0] - start
    aborts = root.draft_aborts
    root.close()
    return reached, done, aborts


def timed(label, fn, repeat=5):
    best = float("inf")
    out = None
    for _ in range(repeat):
        start = time.perf_counter()
        out = fn()
        best = min(best, time.perf_counter() - start)
    print(f"{label:<40} {best * 1000:8.1f} ms")
    return out


def main():
    root = timed(f"mount {ROWS} rows", lambda: Root(Table()), repeat=3)
    ops = root.ops
    encoder = "orjson" if "orjson" in _dumps.__code__.co_names else "json"
    timed(f"encode {len(ops)} mount ops ({encoder})", lambda: _dumps({"ops": ops}))
    root.ops = []
    sent = []
    root._sink = sent.append  # stands in for the WebSocket

    wire = [0]

    def update(make):
        def run():
            sent.clear()
            make()
            root.flush()
            wire[0] = sum(len(_dumps(m)) for m in sent)
            return sum(len(m["ops"]) for m in sent)

        return run

    def report(n):
        print(f"{'':<40} {n} ops, {wire[0]:,} B on the wire")

    n = timed("select one row (memo skips the rest)", update(lambda: setters["selected"](random.randrange(ROWS))))
    report(n)

    def every_tenth():
        setters["rows"](lambda rows: [(i, label + " !") if i % 10 == 0 else (i, label) for i, label in rows])

    n = timed("relabel every 10th row", update(every_tenth))
    report(n)

    def swap():
        def f(rows):
            rows = list(rows)
            rows[1], rows[-2] = rows[-2], rows[1]
            return rows

        setters["rows"](f)

    n = timed("swap two rows", update(swap))
    report(n)

    fresh = iter(range(ROWS, ROWS * 10))
    n = timed("insert a row at the top", update(lambda: setters["rows"](lambda r: [(i := next(fresh), f"row {i}"), *r])))
    report(n)
    n = timed("remove the first row", update(lambda: setters["rows"](lambda r: r[1:])))
    report(n)

    timed("shuffle all rows", update(lambda: setters["rows"](lambda r: random.sample(r, len(r)))), repeat=3)

    root = Root(StoreTable())
    root.ops = []
    root._sink = sent.append
    n = timed("select one row (rows read a page store)", update(lambda: setters["selection"].set(random.randrange(ROWS))))
    report(n)


def more():
    print()
    print("-- first load")
    timed(f"first HTML, {ROWS} rows", lambda: render_to_string(Table()), repeat=3)
    html_size = len(render_to_string(Table()))
    print(f"{'':<40} {kib(html_size)} of HTML")
    root = Root(Table())
    timed(f"snapshot for a connecting browser", lambda: root.snapshot())
    print(f"{'':<40} {kib(len(_dumps({'ops': root.snapshot()})))} encoded")
    timed(f"mount {ROWS} rows in debug mode", lambda: Root(Table(), debug=True), repeat=3)

    print()
    print("-- many small components")
    timed(f"mount {COUNTERS} stateful components", lambda: Root(Counters()), repeat=3)
    root = Root(Counters())  # after the timed mounts: the setters belong to the last tree made
    root.ops = []
    sent = []
    root._sink = sent.append

    def bump(indexes):
        def run():
            sent.clear()
            for i in indexes:
                counters[i](lambda v: v + 1)
            root.flush()
            return sum(len(m["ops"]) for m in sent)

        return run

    n = timed("update 1 of them", bump([7]))
    print(f"{'':<40} {n} ops")
    n = timed(f"update all {COUNTERS}", bump(range(COUNTERS)), repeat=3)
    print(f"{'':<40} {n} ops")

    print()
    print("-- memory per open page (tracemalloc)")
    for rows in (10, 100, 1000):
        print(f"{rows:>5} rows {'':<31} {kib(memory_per_page(rows))}")

    print()
    print("-- an urgent update arriving 2 ms into a long transition")
    shapes = (
        ("one component, 10,000 rows", Table, shuffle_rows, lambda: setters["selected"](5)),
        (f"{BIG:,} small components", Mixed, bump_all, lambda: header["set"](1)),
        ("10,000 rows in a VirtualList", VirtualTable, shuffle_rows, lambda: setters["selected"](5)),
    )
    for name, make, transition, urgent in shapes:
        for draft in (False, True):
            runs = [asyncio.run(urgent_latency(draft, make, transition, urgent)) for _ in range(5)]
            reached, total, aborts = min(runs)
            how = "draft" if draft else "one go"
            print(f"{name + ', ' + how:<40} urgent out after {reached * 1000:6.1f} ms, all sent after {total * 1000:6.1f} ms ({aborts} aborted)")


if __name__ == "__main__":
    main()
    more()
