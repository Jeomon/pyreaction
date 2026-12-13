"""In a real browser: appended text, custom elements' properties and events, an
unmanaged element another script fills, and window.pyreaction."""
import pytest

from reaction import component, html, use_state
from reaction.testing import serve

from .test_browser import open_page

pytestmark = pytest.mark.browser

# A custom element as Lit or Shoelace would write it: data as properties, its own events.
DEFINE = """
customElements.define("x-pick", class extends HTMLElement {
  set items(v) { this._items = v; this.textContent = v.join(","); }
  get items() { return this._items; }
  connectedCallback() {
    this.addEventListener("click", () =>
      this.dispatchEvent(new CustomEvent("x-picked", { detail: { first: this._items[0] }, bubbles: true })));
  }
});
"""


def test_streamed_text_is_appended(page):
    setters = {}

    @component
    def App():
        text, set_text = use_state("start of a reply that is long enough to append to")
        setters["text"] = set_text
        return html.p(text, id="reply", on_click=lambda: set_text(lambda t: t + " more"))

    with serve(App) as server:
        open_page(page, server)
        for _ in range(3):
            page.click("#reply")
        page.wait_for_function("document.querySelector('#reply').textContent.endsWith('more more more')")
        assert page.text_content("#reply") == "start of a reply that is long enough to append to more more more"


def test_custom_element_gets_properties_and_its_events_detail(page):
    got = []

    @component
    def App():
        items, set_items = use_state(["a", "b"])
        return html.div(
            html.x_pick(items=items, on_x_picked=lambda e: got.append(e.detail)),
            html.button("swap", id="swap", on_click=lambda: set_items(["z"])),
        )

    page.add_init_script(DEFINE)
    with serve(App) as server:
        open_page(page, server)
        page.wait_for_function("document.querySelector('x-pick').textContent === 'a,b'")
        assert not page.evaluate("document.querySelector('x-pick').hasAttribute('items')")
        page.click("x-pick")
        page.wait_for_function("1")
        page.click("#swap")
        page.wait_for_function("document.querySelector('x-pick').textContent === 'z'")
        page.wait_for_timeout(100)
        assert got == [{"first": "a"}]


def test_unmanaged_element_keeps_what_another_script_put_in_it(page):
    got = []

    @component
    def App():
        n, set_n = use_state(0)
        return html.div(
            html.div(id="widget", unmanaged=True, on_ready=lambda e: got.append(e.detail)),
            html.button(f"n={n}", id="inc", on_click=lambda: set_n(n + 1)),
        )

    with serve(App) as server:
        open_page(page, server)
        page.evaluate("""() => {
          const w = document.querySelector('#widget');
          w.innerHTML = '<span id="theirs">from another library</span>';
          pyreaction.emit(w, 'ready', {ok: true});
        }""")
        page.click("#inc")
        page.click("#inc")
        page.wait_for_function("document.querySelector('#inc').textContent === 'n=2'")
        assert page.text_content("#theirs") == "from another library"
        assert page.evaluate("pyreaction.url('/app.js')") == "/static/app.js"
        page.wait_for_timeout(100)
        assert got == [{"ok": True}]


def test_a_fragment_ref_focuses_and_measures_its_elements(page):
    from reaction import fragment, use_ref

    got = {}

    @component
    def App():
        group = use_ref()

        async def first():
            got["focused"] = await group.current.focus()

        async def last():
            await group.current.focus_last()

        async def measure():
            got["rects"] = await group.current.get_client_rects()

        return html.div(
            fragment(html.p("label"), html.input(id="a"), html.input(id="b"), ref=group),
            html.button("first", id="first", on_click=first),
            html.button("last", id="last", on_click=last),
            html.button("measure", id="measure", on_click=measure),
        )

    with serve(App) as server:
        open_page(page, server)
        page.click("#first")
        page.wait_for_function("document.activeElement && document.activeElement.id === 'a'")
        page.click("#last")
        page.wait_for_function("document.activeElement && document.activeElement.id === 'b'")
        page.click("#measure")
        page.wait_for_function("1")
        page.wait_for_timeout(200)
        assert got["focused"] is True
        assert len(got["rects"]) == 3 and all(r["width"] > 0 for r in got["rects"])


def test_the_inspector_shows_the_component_tree_in_debug_mode(page):
    @component
    def Counter():
        n, set_n = use_state(0)
        return html.button(f"n={n}", id="inc", on_click=lambda: set_n(n + 1))

    @component
    def App():
        return html.main(Counter())

    with serve(App, debug=True) as server:
        open_page(page, server)
        assert page.evaluate("pyreaction.inspect()") is True
        page.wait_for_selector("#pyreaction-inspector summary")
        text = page.text_content("#pyreaction-inspector")
        assert "App" in text and "Counter" in text and "0" in text
        page.click("#inc")
        page.wait_for_function("document.querySelector('#pyreaction-inspector').textContent.includes('1')")
        page.keyboard.press("Alt+Shift+KeyI")
        page.wait_for_selector("#pyreaction-inspector", state="detached")

    with serve(App) as server:  # not debug: no inspector, nothing sent
        open_page(page, server)
        assert page.evaluate("pyreaction.inspect()") is False
