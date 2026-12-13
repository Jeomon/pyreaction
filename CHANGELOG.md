# Changelog

All notable changes to pyreaction are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/). Until 1.0 the API may still change
between minor versions.

## [Unreleased]

### Added

- Interruptible transition renders: `use_state` and `use_reducer` queue updates by
  priority, so an urgent render skips a pending transition update and the
  transition replays it in order. After a transition pass over 5 ms, the next one
  renders as a draft in slices, held back from the browser and thrown away (the
  tree, hooks and queues put back) if an event arrives, then rendered again. Drafts are used only when that pass rendered
  more than 8 components: a draft yields between components, so one large
  component cannot be interrupted and journaling would only slow it.
- Benchmarks: `benchmarks/bench.py` also measures first HTML, the snapshot a
  connecting browser gets, bytes on the wire, many small components, debug-mode
  mount, memory per open page, and how soon an urgent update goes out during a
  long transition. New `benchmarks/load.py` (concurrent pages on a real server) and
  `benchmarks/reconnect.py` (a `reaction dev` restart).
  The urgent-update case now includes the same 10,000 rows through
  `VirtualList`, and the long-lists docs say when to use it.
- `postpone()`: leaves a component out of a `prerender` shell, so the static page
  has a hole (the nearest `Suspense` fallback) that the live page fills. On a normal
  request it does nothing. `create_app(shells=prerender(app, live=True))` serves
  the saved pages without rendering them; their live connection adopts the HTML and
  streams the holes in as updates. `shells` also takes the folder `prerender(out_dir=...)`
  wrote.
- Selective hydration: a streamed page goes live as soon as its WebSocket
  connects, not once its slowest `Suspense` boundary has loaded. Sections still
  loading arrive over the connection, so the page takes clicks meanwhile. A
  browser without JavaScript still gets every section in the HTML.
- `Activity` as React's: while hidden, the effects inside are cleaned up (and set
  up again when shown), updates inside render after everything on screen, and
  hidden content is left out of the server's HTML and rendered once the page is live.
- Custom elements (tags with a dash) get values as they are, set as properties for
  lists, dicts and booleans, and their events by the name written
  (`on_sl_change` listens to `sl-change`); a `CustomEvent`'s `detail` arrives as
  `e.detail`. `unmanaged=True` leaves an element's contents to another library.
  `window.pyreaction` gives scripts `static`, `url()` and `emit()`.
- A component inspector in debug mode: Alt+Shift+I (or `pyreaction.inspect()` in
  the browser console) shows the component tree with each component's key,
  props, hooks and render count, updated as the page changes; hovering one
  outlines its elements. It is off outside debug mode, since it shows server state.
- `memo(compare=fn)`, as React's `memo(type, compare)`; Fragment refs
  (`fragment(..., ref=r)` with `focus()`, `focus_last()`, `blur()`,
  `scroll_into_view()`, `get_client_rects()`); `on_caught_error` and
  `on_recoverable_error`; `suspense_throttle` (300 ms, as React), so Suspense
  sections loading close together show at once; `ViewTransition` classes
  (`enter`, `exit`, `update`, `share`, `default`), set as `view-transition-class`.
- A live page whose renders are slow renders them in a worker thread; updates from
  transitions and `use_deferred_value` go out after the urgent ones.

### Changed

- On a custom element, `on_change` listens to its own `change` event (not `input`),
  and values are no longer turned into text in Python.
- `ViewTransition` animates only updates from transitions, deferred values,
  Suspense reveals, or ones that call `add_transition_type`, as in React; other
  updates apply at once.
- `use_effect_event`'s function raises when called during rendering, as in React.
- A page's first render (and its HTML) runs in a worker thread when `threaded`, so
  a large page no longer holds up the other pages on the event loop: while a
  10,000-row page renders, the loop's longest pause drops from about 67 ms to
  about 19 ms. A path that rendered in under 5 ms last time stays on the loop.
  Components may now render in a thread other than the event loop's; asyncio work
  they start (`cache`, `use`, `use_data`, `lazy`) is handed to the loop.

### Performance

- Text that only grew (a reply streamed token by token) is sent as the added part:
  a 20 KiB reply in 5,000 tokens sends 0.2 MiB instead of 47.9 MiB.
- Moves and inserts in long lists sync only the changed middle: on 10,000 rows,
  inserting at the top takes 11.5 ms instead of 16.7 ms, shuffling 19 ms instead of 24.5 ms.
- A mounted page no longer keeps the elements it rendered: each HTML node keeps
  its attributes, events and children, and a serial number to recognise an
  unchanged element. A 10,000-row page holds about 16.2 MB on the server, from
  19.9 MB; update times are unchanged.

### Fixed

- A ref's `focus()` or `blur()` called from an event handler did nothing: the
  browser put the focus back where it was before the update (a regression in
  0.1.0, from keeping the focus when a list reorders).
- An error in a page's first render made `on_error` itself fail (`NameError`), so
  the handler never saw it.

## [0.1.0] - 2026-11-20

The first public version.

### Added

- React's component model in Python: components, hooks (`use_state`,
  `use_reducer`, `use_effect`, `use_memo`, `use_ref`, `use_context` and the rest),
  keys, context, error boundaries, Suspense, portals, refs, `StrictMode`, and
  React 19's form actions, `use_optimistic`, `use`, `cache`, resource hints and
  `ViewTransition`.
- Server rendering: every URL returns HTML with its data; Suspense content streams
  into the same response; the live page adopts the HTML instead of redrawing it.
- Live updates over a WebSocket: the server diffs the tree and sends DOM
  operations. Pages reconnect by themselves and resume with their state.
- `VirtualList`, and stores shared across pages (`Store`, `use_page_store`,
  `use_store` with selectors; `RedisBackend` for several workers).
- Integrations: mount in FastAPI (with `Depends` and `@page` routes), wrap Django
  or Flask, render components from Jinja templates.
- JavaScript interop: `js()` handlers, `js_component` and
  `js_component_from_string`, element methods called from Python, event
  properties read on demand.
- `reaction.testing`: render components against a fake DOM, or serve them to a
  real browser.
- The `reaction` command: `init`, `dev` and `run`.

### Changed

- One native event that reaches several elements' handlers (a button inside a
  clickable card) is sent as one message: the handlers run in order and the page
  renders once, as in React. A later handler sees the state from before the event;
  use the function form, `set_n(lambda n: n + 1)`, to build on an earlier one.
- A `style` given as a dict updates only the properties that changed, so styles a
  script set on the element stay.
- A controlled input shows the server's value once it has handled an edit, so a
  handler that rejects a keystroke undoes it.
- `max_pending_ops` counts only updates queued behind the one being sent, so a
  single large render (10,000 new rows) is always delivered.

### Fixed

- A page whose single render exceeded `max_pending_ops` reconnected forever.
- A memo component given elements in a tuple prop kept stale event handlers.
- Streamed pages rendered and loaded their data a second time when the browser
  connected.
- The focused input lost its focus and selection when its list was reordered.
- Removing `margin` and adding `margin-top` in one update lost `margin-top`.

### Performance

Measured on a 10,000-row table (`benchmarks/bench.py`); see the commit history
for each change and its numbers.

- Page loads: about 82 ms to serve, from about 170 ms; about 20 MB of server
  memory per page, from about 29 MB.
- The browser's first message after loading a page is a compact form (node ids,
  a checksum, listeners) when the server kept the render that made the HTML.
- The client script and the page's first images are preloaded from `<head>`, and
  a `Link` header lists them for CDNs that send 103 Early Hints.
- A streamed page opens its WebSocket from its first chunk, and a Suspense
  section's stylesheet arrives with it.
- Faster diffing, unmounting and HTML rendering (selecting one row: 12 to 7.6 ms;
  removing the first row: 19 to 9 ms; HTML: 16 to 10 ms).

[Unreleased]: https://github.com/Jeomon/pyreaction/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/Jeomon/pyreaction/releases/tag/v0.1.0
