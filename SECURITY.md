# Security

Please report vulnerabilities privately through
[GitHub's security advisories](https://github.com/Kcodess2807/graphsight/security/advisories/new),
not in a public issue. Fixes go into the latest release only.

## What to know when running it

- The viewer listens on `127.0.0.1` only.
- `graphsight-mcp` talks over stdio and opens no port unless you pass `--port`. Then it listens on
  `127.0.0.1` with no login, so any program on your machine can read and write that memory. Web
  pages can't: other hosts and non-JSON requests are refused.
- It sends requests to GitHub, with `GITHUB_TOKEN` or the GitHub CLI's login when there is one, and
  downloads the embedding model and the database's vector extension on first use.
- PR titles, issue text, imported records and remembered facts reach your agent's prompt. On a public repo, strangers
  wrote some of that text, so treat it as untrusted input.
- The web API in `backend/` has no login. Don't put it on a public address with private data.
