"""Activity as React's: hidden content keeps its state, its effects are cleaned up
while hidden and set up again when shown, it is not in the server's HTML, and its
updates render after the ones on screen."""
import asyncio

from reaction import Activity, Root, component, html, render_to_string, use_effect, use_state
from reaction.testing import render


def tab(log, name="tab"):
    @component
    def Tab():
        n, set_n = use_state(0)

        def effect():
            log.append(f"{name} setup")
            return lambda: log.append(f"{name} cleanup")

        use_effect(effect, [])
        return html.p(f"{name} {n}", class_name=name, on_click=lambda: set_n(n + 1))

    return Tab


def app(content, start_open=True):
    @component
    def App():
        open_, set_open = use_state(start_open)
        return html.div(
            html.button("toggle", on_click=lambda: set_open(not open_)),
            Activity(content(), mode="visible" if open_ else "hidden"),
        )

    return App


def test_hiding_cleans_up_effects_and_showing_sets_them_up_with_state_kept():
    log = []
    with render(app(tab(log))()) as page:
        assert log == ["tab setup"]
        page.click("p")
        page.click("button")  # hide
        assert log == ["tab setup", "tab cleanup"]
        assert "tab 1" in page.html()
        page.click("button")  # show
        assert log == ["tab setup", "tab cleanup", "tab setup"]
        assert page.find("p").text == "tab 1", "state survived hiding"


def test_hidden_at_first_is_left_out_of_the_html_and_rendered_once_live():
    log = []
    App = app(tab(log), start_open=False)
    assert "tab" not in render_to_string(App())
    with render(App()) as page:
        assert page.find("p").text == "tab 0", "rendered once live, ready to show"
        assert log == [], "no effects while hidden"
        page.click("button")
        assert log == ["tab setup"]


def test_a_nested_hidden_activity_stays_disconnected_when_its_parent_shows():
    log = []
    Inner = tab(log, "inner")

    @component
    def Both():
        return Activity(Inner(), mode="hidden")

    with render(app(Both)()) as page:
        assert log == []
        page.click("button")
        page.click("button")
        assert log == []


def test_updates_inside_a_hidden_activity_go_out_after_the_visible_ones():
    setters = {}

    @component
    def Hidden():
        n, set_n = use_state(0)
        setters["hidden"] = set_n
        return html.p(f"hidden {n}")

    @component
    def App():
        n, set_n = use_state(0)
        setters["shown"] = set_n
        return html.div(html.b(f"shown {n}"), Activity(Hidden(), mode="hidden"))

    async def main():
        root = Root(App())
        sent = []
        root.attach(sent.append)
        await root.settle()
        sent.clear()
        setters["hidden"](1)
        setters["shown"](1)
        await root.settle()
        text = [str(m["ops"]) for m in sent]
        shown = next(i for i, t in enumerate(text) if "shown 1" in t)
        hidden = next(i for i, t in enumerate(text) if "hidden 1" in t)
        assert shown < hidden
        root.close()

    asyncio.run(main())
