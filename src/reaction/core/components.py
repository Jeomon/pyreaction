"""Built-in components: forms with pending state, Suspense, Activity, Head, and small widgets."""

from __future__ import annotations

import base64
import inspect
from collections.abc import Callable, Sequence
from typing import Any

from .element import Element, component, event, html
from .hooks import BROWSER_ONLY, CURRENT, Ref, create_context, use_context, use_ref, use_state, use_transition

__all__ = [
    "Activity", "Form", "FormStatus", "Head", "Profiler", "StrictMode", "Suspense", "ViewTransition", "VirtualList",
    "image", "use_form_status", "use_linked_inputs",
]


@component
def VirtualList(
    items: Sequence[Any],
    render: Callable[[Any, int], Any],
    *,
    row_height: int,
    height: int = 400,
    overscan: int = 5,
    key: Callable[[Any], Any] | None = None,
    throttle: int = 30,
    **props: Any,
) -> Element:
    """A long list that renders only the rows in view (plus ``overscan`` on each
    side), so 100,000 items cost what 30 do::

        VirtualList(users, lambda user, i: UserRow(user), row_height=36, height=600,
                    key=lambda user: user.id)

    ``render(item, index)`` draws one row inside a box ``row_height`` pixels tall;
    rows must fit that height. The list is a scrolling box ``height`` pixels tall;
    other props (``class_name``, ``style``, ``aria_label``...) go on it. Scrolling is
    reported to the server at most every ``throttle`` ms, and the list re-renders
    only when the first visible row changes. Rows scrolled out are unmounted, so
    keep their state above the list. ``key(item)`` gives rows stable keys (default:
    the index), which matters when items are inserted or removed.
    """
    row_height = max(1, int(row_height))
    count = len(items)
    first_row, set_first_row = use_state(0)
    visible = height // row_height + 1
    first = max(0, min(first_row, count - visible) - overscan)
    last = min(count, first_row + visible + overscan)

    def scrolled(e: Any) -> None:
        set_first_row(max(0, int(e.target.scrollTop or 0) // row_height))

    rows = [
        html.div(
            render(items[i], i),
            key=key(items[i]) if key is not None else i,
            style={"position": "absolute", "top": f"{i * row_height}px", "left": 0, "right": 0,
                   "height": f"{row_height}px", "overflow": "hidden"},
        )
        for i in range(first, last)
    ]
    style = {"height": f"{height}px", "overflow_y": "auto", "position": "relative", **props.pop("style", {})}
    return html.div(
        html.div(rows, style={"position": "relative", "height": f"{count * row_height}px"}),
        style=style,
        on_scroll=event(scrolled, throttle=throttle),
        **props,
    )


def image(format: str, value: str | bytes, **attrs: Any) -> Element:
    """An ``<img>`` showing image data you have in memory, e.g. a chart drawn with
    matplotlib: ``image("png", buffer.getvalue(), alt="Sales")``.

    ``format`` is the image type (``"png"``, ``"jpeg"``, ``"gif"``, ``"webp"``;
    ``"svg"`` for SVG text). The data travels inside the page as base64, so keep it
    small; serve large images as files instead.
    """
    if format == "svg":
        format = "svg+xml"
    data = value.encode() if isinstance(value, str) else value
    return html.img(src=f"data:image/{format};base64,{base64.b64encode(data).decode('ascii')}", **attrs)


def use_linked_inputs(
    attributes: Sequence[dict[str, Any]],
    on_change: Callable[[Any], Any] | None = None,
    cast: Callable[[str], Any] = lambda value: value,
    initial_value: str = "",
    ignore_empty: bool = True,
) -> list[Element]:
    """Inputs that always show the same value: typing in one updates the others.

    Returns one ``<input>`` per dict in ``attributes`` (its props, e.g.
    ``{"type": "range", "max": 100}``; give each a ``key`` when their number
    changes). ``on_change`` gets ``cast(value)`` whenever one changes, except for
    an empty value when ``ignore_empty``::

        slider, box = use_linked_inputs(
            [{"type": "range", "max": 100}, {"type": "number"}], on_change=set_level, cast=int,
        )
    """
    value, set_value = use_state(initial_value)

    def sync(e: Any) -> Any:
        new = e.value if e.value is not None else ""
        set_value(new)
        if on_change is None or (ignore_empty and new == ""):
            return None
        return on_change(cast(new))

    return [html.input(**{**attrs, "value": value, "on_change": sync}) for attrs in attributes]


class FormStatus:
    """What :func:`use_form_status` returns: ``.pending`` and the submitted ``.data``."""

    __slots__ = ("pending", "data")

    def __init__(self, pending: bool = False, data: Any = None) -> None:
        self.pending = pending
        self.data = data

    def __repr__(self) -> str:
        return f"FormStatus(pending={self.pending}, data={self.data!r})"


_FormStatusContext = create_context(FormStatus(), "FormStatus")


def use_form_status() -> FormStatus:
    """The status of the :class:`Form` around this component, for a submit button
    that shows "Saving..." or disables itself while the action runs."""
    return use_context(_FormStatusContext)


@component
def Form(*children: Any, action: Callable[[Any], Any], reset: bool = True, **props: Any) -> Element:
    """A ``<form>`` whose submit runs ``action(fields)`` in the background.

    ``fields`` is the submitted :class:`FormFields`. ``action`` may be ``async``;
    a plain function runs in a worker thread. While it runs, components inside
    read ``use_form_status().pending``; on success the form's fields are cleared
    (``reset=False`` keeps them). Other props go to the ``<form>`` element.
    """
    pending, start = use_transition()
    form: Ref[Any] = use_ref(None)
    last: Ref[Any] = use_ref(None)

    def after() -> None:
        if reset and form.current is not None:
            form.current.call("reset")

    if inspect.iscoroutinefunction(action):

        async def run(fields: Any) -> None:
            await action(fields)
            after()

    else:

        def run(fields: Any) -> None:  # type: ignore[misc]
            result = action(fields)
            if inspect.isawaitable(result):
                raise TypeError("Form action returned an awaitable; make it 'async def' instead")
            after()

    def submit(e: Any) -> None:
        last.current = e.form
        start(run, e.form)

    return _FormStatusContext(
        html.form(*children, ref=form, on_submit=submit, **props),
        value=FormStatus(pending, last.current),
    )


@component
def Profiler(*children: Any, id: Any, on_render: Callable[..., Any]) -> Any:
    """Measure how long the components inside take to render, as React's Profiler.

    After each render pass that rendered any of them, ``on_render(id, phase,
    actual_duration, start_time, commit_time)`` is called: ``phase`` is "mount" or
    "update", durations and times are milliseconds (``time.perf_counter`` based).
    Profilers may be nested; an outer one's time includes the inner one's."""
    node = CURRENT.get()
    assert node is not None
    node.profile = (id, on_render)
    node.root._profiling = True
    return list(children)


Profiler.profiler = True


class ViewTransitionConfig:
    """What a mounted ViewTransition asked for, read by the reconciler to say which
    class each boundary takes in a transition (see :func:`ViewTransition`)."""

    __slots__ = ("name", "classes", "entering", "host_id")

    def __init__(self) -> None:
        self.name: str | None = None
        self.classes: dict[str, str | None] = {}
        self.entering = False
        self.host_id: int | None = None

    def cls(self, kind: str) -> str | None:
        value = self.classes.get(kind) or self.classes.get("default")
        return None if value in (None, "none") else value


@component
def ViewTransition(
    *children: Any,
    name: str | None = None,
    default: str | None = None,
    enter: str | None = None,
    exit: str | None = None,
    update: str | None = None,
    share: str | None = None,
) -> Any:
    """Animate changes to ``children`` with the browser's View Transitions API, as
    React's ``<ViewTransition>``. An update from a transition (``start_transition``,
    ``use_transition``), a deferred value catching up, a Suspense boundary showing
    its content, or an update that called ``add_transition_type`` is applied in
    ``document.startViewTransition``, which cross-fades by default and can be
    styled with CSS (``::view-transition-old(name)``). Other updates apply at once.
    Browsers without the API just update.

    With ``name`` the children sit in a ``<div>`` with that ``view-transition-name``,
    so the browser animates it on its own (a card moving to a new place: give it the
    same name on both pages). Names must be unique on the page.

    ``enter``, ``exit``, ``update`` and ``share`` are CSS classes (``default`` for
    any not given; ``"none"`` for no animation) the boundary takes during the
    transition, as its ``view-transition-class``: ``enter`` when it mounts, ``exit``
    when it unmounts, ``update`` when what is inside changes, and ``share`` when a
    named boundary unmounts and another with the same name mounts in the same
    update, so the browser morphs one into the other. Style them with
    ``::view-transition-group(*.slide-in)``. A boundary with classes and no
    ``name`` gets one made up for it, as in React."""
    node = CURRENT.get()
    assert node is not None
    root = node.root
    seen: Ref[Any] = use_ref(None)
    config = node.view_transition
    if not isinstance(config, ViewTransitionConfig):
        config = ViewTransitionConfig()
        node.view_transition = config
        root._view_transitions += 1
    classes = {"default": default, "enter": enter, "exit": exit, "update": update, "share": share}
    config.classes = classes
    config.entering = seen.current is None
    if name is None and any(classes.values()):
        if not isinstance(seen.current, str):
            seen.current = f"pr-vt{next(root._vt_ids)}"
        name = seen.current
    elif seen.current is None:
        seen.current = True
    config.name = name
    root._vt_pass.append(config)
    if name is None:
        return list(children)
    return html.div(*children, style={"view_transition_name": name})


@component
def StrictMode(*children: Any) -> Any:
    """Finds impure components and effects without cleanup, in debug mode (as
    ``reaction dev`` runs) only, like React's development builds: components
    inside render twice, and each effect is set up, cleaned up and set up again
    when it first runs. Outside debug mode it does nothing."""
    node = CURRENT.get()
    assert node is not None
    node.strict = True
    return list(children)


@component
def Suspense(*children: Any, fallback: Any = None) -> Any:
    """Show ``fallback`` while a component inside waits for :func:`use_data`.

    The children stay mounted (hidden) while waiting, so the ones that already
    have their data keep their state.
    """
    waiting, set_waiting = use_state(0)
    browser_only = use_ref(False)
    node = CURRENT.get()
    assert node is not None

    def suspend(task: Any) -> None:
        if task is BROWSER_ONLY:
            # Content left to the browser: the fallback stays until the page is live.
            if not browser_only.current:
                browser_only.current = True
                set_waiting(lambda n: n + 1)

                def release() -> None:
                    browser_only.current = False
                    set_waiting(lambda n: n - 1)

                node.root.on_live(node, release)
            return
        set_waiting(lambda n: n + 1)
        if task is None or task.done():
            set_waiting(lambda n: n - 1)
        else:
            root = node.root
            root.mark_fallback()
            root.when_done(task, lambda _: root.reveal(lambda: set_waiting(lambda n: n - 1)))

    node.suspend = suspend
    hidden = waiting > 0
    node.waiting = hidden
    return [
        fallback if hidden else None,
        html.div(*children, hidden=hidden, style=None if hidden else "display:contents"),
    ]


@component
def Activity(*children: Any, mode: str = "visible") -> Element:
    """Hide ``children`` (``mode="hidden"``) without unmounting them, so their state
    is kept for when they show again: tabs, wizards, a closed side panel.

    As React's ``<Activity>``: while hidden, the effects inside are cleaned up (set
    up again when shown) and updates inside render after everything on screen.
    Hidden content is not in the server's HTML; it renders once the page is live,
    so it is ready when shown."""
    last: Ref[Any] = use_ref(None)  # the children last rendered inside
    node = CURRENT.get()
    assert node is not None
    hidden = mode == "hidden"
    root = node.root
    root.set_hidden(node, hidden)
    if hidden and not root.live:
        root.on_live(node, lambda: root.schedule(node, True))
        return html.div(hidden=True)
    if hidden and last.current is not None and not root.in_low_turn(node) and not _same_children(children, last.current):
        # A render above passed new children: they render in this Activity's own
        # low-priority turn, after what is on screen. Until then the elements from
        # last time stand in, which the reconciler skips as unchanged.
        root.schedule(node, True)
        children = last.current
    last.current = children
    return html.div(*children, hidden=hidden, style=None if hidden else "display:contents")


def _same_children(a: tuple[Any, ...], b: tuple[Any, ...]) -> bool:
    return len(a) == len(b) and all(x is y for x, y in zip(a, b))


@component
def Head(*children: Any) -> None:
    """Put ``<meta>``, ``<link>`` and other tags into the page's ``<head>``, from
    anywhere in the tree, in the first HTML too. They are removed when the
    component unmounts. A ``<title>`` among them sets the page title."""
    node = CURRENT.get()
    assert node is not None
    tags = []
    for child in children:
        if isinstance(child, Element) and child.type is Hoisted:
            child = child.args[0]
        if not isinstance(child, Element):
            continue
        if child.type == "title":
            node.root.set_title(_text(child))
        else:
            tags.append(child)
    node.root.set_head(node, tuple(tags))
    return None


def _text(el: Element) -> str:
    return "".join(str(c) for c in el.children if c is not None and c is not False and c is not True)


@component
def Hoisted(element: Element) -> Any:
    """What ``html.title``, ``html.meta`` and ``html.link`` make: written anywhere in
    the tree, the tag goes into the page's ``<head>`` (the title sets the page
    title), in the first HTML too, as React 19 does. A ``<title>`` inside ``<svg>``
    (a tooltip) and tags with ``itemprop`` (page metadata) stay where they are."""
    node = CURRENT.get()
    assert node is not None
    host = node.parent
    while host is not None and not hasattr(host, "ns"):
        host = host.parent
    if "itemprop" in element.attrs or (host is not None and host.ns == "svg"):
        return element
    if element.type == "title":
        node.root.set_title(_text(element))
    else:
        node.root.set_head(node, (element,))
    return None
