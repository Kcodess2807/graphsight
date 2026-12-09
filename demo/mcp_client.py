"""Talk to the running MCP server the way an IDE agent does: list its tools, call two.
Start the API first (cd backend; python -m uvicorn api:app --port 8000), then:

    python demo/mcp_client.py
    python demo/mcp_client.py http://127.0.0.1:8000/mcp/mcp
"""

import asyncio
import json
import sys

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000/mcp/mcp"


def show(result, keep: int = 900) -> None:
    text = result.content[0].text if result.content else "{}"
    try:
        text = json.dumps(json.loads(text), indent=2)
    except ValueError:
        pass
    print(text[:keep] + ("\n  ..." if len(text) > keep else ""))


async def main() -> None:
    async with streamablehttp_client(URL) as (read, write, _), ClientSession(read, write) as s:
        await s.initialize()
        tools = (await s.list_tools()).tools
        print(f"{len(tools)} tools at {URL}:")
        for t in tools:
            print(f"  {t.name:<16}{(t.description or '').strip().splitlines()[0][:90]}")

        print("\n--- find_entity('PR #14299')")
        show(await s.call_tool("find_entity", {"name": "PR #14299", "limit": 3}))

        print("\n--- trace_impact('tests/test_titles.py', max_hops=2)")
        show(await s.call_tool("trace_impact", {"entity_name": "tests/test_titles.py", "max_hops": 2}))


if __name__ == "__main__":
    asyncio.run(main())
