# MCP-chat

Standalone Python/PySide6 desktop client for LAN Ollama and local STDIO MCP servers. No web backend or database.

## Version 0.2.1

- Ollama model discovery and streaming chat.
- Switching models preserves the visible chat and conversation context; New chat clears both. Reconnecting to an Ollama endpoint still starts a fresh conversation.
- Configurable MCP executable and JSON argument array.
- Persistent MCP session with tool discovery, schema inspection, manual JSON arguments and explicit approval for each call.
- Request/result JSON, elapsed time and server stderr log.
- Blender is the first test target. Revit remains a planned target.
- Chat and manual MCP tools are independent. Model-driven tool calling is not implemented yet.

## Windows

Requires Python 3.11+, uv/uvx, a reachable Ollama server and (for Blender) the Blender MCP add-on running locally.

Run `install.bat` after updating dependencies, then `start.bat`.
Connect Ollama at the configured address. Connect MCP using executable `uvx` and arguments `["mcp-for-blender"]`. Choose `get_scene_info`, use arguments `{}`, click Run selected tool and approve the call. Inspect the response. Disconnect MCP before closing.

The executable and arguments are editable to support other STDIO MCP servers. Only launch trusted servers. The Blender server may expose arbitrary Python execution; review all calls before approval. Server stderr is written to local `mcp-server.log` (overwritten on reconnect). Telemetry opt-out environment variable DISABLE_TELEMETRY=true is passed to the subprocess; actual server behavior depends on the package.

Do not expose unauthenticated Ollama or Blender endpoints to the public internet.

## Validation

User confirmed Blender 5.3.1 add-on TCP connectivity and MCP server connection to Blender. This desktop MCP client and full protocol round trip require live testing on Windows. The next step is explicit tool selection and Qwen tool calling.
