"""postpone() leaves a hole in a prerendered shell; a normal request renders it."""
import asyncio

from reaction import Root, Suspense, component, html, postpone, prerender
from reaction.server.app import create_app
from starlette.testclient import TestClient


@component
def User():
    postpone("depends on the signed-in user")
    return html.b("Ada")


@component
def Page():
    return html.main(html.h1("Shop"), Suspense(User(), fallback=html.i("loading user")))


def test_prerender_leaves_a_hole_with_the_fallback():
    page = prerender(Page)["/"]
    assert "Shop" in page and "loading user" in page and "Ada" not in page


def test_a_normal_request_renders_it():
    body = TestClient(create_app(Page)).get("/").text
    assert "Ada" in body


def test_the_live_page_fills_the_hole():
    async def main():
        root = Root(Page())
        root.prerendering = True
        sent = []
        root.attach(sent.append)
        await root.settle()
        assert "Ada" in str(sent) or "Ada" in str(root.snapshot())
        root.close()

    asyncio.run(main())


def test_a_saved_shell_is_served_and_its_holes_fill_over_the_websocket():
    shells = prerender(Page, live=True)
    assert "loading user" in shells["/"] and "Ada" not in shells["/"]
    client = TestClient(create_app(Page, shells=shells))
    assert client.get("/").text == shells["/"]  # served as saved, not rendered
    with client.websocket_connect("/_pyreaction/ws?p=/&h=1") as ws:
        first = ws.receive_json()
        assert "Ada" not in str(first)  # the page opens as the shell shows it
        seen = ""
        for _ in range(5):
            if "Ada" in seen:
                break
            seen += str(ws.receive_json())
        assert "Ada" in seen  # then the hole fills, as an update


def test_shells_load_from_the_prerender_folder(tmp_path):
    prerender(Page, ["/", "/about"], tmp_path, live=True)
    client = TestClient(create_app(Page, shells=tmp_path))
    assert "loading user" in client.get("/").text and "Ada" not in client.get("/").text
    assert client.get("/about").text == (tmp_path / "about" / "index.html").read_text()
