# MCP-chat

Standalone Python/PySide6 desktop client for LAN Ollama and local STDIO MCP servers. No web backend or database.

## Version 0.4.4

- Ollama model discovery and streaming chat.
- Switching models preserves the visible chat and conversation context; New chat clears both. Reconnecting to an Ollama endpoint still starts a fresh conversation.
- Configurable MCP executable and JSON argument array.
- Persistent MCP session with tool discovery, schema inspection, manual JSON arguments.
- Request/result JSON, elapsed time and server stderr log.
- Blender is the first test target. Revit remains a planned target.
- Model-driven native Ollama tool calling: select the application in the Target dropdown (None or Blender). Selecting an application automatically connects its configured MCP server and exposes its discovered tools. Calls execute automatically without approval dialogs; activity is shown below the target selector. Stop prevents new calls but cannot undo or interrupt an in-flight MCP operation. Advanced settings allow optional per-tool restrictions. Tool-enabled turns use non-streaming model requests; plain chat still streams. Tool rounds continue until a final answer, stop or error. Context size is configurable. Text-only tool results.

## Windows

Requires Python 3.11+, uv/uvx, a reachable Ollama server and (for Blender) the Blender MCP add-on running locally.

Run `install.bat` after updating dependencies, then `start.bat`.
Connect Ollama at the configured address. Select Blender from Target and wait for the connection. For manual diagnostics, open Advanced, choose `get_scene_info`, use arguments `{}`, click Run selected tool. Select None to disconnect.

Application profiles are configured in `mcp_targets.json` (name, command, args). Restart the application after editing the file. Only Blender is shipped as a target. Only launch trusted servers. The Blender server may expose arbitrary Python execution; select only trusted targets, restrict tools in Advanced if needed, and use disposable test projects. Automatic execution can modify or delete data; arbitrary Python tools may also access the local machine. Server stderr is written to local `mcp-server.log` (overwritten on reconnect). Telemetry opt-out environment variable DISABLE_TELEMETRY=true is passed to the subprocess; actual server behavior depends on the package.

Do not expose unauthenticated Ollama or Blender endpoints to the public internet.

## Validation

User confirmed Blender 5.3.1 add-on TCP connectivity and MCP server connection to Blender. Manual get_scene_info round trip confirmed successful on Windows (94 ms, isError=false). User confirmed Nemotron Bolt can issue a scene query; automatic execution without popups is not yet live-tested. Select a tool-capable model, select Blender as the target, then ask what objects are in the scene. Nemotron Bolt is the initial candidate; model support remains to be verified.
