# graphsight changelog

## 0.3.5 — 2026-12-23

- Interface polish.
- The README no longer links to a page that was removed.

## 0.3.4 — 2026-12-23

- Fonts ship in the package. Earlier versions loaded them from Google Fonts, so opening
  the viewer made an outside request.

## 0.3.3 — 2026-11-14

- Smaller bundled UI: unused components and the toast library are gone.
- The README no longer promises an execution timeline the viewer doesn't show.

## 0.3.2 — 2026-11-07

- The viewer shows the question, the answer, relation labels on traced edges,
  and node age, and says in words whether each item overlapped the answer.
- Works by keyboard and on phones. A trace with an unknown node type no longer
  blanks the page.
- The run list skips JSON files that aren't viewer traces, such as
  `agent_trace.json`.

## 0.3.0 — 2026-07-26

- Run diff: select two runs in the history view to see what changed in
  retrieval — items only in A / only in B, score deltas, usage changes.
- Server test suite (routes, path-traversal guard, SPA fallback).

## 0.2.0 — 2026-07-25

- History browsing: `graphsight .graphsight/` serves a directory of traces
  as a clickable run list (`/__runs__.json`, `/__run__/<name>`).
- Renders the retrieved-vs-used split from schema 0.2 traces.

## 0.1.x — 2026-07-24

- Initial release: bundled Studio UI + stdlib localhost server;
  `graphsight trace_state.json` opens a trace; `?src=` auto-load;
  drag-and-drop / paste import page.
