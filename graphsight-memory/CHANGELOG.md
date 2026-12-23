# Changelog

## 0.1.3 — 2026-12-23

- A PR that only moves one long-lived branch into another, such as `dev` into `staging`, no longer
  counts as the last change to a file.
- PRs merged outside the default branch say which branch they went into.
- The first load of a big repo is faster. The search index is rebuilt once instead of row by row.

## 0.1.2 — 2026-12-22

- Answers from the newest 20 PRs while the rest load.
- Smaller answers: only the record asked about brings its full text.

## 0.1.1 — 2026-12-22

- Reads the last updated PRs first, so an old PR merged yesterday is no longer missed.

## 0.1.0 — 2026-12-22

- First release: the memory engine, the `graphsight-mcp` server, and records from other systems.
