"""A long transition render runs as a draft: in slices, held back from the browser,
and thrown away if an event arrives, then rendered again."""
import asyncio

import reaction.core.vdom as vdom
from reaction import Root, component, html, use_effect, use_state
from reaction.core.hooks import IN_TRANSITION

setters: dict = {}
mounts: list = []


@component
def Row(i: int):
    v, set_v = use_state(0)
    setters[i] = set_v
    use_effect(lambda: mounts.append(i), [])
    return html.li(f"row{i}={v}")


@component
def App():
    n, set_n = use_state(0)
    setters["n"] = set_n
    return html.div(html.button("go", on_click=lambda: set_n(lambda x: x + 1)), html.p(f"n={n}"),
                    html.ul(*[Row(i, key=i) for i in range(5)]))


def transition(fn):
    token = IN_TRANSITION.set(True)
    try:
        fn()
    finally:
        IN_TRANSITION.reset(token)


async def start(monkeypatch):
    monkeypatch.setattr(vdom, "DRAFT_SLICE", 0.0)
    root = Root(App())
    sent: list = []
    root.attach(sent.append)
    await root.settle()
    sent.clear()
    root._last_low, root._last_low_count = 1.0, 99  # the last transition pass was long: render the next as a draft
    return root, sent


def texts(sent):
    return "".join(str(m["ops"]) for m in sent)


def test_a_draft_commits_in_one_message(monkeypatch):
    async def main():
        root, sent = await start(monkeypatch)
        transition(lambda: [setters[i](i + 10) for i in range(5)])
        await root.settle()
        assert root.draft_aborts == 0
        assert len([m for m in sent if m["ops"]]) == 1  # nothing partial reached the browser
        assert all(f"row{i}={i + 10}" in texts(sent) for i in range(5))
        root.close()

    asyncio.run(main())


def test_an_event_discards_the_draft_and_it_renders_again(monkeypatch):
    async def main():
        root, sent = await start(monkeypatch)
        transition(lambda: [setters[i](i + 10) for i in range(5)])
        for _ in range(100):
            await asyncio.sleep(0)
            if root._draft is not None and root._draft.saved:
                break
        assert root._draft is not None
        button = next(i for i, h in root.hosts.items() if h.type == "button")
        root.dispatch(1, button, "click", {})
        await root.settle()
        assert root.draft_aborts == 1
        ops = [str(m["ops"]) for m in sent if m["ops"]]
        assert "n=1" in ops[0] and "row" not in ops[0]  # the urgent update went out alone
        assert all(f"row{i}={i + 10}" in ops[-1] for i in range(5))  # the transition, rendered again
        # The tree is whole: later updates still reach the right nodes.
        sent.clear()
        setters[2](99)
        await root.settle()
        assert "row2=99" in texts(sent)
        root.close()

    asyncio.run(main())


@component
def List():
    n, set_n = use_state(3)
    setters["count"] = set_n
    return html.div(html.button("go", on_click=lambda: setters["n"](lambda x: x + 1)),
                    html.ul(*[Row(i, key=i) for i in range(n)]))


@component
def Outer():
    n, set_n = use_state(0)
    setters["n"] = set_n
    return html.div(html.p(f"n={n}"), List())


def test_a_draft_that_mounts_and_unmounts_rolls_back_cleanly(monkeypatch):
    async def main():
        monkeypatch.setattr(vdom, "DRAFT_SLICE", 0.0)
        mounts.clear()
        root = Root(Outer())
        sent: list = []
        root.attach(sent.append)
        await root.settle()
        sent.clear()
        mounts.clear()
        root._last_low, root._last_low_count = 1.0, 99
        before = sorted(root.hosts)
        transition(lambda: (setters["count"](6), [setters[i](100 + i) for i in range(3)]))  # mounts three rows; three more renders follow
        for _ in range(100):
            await asyncio.sleep(0)
            if root._draft is not None and root._draft.components:
                break
        assert root._draft is not None and root._draft.components
        root.dispatch(1, next(i for i, h in root.hosts.items() if h.type == "button"), "click", {})
        await root.settle()
        assert root.draft_aborts >= 1
        assert sorted(mounts) == [3, 4, 5]  # effects of discarded mounts never ran twice
        assert len(root.hosts) == len(before) + 3  # three new rows, one li each; nothing leaked
        # shrinking in a draft, interrupted, then committed
        root._last_low, root._last_low_count = 1.0, 99
        sent.clear()
        transition(lambda: setters["count"](1))
        await root.settle()
        assert len([h for h in root.hosts.values() if h.type == "li"]) == 1
        root.close()

    asyncio.run(main())


def test_a_pass_of_one_big_component_does_not_start_a_draft(monkeypatch):
    async def main():
        root, sent = await start(monkeypatch)
        root._last_low, root._last_low_count = 1.0, 1  # long, but it was one component
        seen = []
        transition(lambda: [setters[i](i + 10) for i in range(5)])
        for _ in range(50):
            await asyncio.sleep(0)
            seen.append(root._draft)
        await root.settle()
        assert not any(seen) and root.draft_aborts == 0
        assert all(f"row{i}={i + 10}" in texts(sent) for i in range(5))
        root.close()

    asyncio.run(main())
