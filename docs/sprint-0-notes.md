# Sprint 0 notes

Date: 2026-12-08

## Outcome

Exit criterion met: a pass-through proxy forwards tool calls from a test
client to a test server, in-process (tests) and over Streamable HTTP (spike).

## What was checked against the MCP Python SDK

Verified by installing `mcp==2.3.0` and running code, not from memory.

| Question | Finding |
| --- | --- |
| Package and version | `mcp` 2.3.0 on PyPI. The v2 API differs from v1 tutorials. |
| Transport to proxy | Streamable HTTP, endpoint path `/mcp`. |
| Server side of the proxy | Low-level `mcp.server.Server`. Handlers are constructor arguments (`on_list_tools`, `on_call_tool`) with the shape `async (ctx, params) -> result`. |
| Client side of the proxy | `mcp.Client(target)`, where target is a URL or an in-process server object. |
| Serving over HTTP | `server.streamable_http_app()` returns an ASGI app for uvicorn. |
| Upstream connection lifetime | Opened in the server `lifespan`, reached in handlers as `ctx.lifespan_context`. |
| Tool errors | A tool that raises comes back as a result with `is_error=True`; the proxy returns it unchanged. |
| Structured output | The demo tools must be annotated `dict[str, Any]`, not bare `dict`, to get `structured_content`. |

## Decisions

- The upstream client is created with `cache=None`. In 2.x the client caches
  cacheable responses by default, which would hide injected faults.
- Packages live under one `agentchaos/` package instead of top-level
  `proxy/`, `grader/` and so on, so imports cannot collide with other
  libraries.
- `build_proxy(upstream, observer=...)` takes an async observer that receives
  one `ToolCallRecord` per call. Sprint 1 tracing plugs in there.
- Python floor is 3.10 (what the SDK needs), not 3.12.

## Open questions for Sprint 1

- Over HTTP, is the server `lifespan` entered once per app or once per client
  session? This decides whether `seq` is per run or global.
- Which agents under test speak the 2.x protocol revision? Check before
  picking the two open-source agents for Sprint 4.
- `tools/list` pagination and `meta` on calls are forwarded only partly
  (`cursor` yes, `meta` no). Fine for the demo tools; revisit for real ones.
