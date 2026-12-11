"""Ollama native tool calling over an existing MCP session."""
import json
from concurrent.futures import Future
from threading import Event
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from http_errors import describe_http_error

from PySide6.QtCore import QThread, Signal

def ollama_tools(tools):
    return [{"type": "function", "function": {
        "name": t["name"], "description": t.get("description") or "",
        "parameters": t["inputSchema"],
    }} for t in tools]


def tool_content(result):
    # Text-only demo: never send binary/base64 MCP content to a text model.
    text = [c.get("text", "") for c in result.get("content", [])
            if c.get("type") == "text"]
    data = {"isError": bool(result.get("isError")), "text": text}
    if result.get("error"):
        data["error"] = result["error"]
    if any(c.get("type") != "text" for c in result.get("content", [])):
        data["notice"] = "Non-text MCP content omitted."
    if not text and result.get("structuredContent") is not None:
        data["notice"] = "Structured-only content omitted in this text-only demo."
    return json.dumps(data, ensure_ascii=False)


class ToolWorker(QThread):
    chunk = Signal(str)
    result = Signal(object)
    failed = Signal(str)
    approval = Signal(object)
    request_log = Signal(object)

    def __init__(self, url, model, history, tools, mcp_worker, num_ctx=16384):
        super().__init__()
        self.url = url
        self.model = model
        self.num_ctx = num_ctx
        self.messages = list(history)
        self.tools = ollama_tools(tools)
        self.allowed = {t["name"] for t in tools}
        self.mcp_worker = mcp_worker
        self.stop_requested = Event()

    def stop(self):
        self.stop_requested.set()

    def request_model(self):
        payload = {"model": self.model, "messages": self.messages,
                   "tools": self.tools, "stream": False,
                   "options": {"num_ctx": self.num_ctx}}
        request = Request(self.url + "/api/chat", data=json.dumps(payload).encode(),
                          headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=300) as response:
                data = json.load(response)
        except HTTPError as exc:
            raise RuntimeError(describe_http_error(exc)) from exc
        if data.get("error"):
            raise RuntimeError(data["error"])
        return data["message"]

    def add_tool_result(self, name, content):
        self.messages.append({"role": "tool", "tool_name": name, "content": content})

    def run(self):
        received = False
        try:
            while not self.stop_requested.is_set():
                message = self.request_model()
                received = True
                calls = message.get("tool_calls") or []
                content = message.get("content") or ""
                self.messages.append(message)
                if content:
                    self.chunk.emit(content + ("\n" if calls else ""))
                if not calls:
                    self.result.emit(self.messages)
                    return
                stopped = self.stop_requested.is_set()
                for call in calls:
                    function = call.get("function") or {}
                    name = function.get("name") or ""
                    args = function.get("arguments")
                    try:
                        if isinstance(args, str):
                            args = json.loads(args)
                        if stopped or self.stop_requested.is_set():
                            stopped = True
                            raise ValueError("Not executed: turn stopped")
                        if name not in self.allowed or not isinstance(args, dict):
                            raise ValueError("Tool not enabled or invalid arguments")
                        approval = Future()
                        self.approval.emit({"name": name, "arguments": args, "future": approval})
                        if not approval.result():
                            stopped = True
                            raise ValueError("User declined the tool call")
                        if self.stop_requested.is_set():
                            stopped = True
                            raise ValueError("Not executed: turn stopped")
                        future = Future()
                        self.request_log.emit({"name": name, "arguments": args})
                        if not self.mcp_worker.submit((name, args, future)):
                            stopped = True
                            raise RuntimeError("MCP session unavailable")
                        try:
                            reply = future.result(timeout=110)
                        except Exception:
                            stopped = True
                            raise RuntimeError("MCP response unavailable; execution status unknown")
                        self.add_tool_result(name, tool_content(reply["result"]))
                    except Exception as exc:
                        self.add_tool_result(name, json.dumps({"isError": True, "error": str(exc)}))
                        self.chunk.emit("\n[Tool: " + name + " — " + str(exc) + "]\n")
                if stopped:
                    self.chunk.emit("\n[Tool turn stopped.]\n")
                    self.result.emit(self.messages)
                    return
            self.chunk.emit("\n[Tool turn stopped.]\n")
            self.result.emit(self.messages if received else self.messages[:-1])
        except Exception as exc:
            self.failed.emit(str(exc))
            # Retain tool history if the model responded; discard an initially rejected turn.
            self.result.emit(self.messages if received else self.messages[:-1])
