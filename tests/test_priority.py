"""Updates from a transition render after urgent ones made at the same time, so the
urgent part of the page reaches the browser first (React's transition lane)."""
import asyncio

from reaction.core.hooks import IN_TRANSITION
from reaction import Root, component, html, start_transition, use_deferred_value, use_state

setters = {}


@component
def App():
    text, set_text = use_state("")
    results, set_results = use_state("")
    setters.update(text=set_text, results=set_results)

    async def search():
        set_results("found a")

    def handler():
        set_text("a")  # urgent
        start_transition(search)

    return html.div(html.input(value=text), html.p(results), html.button("go", on_click=handler))


def test_transition_updates_go_out_after_urgent_ones():
    async def main():
        root = Root(App())
        sent = []
        root.attach(sent.append)
        await root.settle()
        sent.clear()

        button = next(i for i, h in root.hosts.items() if h.type == "button")
        root.dispatch(1, button, "click", {})
        await root.settle()
        ops = [op for m in sent for op in m["ops"]]
        texts = [str(op) for op in ops]
        urgent = next(i for i, t in enumerate(texts) if "'value', 'a'" in t)
        low = next(i for i, t in enumerate(texts) if "found a" in t)
        assert urgent < low
        root.close()

    asyncio.run(main())


@component
def Search():
    q, set_q = use_state("")
    shown = use_deferred_value(q)
    setters["q"] = set_q
    return html.div(html.input(value=q), html.p(f"results for {shown}"))


def test_a_deferred_value_catches_up_in_a_later_message():
    async def main():
        root = Root(Search())
        sent = []
        root.attach(sent.append)
        await root.settle()
        sent.clear()
        setters["q"]("abc")
        await root.settle()
        first = [i for i, m in enumerate(sent) if "'value', 'abc'" in str(m["ops"])]
        later = [i for i, m in enumerate(sent) if "results for abc" in str(m["ops"])]
        assert first and later and first[0] < later[0]
        root.close()

    asyncio.run(main())


@component
def Counter():
    n, set_n = use_state(1)

    def handler():
        token = IN_TRANSITION.set(True)  # what start_transition does for the code it runs
        try:
            set_n(lambda v: v + 10)  # transition: waits
        finally:
            IN_TRANSITION.reset(token)
        set_n(lambda v: v * 2)  # urgent: renders first, without the transition's +10

    return html.div(html.p(f"n={n}"), html.button("go", on_click=handler))


def test_an_urgent_render_skips_a_pending_transition_update_then_replays_it():
    async def main():
        root = Root(Counter())
        sent = []
        root.attach(sent.append)
        await root.settle()
        sent.clear()
        button = next(i for i, h in root.hosts.items() if h.type == "button")
        root.dispatch(1, button, "click", {})
        await root.settle()
        texts = [str(m["ops"]) for m in sent if m["ops"]]
        assert "n=2" in texts[0]  # urgent alone
        assert "n=22" in texts[-1]  # (1 + 10) * 2: the transition's update, replayed in order
        assert "n=12" not in "".join(texts)
        root.close()

    asyncio.run(main())
