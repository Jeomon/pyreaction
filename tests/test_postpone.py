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
