# MPC-chat

Standalone Python desktop client for a LAN-hosted Ollama instance and MCP tools. Revit is the first planned MCP target; the chat client is application-independent.

## Version 0.1.0 — Ollama chat

Requires Python 3.11+ on Windows and a reachable Ollama server. No local Ollama installation, web backend, or database is required.

1. Run `install.bat` once.
2. Run `start.bat`.
3. Enter the Ollama server URL, e.g. `http://192.168.0.18:11434`, then click Connect.
4. Select an installed model and send a message.

The client uses Ollama's native `/api/tags` and streaming `/api/chat` endpoints. Configuration is stored locally in `config.json` (ignored by Git). Conversation history is held in memory; changing server or model starts a new conversation.

## Next step

Add an MCP client with tool discovery, explicit per-tool activation, manual calls, call approval, and a request/result monitor. Revit integration is not included in 0.1.0.

Use a trusted LAN: Ollama's local HTTP API does not provide authentication by default. Do not expose it directly to the internet.

## Validation

Live testing requires the target Windows machine and Ollama server. Revit integration is not yet validated.
