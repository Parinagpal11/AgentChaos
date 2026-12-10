"""Run the demo ticket desk as a stdio MCP server: `python -m demo.sample_tools`."""

from demo.sample_tools.server import build_server

build_server().run(transport="stdio")
