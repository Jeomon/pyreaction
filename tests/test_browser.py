"""Tests in a real browser (Chrome through Playwright): what the fake browser cannot run."""

import asyncio
import time
from pathlib import Path

import pytest

from reaction import Suspense, component, event, html, js, js_component, portal, use_data, use_state
from reaction.testing import serve

pytestmark = pytest.mark.browser

STATIC = Path(__file__).resolve().parent.parent / "examples" / "static"


def open_page(page, server, path="/"):
    page.goto(server.url + path)
    page.wait_for_selector(server.READY)


def test_counter_hydrates_and_counts(page):
    @component
    def Counter():
        n, set_n = use_state(0)
        return html.button(f"clicked {n}", on_click=lambda: set_n(n + 1))

    with serve(Counter) as server:
        open_page(page, server)
        assert page.get_attribute("#pyreaction-root", "data-hydration") == "adopted"
        for _ in range(3):
            page.click("button")
        page.wait_for_function("document.querySelector('button').textContent === 'clicked 3'")


def test_js_handler_runs_in_the_browser_without_a_round_trip(page):
    sent = []

    @component
    def App():
        return html.div(
            html.input(id="box", value="select me", on_click=js("element.select()")),
            html.button("count", id="count", on_click=js("element.textContent = 'clicked in JS'")),
            html.p("server", id="server", on_click=lambda: sent.append(1)),
        )

    with serve(App) as server:
        open_page(page, server)
        page.click("#box")
        assert page.evaluate("[box.selectionStart, box.selectionEnd]") == [0, 9]
        page.click("#count")
        assert page.text_content("#count") == "clicked in JS"
        page.click("#server")
        page.wait_for_timeout(200)
        assert sent == [1], "only the Python handler reached the server"


def test_js_component_module_mounts_updates_and_emits(page):
    Bars = js_component("/static/bars.js", "mount")

    @component
    def App():
        values, set_values = use_state([3, 7])
        picked, set_picked = use_state(None)
        return html.main(
            html.button("more", id="more", on_click=lambda: set_values(values + [5])),
            Bars(values=values, color="teal", on_pick=lambda e: set_picked(e.value), fallback=html.p("loading")),
            html.p(f"picked {picked}", id="picked"),
        )

    with serve(App, static_dir=STATIC) as server:
        open_page(page, server)
        page.wait_for_selector("main button[title]")
        assert page.eval_on_selector_all("main button[title]", "els => els.map(e => e.title)") == ["3", "7"]
        page.click("#more")
        page.wait_for_function("document.querySelectorAll('main button[title]').length === 3")
        page.click("main button[title='7']")
        page.wait_for_function("document.querySelector('#picked').textContent === 'picked 7'")


def test_streamed_suspense_content_is_swapped_in_then_adopted(page):
    @component
    def Slow():
        async def load():
            await asyncio.sleep(0.6)
            return "sales: 42"

        return html.p(use_data(load), id="sales")

    @component
    def App():
        n, set_n = use_state(0)
        return html.main(
            html.h1("Dashboard"),
            Suspense(Slow(), fallback=html.p("Loading sales...", id="fallback")),
            html.button(f"n={n}", id="inc", on_click=lambda: set_n(n + 1)),
        )

    with serve(App) as server:
        page.goto(server.url, wait_until="commit")
        page.wait_for_selector("#fallback", state="visible")  # the shell arrived before the data
        page.wait_for_selector("#sales")
        page.wait_for_selector(server.READY)
        assert page.text_content("#sales") == "sales: 42"
        assert page.get_attribute("#pyreaction-root", "data-hydration") == "adopted"
        assert not page.is_visible("#fallback")
        page.click("#inc")
        page.wait_for_function("document.querySelector('#inc').textContent === 'n=1'")


def test_typing_under_server_lag_loses_nothing(page):
    """Each keystroke goes to a handler that takes 150 ms and uppercases the text,
    so the server answers well behind the typing. The browser must ignore its stale
    answers, and the input must end with every character, uppercased."""
    seen = []

    @component
    def App():
        text, set_text = use_state("")

        def change(e):
            time.sleep(0.15)
            seen.append(e.value)
            set_text(e.value.upper())

        return html.div(html.input(id="box", value=text, on_change=change), html.p(text, id="echo"))

    with serve(App) as server:
        open_page(page, server)
        page.click("#box")
        page.keyboard.type("hello world", delay=30)  # faster than the server keeps up
        page.wait_for_function("document.querySelector('#echo').textContent === 'HELLO WORLD'", timeout=10000)
        assert page.input_value("#box") == "HELLO WORLD"
        assert len(seen) == 11, "every keystroke reached the server, in order"
        assert seen[-1].lower() == "hello world"


def test_enter_only_key_filter_in_a_real_browser(page):
    submitted = []

    @component
    def App():
        draft, set_draft = use_state("")
        return html.textarea(
            id="msg",
            value=draft,
            on_change=lambda e: set_draft(e.value),
            on_key_down=event(lambda: submitted.append(draft), keys=["Enter"], prevent_default=True),
        )

    with serve(App) as server:
        open_page(page, server)
        page.click("#msg")
        page.keyboard.type("hi there")
        page.wait_for_timeout(200)
        page.keyboard.press("Enter")
        page.wait_for_timeout(300)
        assert page.input_value("#msg") == "hi there", "Enter's default (a newline) was prevented"
        assert submitted == ["hi there"]


def test_portal_from_server_html_is_adopted_not_rebuilt(page):
    from reaction import portal

    @component
    def App():
        n, set_n = use_state(0)
        return html.main(
            html.aside(id="side"),
            portal(html.button(f"modal {n}", id="modal-btn", on_click=lambda: set_n(n + 1))),
            portal(html.span("side note", id="note"), target="#side"),
        )

    with serve(App) as server:
        page.goto(server.url, wait_until="commit")
        page.wait_for_selector("#modal-btn")
        page.evaluate("window.__box = document.querySelector('#modal-btn').parentElement")
        assert page.evaluate("document.querySelector('#note').closest('#side') !== null"), "moved into its target"
        page.wait_for_selector(server.READY)
        assert page.get_attribute("#pyreaction-root", "data-hydration") == "adopted"
        assert page.evaluate("document.querySelector('#modal-btn').parentElement === window.__box"), "same nodes"
        assert page.evaluate("document.querySelectorAll('[data-pyreaction-portal]').length") == 2
        page.click("#modal-btn")
        page.wait_for_function("document.querySelector('#modal-btn').textContent === 'modal 1'")


def test_js_select_on_focus_by_click_and_by_tab(page):
    @component
    def App():
        return html.div(
            html.input(id="first", value="before"),
            html.input(id="box", value="select me", on_focus=js("element.select()")),
        )

    with serve(App) as server:
        open_page(page, server)
        page.mouse.click(5, 300)  # somewhere else, so the click below focuses the input
        page.click("#box")
        assert page.evaluate("[box.selectionStart, box.selectionEnd]") == [0, 9]
        page.click("#first")
        page.keyboard.press("Tab")
        assert page.evaluate("document.activeElement.id") == "box"
        assert page.evaluate("[box.selectionStart, box.selectionEnd]") == [0, 9]


def test_state_survives_a_dropped_connection(page):
    """Playwright's offline mode leaves open WebSockets alone, so the socket is
    routed through Playwright: cut it, refuse reconnects for a while, then allow."""
    import re

    @component
    def App():
        n, set_n = use_state(0)
        return html.div(html.button(f"n={n}", id="inc", on_click=lambda: set_n(n + 1)))

    net = {"offline": False, "open": []}

    def route(ws):
        if net["offline"]:
            ws.close()
            return
        net["open"].append((ws, ws.connect_to_server()))

    page.route_web_socket(re.compile(r".*/_pyreaction/ws.*"), route)
    with serve(App) as server:
        open_page(page, server)
        page.click("#inc")
        page.click("#inc")
        page.wait_for_function("document.querySelector('#inc').textContent === 'n=2'")
        net["offline"] = True
        for client_side, server_side in net["open"]:
            server_side.close()
            client_side.close()
        page.wait_for_selector("html[data-pyreaction-offline]", state="attached")
        # The page blocks pointer input while offline, but the keyboard still works:
        # this click is queued and sent once the connection is back.
        page.focus("#inc")
        page.keyboard.press("Enter")
        page.wait_for_timeout(300)
        assert page.text_content("#inc") == "n=2"
        net["offline"] = False
        page.wait_for_selector(server.READY, state="attached", timeout=15000)
        page.wait_for_function("document.querySelector('#inc').textContent === 'n=3'", timeout=5000)
        assert page.get_attribute("#pyreaction-root", "data-hydration") == "adopted"


def test_uncontrolled_inputs_keep_what_is_typed_across_re_renders(page):
    sent = []

    @component
    def App():
        n, set_n = use_state(0)

        def submit(e):
            sent.append(dict(e.form.items()))
            set_n(n + 1)

        return html.form(
            html.input(name="q", id="q", default_value="hello"),
            html.input(type="checkbox", name="c", id="c", default_checked=True),
            html.textarea(name="t", id="t", default_value="notes"),
            html.select(html.option("a", value="a"), html.option("b", value="b"), name="s", id="s", default_value="b"),
            html.button(f"sent {n}", id="go"),
            on_submit=submit,
        )

    with serve(App) as server:
        open_page(page, server)
        assert page.input_value("#q") == "hello" and page.is_checked("#c")
        assert page.input_value("#t") == "notes"
        assert page.input_value("#s") == "b", "the select starts on its default"
        page.fill("#q", "typed by hand")
        page.uncheck("#c")
        page.select_option("#s", "a")
        page.click("#go")
        page.wait_for_function("document.querySelector('#go').textContent === 'sent 1'")
        assert sent == [{"q": "typed by hand", "t": "notes", "s": "a"}]
        # The re-render did not put the defaults back.
        assert page.input_value("#q") == "typed by hand"
        assert not page.is_checked("#c")
        assert page.input_value("#s") == "a"


def test_capture_events_and_button_form_action_in_chrome(page):
    order, drafts, posts = [], [], []

    @component
    def App():
        return html.div(
            html.form(
                html.input(name="title", id="title", required=True),
                html.button("Publish", id="publish"),
                html.button("Draft", id="draft", name="kind", value="draft",
                            form_action=lambda f: drafts.append(dict(f))),
                on_submit=lambda e: posts.append(dict(e.form)),
            ),
            html.button("inner", id="inner", on_click=lambda: order.append("inner")),
            on_click_capture=lambda: order.append("capture"),
        )

    with serve(App) as server:
        open_page(page, server)
        page.click("#inner")
        page.wait_for_timeout(300)
        assert order[-2:] == ["capture", "inner"]
        page.click("#draft")  # the title is required: the browser refuses first
        page.wait_for_timeout(300)
        assert drafts == []
        page.fill("#title", "hello")
        page.click("#draft")
        page.wait_for_timeout(300)
        assert drafts == [{"title": "hello", "kind": "draft"}] and posts == []


def test_head_tags_resources_and_callback_refs_in_chrome(page):
    from reaction import preinit

    refs = []

    @component
    def App():
        n, set_n = use_state(0)

        def go():
            preinit("data:text/javascript,window.__ran=(window.__ran||0)+1", as_="script")
            set_n(n + 1)

        return html.div(
            html.title(f"Page {n}"),
            html.meta(name="description", content=f"n={n}"),
            html.p("ref me", id="p", ref=lambda el: refs.append(el is not None)),
            html.button("go", id="go", on_click=go),
        )

    with serve(App) as server:
        open_page(page, server)
        assert page.title() == "Page 0"
        page.click("#go")
        page.wait_for_function("document.title === 'Page 1'")
        page.click("#go")
        page.wait_for_function("document.title === 'Page 2'")
        assert page.evaluate("document.querySelector('meta[name=description]').content") == "n=2"
        assert page.evaluate("document.querySelectorAll('meta[name=description]').length") == 1
        assert page.evaluate("window.__ran") == 1, "a preinit script runs once, not on every head update"
        assert True in refs


def test_view_transition_updates_in_chrome(page):
    from reaction import ViewTransition, start_transition

    @component
    def App():
        n, set_n = use_state(0)

        async def bump():
            set_n(lambda v: v + 1)

        return html.div(ViewTransition(html.p(f"n={n}", id="n"), name="count"),
                        html.button("+", id="inc", on_click=lambda: start_transition(bump)))

    with serve(App) as server:
        open_page(page, server)
        page.evaluate("""window.__vt = 0; const o = document.startViewTransition.bind(document);
            document.startViewTransition = (cb) => { window.__vt++; return o(cb); }; true""")
        for _ in range(3):
            page.click("#inc")
        page.wait_for_function("document.querySelector('#n').textContent === 'n=3'")
        assert page.evaluate("window.__vt") >= 1
        assert page.evaluate("getComputedStyle(document.querySelector('#n').parentElement).viewTransitionName") == "count"


def test_browser_only_part_is_adopted_then_rendered_in_chrome(page):
    from reaction import Suspense, browser

    @component
    def Width():
        browser("reads the window")
        return html.p("live part", id="live")

    @component
    def App():
        return html.main(html.h1("Page"), Suspense(Width(), fallback=html.p("server part", id="fb")))

    with serve(App) as server:
        first_html = page.request.get(server.url).text()
        assert "server part" in first_html and "live part" not in first_html
        page.goto(server.url)
        page.wait_for_selector(server.READY, state="attached")
        page.wait_for_selector("#live")
        assert page.get_attribute("#pyreaction-root", "data-hydration") == "adopted", "no mismatch rebuild"
        assert not page.is_visible("#fb")


def test_flush_sync_form_reset_and_transition_types_in_chrome(page):
    import time

    from reaction import ViewTransition, add_transition_type, flush_sync, request_form_reset, use_ref

    @component
    def App():
        status, set_status = use_state("idle")
        form = use_ref()

        def save():
            flush_sync(lambda: set_status("saving"))
            time.sleep(0.6)
            request_form_reset(form)
            add_transition_type("done")
            set_status("saved")

        return html.div(
            ViewTransition(html.p(status, id="status")),
            html.form(html.input(id="q", name="q", default_value="start"), ref=form),
            html.button("save", id="save", on_click=save),
        )

    with serve(App) as server:
        open_page(page, server)
        page.evaluate("""window.__types = []; const o = document.startViewTransition.bind(document);
            document.startViewTransition = (a) => { window.__types.push(a && typeof a === 'object' ? a.types : null); return o(a); }; true""")
        page.fill("#q", "edited")
        page.click("#save")
        page.wait_for_function("document.querySelector('#status').textContent === 'saving'", timeout=500)
        assert page.input_value("#q") == "edited", "not reset until the action is done"
        page.wait_for_function("document.querySelector('#status').textContent === 'saved'")
        page.wait_for_function("document.querySelector('#q').value === 'start'")
        assert ["done"] in page.evaluate("window.__types")


def test_fastapi_app_with_pages_under_ui_in_chrome(page):
    from fastapi import FastAPI

    from reaction import Link, Navigate, Router, js_component, mount, use_location

    Bars = js_component("/static/bars.js", "mount")

    @component
    def Home():
        return html.div(
            html.p(f"at {use_location().path}", id="at"),
            Link("user 7", to="/users/7", id="to-user"),
            Link("old link", to="/old", id="to-old"),
            Bars(values=[2, 4], color="teal"),
        )

    @component
    def User(id):
        n, set_n = use_state(0)
        return html.div(html.p(f"user {id}", id="user"), html.button(f"n={n}", id="inc", on_click=lambda: set_n(n + 1)))

    @component
    def App():
        return Router({"/": Home, "/users/{id}": User, "/old": lambda: Navigate("/users/1")})

    api = FastAPI()

    @api.get("/api/hello")
    def hello():
        return {"hello": "world"}

    mount(api, App, "/ui", static_dir=STATIC)
    with serve(api, asgi=True) as server:
        assert page.request.get(server.url + "/api/hello").json() == {"hello": "world"}
        page.goto(server.url + "/ui/")
        page.wait_for_selector(server.READY, state="attached")
        assert page.text_content("#at") == "at /"
        assert page.get_attribute("#pyreaction-root", "data-hydration") == "adopted"
        page.wait_for_selector("main button[title], div button[title]")  # bars.js loaded from /ui/static
        page.click("#to-user")
        page.wait_for_selector("#user")
        assert page.text_content("#user") == "user 7"
        assert page.evaluate("location.pathname") == "/ui/users/7"
        page.click("#inc")
        page.wait_for_function("document.querySelector('#inc').textContent === 'n=1'")
        page.go_back()
        page.wait_for_selector("#at")
        assert page.evaluate("location.pathname") == "/ui/"
        page.click("#to-old")  # a live Navigate keeps the prefix
        page.wait_for_selector("#user")
        assert page.evaluate("location.pathname") == "/ui/users/1"
        page.reload()  # served directly at its own URL
        page.wait_for_selector(server.READY, state="attached")
        assert page.text_content("#user") == "user 1"
        assert page.get_attribute("#pyreaction-root", "data-hydration") == "adopted"


def test_fastapi_page_routes_in_chrome(page):
    from fastapi import Depends, FastAPI
    from starlette.requests import HTTPConnection

    from reaction import Link, page as pyreaction_page, use_location

    def current_user(conn: HTTPConnection):
        return conn.cookies.get("user", "guest")

    api = FastAPI()

    @pyreaction_page(api, "/orders/{order_id}")
    def order(order_id: str, user: str = Depends(current_user)):
        return Order(order_id=order_id, user=user)

    @component
    def Order(order_id, user):
        n, set_n = use_state(0)
        return html.div(
            html.p(f"{user}: order {order_id} {use_location().search}", id="title"),
            html.button(f"n={n}", id="inc", on_click=lambda: set_n(n + 1)),
            Link("sorted", to=f"/orders/{order_id}?sort=price", id="same"),
            Link("next order", to="/orders/8", id="other"),
        )

    with serve(api, asgi=True) as server:
        page.context.add_cookies([{"name": "user", "value": "ada", "url": server.url}])
        open_page(page, server, "/orders/7")
        assert page.text_content("#title").strip() == "ada: order 7"
        assert page.get_attribute("#pyreaction-root", "data-hydration") == "adopted"
        page.click("#inc")
        page.wait_for_function("document.querySelector('#inc').textContent === 'n=1'")
        page.evaluate("window.__same_document = true")
        page.click("#same")  # same path, new query: stays live, keeps state
        page.wait_for_function("document.querySelector('#title').textContent.includes('?sort=price')")
        assert page.evaluate("window.__same_document") is True
        assert page.text_content("#inc") == "n=1"
        page.click("#other")  # another @page URL: a full page load
        page.wait_for_function("location.pathname === '/orders/8'")
        page.wait_for_selector(server.READY, state="attached")
        assert page.text_content("#title").strip() == "ada: order 8"
        assert page.evaluate("window.__same_document === undefined")
        page.go_back()
        page.wait_for_function("location.pathname === '/orders/7'")
        page.wait_for_selector("#title")
        assert "order 7" in page.text_content("#title")


def test_event_properties_on_demand_in_chrome(page):
    seen = {}

    @component
    def App():
        async def dropped(e):
            seen["types"] = await e.read("dataTransfer.types")
            seen["files"] = await e.read("dataTransfer.files")
            seen["text"] = await e.call("dataTransfer.getData", "text/plain")

        async def scrolled(e):
            seen["scroll"] = await e.target.read("scrollTop")
            seen["rect"] = await e.call("target.getBoundingClientRect")

        def clicked(e):  # a plain handler waits with .result()
            seen["shift"] = e.read("shiftKey").result()
            seen["tag"] = e.target.read("tagName").result()

        return html.div(
            html.div("drop here", id="zone", style={"height": "60px"},
                     on_drop=event(dropped, prevent_default=True), on_drag_over=event(lambda: None, prevent_default=True)),
            html.div(html.div(style={"height": "2000px"}), id="box", style={"height": "100px", "overflow": "auto"},
                     on_scroll=event(scrolled, debounce=50)),
            html.button("go", id="go", on_click=clicked),
        )

    with serve(App) as server:
        open_page(page, server)
        page.evaluate("""() => {
            const dt = new DataTransfer();
            dt.setData('text/plain', 'hello');
            dt.items.add(new File(['abc'], 'notes.txt', {type: 'text/plain'}));
            document.querySelector('#zone').dispatchEvent(new DragEvent('drop', {dataTransfer: dt, bubbles: true}));
        }""")
        page.evaluate("document.querySelector('#box').scrollTop = 250")
        page.click("#go", modifiers=["Shift"])
        page.wait_for_function("true", timeout=100)
        import time

        deadline = time.monotonic() + 5
        while len(seen) < 7 and time.monotonic() < deadline:
            page.wait_for_timeout(50)
        assert "text/plain" in seen["types"] and "Files" in seen["types"]
        assert seen["files"] == [{"name": "notes.txt", "type": "text/plain", "size": 3, "lastModified": seen["files"][0]["lastModified"]}]
        assert seen["text"] == "hello"
        assert seen["scroll"] == 250 and seen["rect"]["height"] == 100
        assert seen["shift"] is True and seen["tag"] == "BUTTON"


def test_flask_app_with_pages_under_ui_in_chrome(page):
    flask = pytest.importorskip("flask")
    pytest.importorskip("a2wsgi")
    from reaction import Link, Router, use_location, wrap

    app = flask.Flask("flask_browser_test")

    @app.get("/")
    def home():
        return '<h1 id="flask">Flask home</h1><a id="to-ui" href="/ui/">pages</a>'

    @component
    def Index():
        n, set_n = use_state(0)
        return html.div(
            html.p(f"at {use_location().path}", id="at"),
            html.button(f"n={n}", id="inc", on_click=lambda: set_n(n + 1)),
            Link("about", to="/about", id="about"),
        )

    @component
    def About():
        return html.p("about page", id="about-page")

    @component
    def App():
        return Router({"/": Index, "/about": About})

    with serve(wrap(app, App, "/ui"), asgi=True) as server:
        page.goto(server.url + "/")
        assert page.text_content("#flask") == "Flask home"
        page.click("#to-ui")
        page.wait_for_selector(server.READY, state="attached")
        assert page.text_content("#at") == "at /"
        assert page.get_attribute("#pyreaction-root", "data-hydration") == "adopted"
        page.click("#inc")
        page.wait_for_function("document.querySelector('#inc').textContent === 'n=1'")
        page.click("#about")
        page.wait_for_selector("#about-page")
        assert page.evaluate("location.pathname") == "/ui/about"
        page.go_back()
        page.wait_for_selector("#at")
        assert page.evaluate("location.pathname") == "/ui/"


def test_js_component_from_string_in_chrome(page):
    from reaction import js_component_from_string

    Counter = js_component_from_string("""
        export default function mount(element, props, emit, slot) {
          const button = document.createElement("button");
          button.id = "js-btn";
          const draw = (p) => (button.textContent = `${p.label}: ${p.count}`);
          button.onclick = () => emit("bump", { by: 2 });
          draw(props);
          element.append(button, slot);
          return { update: draw, unmount() { button.remove(); } };
        }
    """)

    @component
    def App():
        count, set_count = use_state(0)
        return html.main(
            Counter(html.p(f"python sees {count}", id="py"), label="clicks", count=count,
                    on_bump=lambda e: set_count(count + e.by)),
        )

    with serve(App) as server:
        open_page(page, server)
        page.wait_for_selector("#js-btn")
        assert page.text_content("#js-btn") == "clicks: 0"
        page.click("#js-btn")
        page.wait_for_function("document.querySelector('#js-btn').textContent === 'clicks: 2'")
        assert page.text_content("#py") == "python sees 2"


def test_page_gives_up_after_reconnect_attempts_in_chrome(page):
    @component
    def App():
        return html.p("hello", id="hello")

    sockets = []

    def opened(ws):
        sockets.append(ws.url)

    page.on("websocket", opened)
    server = serve(App, reconnect_attempts=2)
    try:
        open_page(page, server)
        assert page.query_selector("#pyreaction-lost") is None
    finally:
        server.close()  # the page loses its connection and cannot get it back
    page.wait_for_selector("#pyreaction-lost", timeout=10000)
    assert page.text_content("#pyreaction-lost span") == "Connection to the server was lost."
    assert page.text_content("#pyreaction-lost button") == "Reload"
    assert page.evaluate("document.documentElement.hasAttribute('data-pyreaction-lost')")
    # The first connection, then two failed attempts, then no more.
    attempts = len(sockets)
    page.wait_for_timeout(2000)
    page.remove_listener("websocket", opened)
    assert attempts == 3 and len(sockets) == attempts, sockets


def test_page_keeps_retrying_without_a_limit_in_chrome(page):
    @component
    def App():
        return html.p("hello", id="hello")

    server = serve(App)
    try:
        open_page(page, server)
    finally:
        server.close()
    page.wait_for_selector("html[data-pyreaction-offline]", state="attached", timeout=10000)
    page.wait_for_timeout(2000)
    assert page.query_selector("#pyreaction-lost") is None, "the default retries for as long as the page is open"


def test_markup_that_differs_is_rebuilt_from_the_server_in_chrome(page):
    import itertools

    renders = itertools.count()

    @component
    def App():
        n, set_n = use_state(0)
        # Differs between the page's HTML and the live render, like a clock would.
        return html.div(html.p(f"render {next(renders)}", id="which"),
                        html.button(f"n={n}", id="inc", on_click=lambda: set_n(n + 1)))

    # handoff_timeout=0: the live connection renders again, so the render differs.
    with serve(App, resume_timeout=0, handoff_timeout=0) as server:
        open_page(page, server)
        page.wait_for_function("document.querySelector('#pyreaction-root').dataset.hydration === 'rebuilt'")
        assert page.text_content("#which") != "render 0", "the live render, not the HTML"
        page.click("#inc")
        page.wait_for_function("document.querySelector('#inc').textContent === 'n=1'")


def test_virtual_list_scrolls_in_chrome(page):
    from reaction import VirtualList

    items = list(range(100_000))

    @component
    def App():
        return VirtualList(items, lambda n, i: html.span(f"row {n}", class_name="row"),
                           row_height=24, height=240, class_name="list")

    with serve(App) as server:
        open_page(page, server)
        assert page.locator(".row").count() < 30
        page.evaluate("document.querySelector('.list').scrollTop = 24 * 70000")
        page.wait_for_function("[...document.querySelectorAll('.row')].some(r => r.textContent === 'row 70000')")
        first_visible = page.evaluate("""() => {
            const box = document.querySelector('.list').getBoundingClientRect();
            return [...document.querySelectorAll('.row')].find(r => r.getBoundingClientRect().top >= box.top - 1).textContent;
        }""")
        assert first_visible == "row 70000", "the rows on screen are the ones scrolled to"
        # A quick burst: throttling still sends where the scrolling stopped.
        page.evaluate("""() => { const box = document.querySelector('.list');
            for (let k = 1; k <= 20; k++) box.scrollTop = 24 * (1000 + k * 100); }""")
        page.wait_for_function("[...document.querySelectorAll('.row')].some(r => r.textContent === 'row 3000')")
        assert page.locator(".row").count() < 30


def test_elements_holding_their_own_text_hydrate_and_update_in_chrome(page):
    @component
    def App():
        n, set_n = use_state(0)
        cell = html.td(html.b(f"bold {n}"), " tail") if n % 2 else html.td(n)
        return html.table(html.tbody(html.tr(cell, html.td(""), html.td("x < y")),
                                     html.tr(html.td(html.button("+", id="inc", on_click=lambda: set_n(n + 1))))))

    with serve(App) as server:
        open_page(page, server)
        assert page.get_attribute("#pyreaction-root", "data-hydration") == "adopted"
        cell = "document.querySelector('td')"
        assert page.evaluate(f"{cell}.innerHTML") == "0"
        page.click("#inc")
        page.wait_for_function(f"{cell}.innerHTML === '<b>bold 1</b> tail'")
        page.click("#inc")
        page.wait_for_function(f"{cell}.innerHTML === '2'")
        page.click("#inc")
        page.wait_for_function(f"{cell}.innerHTML === '<b>bold 3</b> tail'")
        assert page.evaluate("document.querySelectorAll('td')[2].textContent") == "x < y"


def test_scroll_listeners_are_passive_unless_they_may_cancel_in_chrome(page):
    @component
    def App():
        return html.div(
            html.div("plain", id="plain", on_wheel=lambda: None, on_touch_move=lambda: None),
            html.div("cancels", id="cancels", on_wheel=event(lambda: None, prevent_default=True)),
            html.div("js", id="js", on_wheel=js("element.dataset.seen = 1")),
            html.button("click", id="click", on_click=lambda: None),
        )

    # Record each listener's options as the client script adds it.
    page.add_init_script("""
        window.__listeners = [];
        const add = EventTarget.prototype.addEventListener;
        EventTarget.prototype.addEventListener = function (type, fn, options) {
          if (this.id) window.__listeners.push([this.id, type, typeof options === "object" && !!options.passive]);
          return add.call(this, type, fn, options);
        };
    """)
    with serve(App) as server:
        open_page(page, server)
        listeners = page.evaluate("window.__listeners")
        assert ["plain", "wheel", True] in listeners and ["plain", "touchmove", True] in listeners
        assert ["cancels", "wheel", False] in listeners, "prevent_default needs an active listener"
        assert ["js", "wheel", False] in listeners, "js() code might call preventDefault"
        assert ["pyreaction-root", "click", False] in listeners, "clicks are listened to once, at the root"
        assert not [entry for entry in listeners if entry[0] == "click"], "not on the button itself"


def test_js_handlers_with_the_same_code_compile_once_in_chrome(page):
    @component
    def App():
        return html.ul([html.li(str(i), id=f"li{i}", on_click=js("element.dataset.hit = 1")) for i in range(50)])

    page.add_init_script("""
        window.__compiles = 0;
        const Real = Function;
        window.Function = function (...args) { window.__compiles++; return Real(...args); };
    """)
    with serve(App) as server:
        open_page(page, server)
        assert page.evaluate("window.__compiles") == 1
        page.click("#li7")
        assert page.get_attribute("#li7", "data-hit") == "1"


def test_a_kept_render_is_adopted_from_a_compact_message_in_chrome(page):
    """The HTML came from the render the socket takes over: the browser gets ids and
    listeners, sets what HTML cannot (a select's value), and keeps the attributes."""
    messages = []
    page.on("websocket", lambda ws: ws.on("framereceived", lambda payload: messages.append(payload)))

    @component
    def App():
        n, set_n = use_state(0)
        return html.div(
            html.select(html.option("a", value="a"), html.option("b", value="b"), value="b", id="pick"),
            html.input(type="checkbox", checked=True, id="box"),
            html.textarea(default_value="notes", id="notes"),
            html.p("", id="empty"),
            html.ul([html.li(f"row {i}", class_name="row", data_i=i) for i in range(20)]),
            html.button(f"n={n}", id="inc", on_click=lambda: set_n(n + 1)),
        )

    with serve(App) as server:
        open_page(page, server)
        assert page.get_attribute("#pyreaction-root", "data-hydration") == "adopted"
        assert '"adopt"' in messages[0] and '"#text"' not in messages[0], "the compact message"
        assert page.evaluate("[pick.value, box.checked, notes.value]") == ["b", True, "notes"]
        assert page.get_attribute("li:nth-child(3)", "data-i") == "2"
        page.click("#inc")
        page.wait_for_function("document.querySelector('#inc').textContent === 'n=1'")
        assert page.text_content("li:nth-child(20)") == "row 19"


def test_html_the_parser_fixes_up_is_rebuilt_not_adopted_in_chrome(page):
    @component
    def App():
        n, set_n = use_state(0)
        # No <tbody>: the browser's parser adds one, so the DOM is not the render.
        return html.div(html.table(html.tr(html.td(f"n={n}", id="cell"))),
                        html.button("+", id="inc", on_click=lambda: set_n(n + 1)))

    with serve(App) as server:
        open_page(page, server)
        page.wait_for_function("document.querySelector('#pyreaction-root').dataset.hydration === 'rebuilt'")
        page.click("#inc")
        page.wait_for_function("document.querySelector('#cell').textContent === 'n=1'")


def test_style_updates_keep_properties_a_script_set_in_chrome(page):
    @component
    def App():
        x, set_x = use_state(0)
        return html.div(
            html.div("box", id="box", style={"position": "relative", "left": f"{x}px", "color": "red !important"}),
            html.button("move", id="move", on_click=lambda: set_x(x + 10)),
            html.button("fade", id="fade", on_click=js("document.getElementById('box').style.opacity = '0.5'")),
        )

    with serve(App) as server:
        open_page(page, server)
        page.click("#fade")
        page.click("#move")
        page.wait_for_function("document.querySelector('#box').style.left === '10px'")
        assert page.evaluate("box.style.opacity") == "0.5", "a property set by a script survives the update"
        assert page.evaluate("box.style.getPropertyPriority('color')") == "important"


def test_one_click_through_nested_handlers_is_one_message_in_chrome(page):
    sent = []
    page.on("websocket", lambda ws: ws.on("framesent", lambda payload: sent.append(payload)))
    log = []

    @component
    def App():
        n, set_n = use_state(0)
        return html.div(
            html.div(
                html.button(f"n={n}", id="inner", on_click=lambda: (log.append("inner"), set_n(lambda v: v + 1))),
                html.button("stop", id="stop", on_click=event(lambda: log.append("stop"), stop_propagation=True)),
                html.input(id="search", on_input=event(lambda e: log.append("search " + e.value), debounce=50)),
                on_click=lambda: (log.append("card"), set_n(lambda v: v + 10)),
                on_click_capture=lambda: log.append("capture"),
                id="card",
            ),
            portal(html.button("in portal", id="portal-btn", on_click=lambda: log.append("portal"))),
        )

    with serve(App) as server:
        open_page(page, server)
        sent.clear()
        page.click("#inner")
        page.wait_for_function("document.querySelector('#inner').textContent === 'n=11'")
        clicks = [m for m in sent if '"click' in m]
        assert len(clicks) == 2, f"capture phase, then bubble phase: {clicks}"
        assert log == ["capture", "inner", "card"]
        log.clear()
        page.click("#stop")
        page.wait_for_timeout(200)
        assert log == ["capture", "stop"], "stop_propagation kept the click from the card"
        log.clear()
        page.fill("#search", "ada")
        page.wait_for_timeout(300)
        assert log == ["search ada"], "a debounced handler still sends once, after its delay"
        log.clear()
        page.click("#portal-btn")
        page.wait_for_timeout(200)
        assert log == ["portal"], "events inside a portal reach its handlers"


def test_many_and_nested_streamed_boundaries_swap_in_chrome(page):
    """__prSwap finds markers from one cached walk; a boundary whose markers arrived
    inside an earlier chunk (nested) is found by walking again."""
    @component
    def Slow(delay, text, inner=None):
        async def load():
            await asyncio.sleep(delay)
            return text

        value = use_data(load)
        return html.div(html.p(value, class_name="loaded"), inner)

    @component
    def App():
        nested = Suspense(Slow(0.4, "inner done"), fallback=html.p("inner loading"))
        return html.main(
            html.ul([html.li(f"row {i}") for i in range(2000)]),
            [Suspense(Slow(0.05 + i * 0.01, f"part {i}"), fallback=html.p(f"loading {i}"), key=i) for i in range(8)],
            Suspense(Slow(0.2, "outer done", nested), fallback=html.p("outer loading")),
        )

    with serve(App) as server:
        open_page(page, server)
        # The page goes live once its socket connects; sections still loading then
        # arrive over it, so wait for all of them.
        page.wait_for_function("document.querySelectorAll('.loaded').length === 10")
        texts = page.eval_on_selector_all(".loaded", "els => els.map(e => e.textContent)")
        assert sorted(texts) == sorted([f"part {i}" for i in range(8)] + ["outer done", "inner done"])
        assert "loading" not in page.text_content("main")
        assert page.get_attribute("#pyreaction-root", "data-hydration") == "adopted"


def test_rows_removed_and_created_again_still_take_clicks_in_chrome(page):
    """Removed rows' ids are dropped later, when the browser is idle; rows created
    after them (new ids) and a row clicked right after a removal still work."""
    picked = []

    @component
    def App():
        rows, set_rows = use_state(list(range(500)))
        return html.div(
            html.button("clear", id="clear", on_click=lambda: set_rows([])),
            html.button("fill", id="fill", on_click=lambda: set_rows(list(range(1000, 1500)))),
            html.ul([html.li(f"row {i}", id=f"r{i}", on_click=lambda i=i: picked.append(i), key=i) for i in rows]),
        )

    with serve(App) as server:
        open_page(page, server)
        page.click("#clear")
        page.wait_for_function("document.querySelectorAll('li').length === 0")
        page.click("#fill")
        page.wait_for_function("document.querySelectorAll('li').length === 500")
        page.click("#r1499")
        page.wait_for_timeout(300)  # past the idle cleanup of the removed rows
        page.click("#r1000")
        page.wait_for_timeout(200)
        assert picked == [1499, 1000]


def test_a_boundarys_stylesheet_arrives_with_it_and_styles_it_on_reveal_in_chrome(page, tmp_path):
    """A stylesheet a Suspense boundary preinits is sent with that boundary's chunk, and
    the content shows only once it has loaded (React's Fizz does the same), instead of
    unstyled until the whole stream ends and the WebSocket delivers the <head>."""
    from reaction import preinit

    (tmp_path / "chart.css").write_text(".chart { color: rgb(0, 128, 0); }")

    @component
    def Chart():
        async def load():
            await asyncio.sleep(0.3)
            return "chart"

        value = use_data(load)
        preinit("/static/chart.css", as_="style")
        return html.p(value, class_name="chart")

    @component
    def Late():
        async def load():
            await asyncio.sleep(1.0)
            return "late"

        return html.p(use_data(load), id="late")

    @component
    def App():
        return html.main(
            Suspense(Chart(), fallback=html.p("loading chart")),
            Suspense(Late(), fallback=html.p("loading late")),  # keeps the stream open
        )

    # Record the chart's colour the moment it appears, and when the stylesheet loaded.
    page.add_init_script("""
        window.__seen = null;
        new MutationObserver(() => {
          const el = document.querySelector('.chart');
          if (el && window.__seen === null) {
            window.__seen = { color: getComputedStyle(el).color, live: document.documentElement.hasAttribute('data-pyreaction-ready') };
          }
        }).observe(document, { childList: true, subtree: true });
    """)
    with serve(App, static_dir=tmp_path) as server:
        open_page(page, server)
        # The page goes live before the chart's data loads (selective hydration), so
        # the chart arrives over the connection; it must still be styled on arrival.
        page.wait_for_selector(".chart")
        seen = page.evaluate("window.__seen")
        assert seen == {"color": "rgb(0, 128, 0)", "live": True}, "styled when it appeared"
        assert page.get_attribute("#pyreaction-root", "data-hydration") == "adopted"
        page.wait_for_timeout(300)  # the live <head> update, if any
        assert page.evaluate("document.querySelectorAll('link[href$=\"chart.css\"]').length") == 1, "not added twice"
        assert page.text_content("#late") == "late"


def test_focus_and_selection_survive_a_reorder_in_chrome(page):
    """Moving the focused input (a keyed list reordering) keeps its focus and text
    selection, and the browser's own blur from the move is not sent as the person's."""
    blurs = []

    @component
    def App():
        order, set_order = use_state([1, 2, 3])
        return html.div(
            html.button("rotate", id="rotate", on_click=lambda: set_order(order[1:] + order[:1])),
            html.ul([html.li(html.input(id=f"f{i}", default_value=f"item {i}", on_blur=lambda: blurs.append(1)), key=i)
                     for i in order]),
        )

    with serve(App) as server:
        open_page(page, server)
        page.focus("#f1")
        page.eval_on_selector("#f1", "e => e.setSelectionRange(2, 4)")
        page.eval_on_selector("#rotate", "e => e.click()")  # a click that does not take the focus
        page.wait_for_function("document.querySelector('li:last-child input').id === 'f1'")
        assert page.evaluate("document.activeElement.id") == "f1"
        assert page.evaluate("[f1.selectionStart, f1.selectionEnd]") == [2, 4]
        page.wait_for_timeout(200)
        assert blurs == [], "the move's blur is not the person's"


def test_a_controlled_input_shows_the_servers_value_after_a_rejected_edit_in_chrome(page):
    @component
    def App():
        digits, set_digits = use_state("")
        num, set_num = use_state(1.0)

        def on_num(e):
            try:
                set_num(float(e.value))
            except ValueError:
                pass

        return html.div(
            # a filter: the server keeps "12" when "12a" is typed, so its value does not change
            html.input(id="digits", value=digits, on_change=lambda e: set_digits("".join(c for c in e.value if c.isdigit()))),
            html.input(id="num", type="number", value=str(num), on_change=on_num),
        )

    with serve(App) as server:
        open_page(page, server)
        page.click("#digits")
        page.keyboard.type("12a", delay=120)
        page.wait_for_timeout(400)
        assert page.input_value("#digits") == "12", "the rejected keystroke is undone"
        page.click("#num", click_count=3)
        page.keyboard.type("2.50", delay=150)
        page.wait_for_timeout(400)
        assert page.input_value("#num") == "2.50", "2.5 from the server is the same number: what was typed stays"


def test_style_removals_apply_before_additions_in_chrome(page):
    @component
    def App():
        flip, set_flip = use_state(False)
        return html.div(
            html.button("flip", id="flip", on_click=lambda: set_flip(not flip)),
            # margin (a shorthand) goes, margin-top (one of its parts) comes, in one update
            html.div("styled", id="styled", style={"margin_top": "5px"} if flip else {"margin": "10px"}),
        )

    with serve(App) as server:
        open_page(page, server)
        page.click("#flip")
        page.wait_for_function("document.querySelector('#styled').style.margin !== '10px'")
        assert page.evaluate("styled.style.marginTop") == "5px"


def test_a_streamed_page_opens_its_socket_before_the_stream_ends_in_chrome(page):
    """The shell opens the WebSocket at once, so its handshake is done while the page
    streams; the server holds it until the stream ends, then hands over the render:
    the page is adopted, the data loaded once, and events work."""
    loads = []

    @component
    def Slow():
        async def load():
            loads.append(1)
            await asyncio.sleep(0.6)
            return "loaded"

        return html.p(use_data(load), id="slow")

    @component
    def App():
        n, set_n = use_state(0)
        return html.main(
            Suspense(Slow(), fallback=html.p("loading", id="fallback")),
            html.button(f"n={n}", id="inc", on_click=lambda: set_n(n + 1)),
        )

    page.add_init_script("""
        window.__opened = null;
        const Real = WebSocket;
        window.WebSocket = function (...args) {
          const ws = new Real(...args);
          ws.addEventListener('open', () => { if (window.__opened === null) window.__opened = performance.now(); });
          return ws;
        };
        window.WebSocket.prototype = Real.prototype;
        Object.assign(window.WebSocket, { CONNECTING: 0, OPEN: 1, CLOSING: 2, CLOSED: 3 });
        window.__streamEnd = null;
        document.addEventListener('DOMContentLoaded', () => { window.__streamEnd = performance.now(); });
    """)
    with serve(App) as server:
        open_page(page, server)
        timing = page.evaluate("[window.__opened, window.__streamEnd]")
        assert timing[0] is not None and timing[0] < timing[1], f"socket open before the stream ended: {timing}"
        assert page.get_attribute("#pyreaction-root", "data-hydration") == "adopted"
        assert page.text_content("#slow") == "loaded" and loads == [1], "the data loaded once"
        page.click("#inc")
        page.wait_for_function("document.querySelector('#inc').textContent === 'n=1'")


def test_a_refs_focus_from_a_handler_moves_the_focus_in_chrome(page):
    """Keeping the focus across a message (for moves) must not undo a focus the
    server asked for: clicking a button that calls box.current.focus() leaves the
    focus in the box, and on_focus sees it, as in React."""
    from reaction import use_ref

    focused = []

    @component
    def App():
        box = use_ref()
        return html.div(
            html.input(id="box", ref=box, on_focus=lambda: focused.append(1)),
            html.button("focus", id="go", on_click=lambda: box.current.focus()),
            html.button("blur", id="away", on_click=lambda: box.current.blur()),
        )

    with serve(App) as server:
        open_page(page, server)
        page.click("#go")
        page.wait_for_function("document.activeElement.id === 'box'", timeout=2000)
        page.wait_for_timeout(100)
        assert focused, "the focus event reached the server"
        page.eval_on_selector("#away", "e => e.click()")  # a click that leaves the focus in the box
        page.wait_for_function("document.activeElement.id !== 'box'", timeout=2000)


def test_a_streamed_page_is_interactive_before_its_slow_section_loads_in_chrome(page):
    """Selective hydration: the page goes live as soon as its socket connects, not
    when the slowest Suspense boundary has loaded. A click works while a section is
    still loading; the section then arrives over the connection, its data loaded once."""
    loads = []

    @component
    def Slow():
        async def load():
            loads.append(1)
            await asyncio.sleep(2.0)
            return "loaded"

        return html.p(use_data(load), id="slow")

    @component
    def App():
        n, set_n = use_state(0)
        return html.main(
            Suspense(Slow(), fallback=html.p("loading", id="fallback")),
            html.button(f"n={n}", id="inc", on_click=lambda: set_n(n + 1)),
        )

    with serve(App) as server:
        start = time.monotonic()
        page.goto(server.url)
        page.wait_for_selector(server.READY)
        page.click("#inc")
        page.wait_for_function("document.querySelector('#inc').textContent === 'n=1'")
        assert time.monotonic() - start < 1.5, "the click worked before the 2 s section loaded"
        assert page.query_selector("#fallback") is not None
        page.wait_for_selector("#slow")
        assert page.text_content("#slow") == "loaded" and loads == [1]
        assert page.query_selector("#fallback") is None
        assert page.get_attribute("#pyreaction-root", "data-hydration") == "adopted"
