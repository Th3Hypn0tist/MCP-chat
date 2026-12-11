"""Standalone MCP tool explorer and shared session."""
import asyncio
import json
import os
import shutil
import time
from datetime import timedelta
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from PySide6.QtCore import QThread, Signal, Qt
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QComboBox, QPlainTextEdit, QMessageBox, QSplitter, QListWidget, QListWidgetItem,
)

LOG = Path(__file__).with_name("mcp-server.log")


class MCPWorker(QThread):
    discovered = Signal(object)
    response = Signal(object)
    failed = Signal(str)

    def __init__(self, command, args, parent=None):
        super().__init__(parent)
        self.command, self.args = command, args
        self.loop = None
        self.queue = None

    def submit(self, item):
        if self.loop is None or self.queue is None:
            return False
        try:
            self.loop.call_soon_threadsafe(self.queue.put_nowait, item)
            return True
        except RuntimeError:
            return False

    def run(self):
        try:
            asyncio.run(self.session_loop())
        except Exception as exc:
            self.failed.emit(repr(exc))
        finally:
            self.loop = None
            self.queue = None

    async def session_loop(self):
        command = shutil.which(self.command) or self.command
        # Preserve PATH and other Windows environment variables for uvx.
        params = StdioServerParameters(
            command=command, args=self.args,
            env={**os.environ, "DISABLE_TELEMETRY": "true"},
        )
        self.loop = asyncio.get_running_loop()
        self.queue = asyncio.Queue()
        with LOG.open("w", encoding="utf-8") as stderr:
            async with stdio_client(params, errlog=stderr) as (read, write):
                async with ClientSession(
                    read, write, read_timeout_seconds=timedelta(seconds=90)
                ) as session:
                    info = await session.initialize()
                    tools = []
                    cursor = None
                    seen = set()
                    while True:
                        page = await session.list_tools(cursor=cursor)
                        tools.extend(t.model_dump(mode="json", by_alias=True) for t in page.tools)
                        cursor = page.nextCursor
                        if not cursor:
                            break
                        if cursor in seen:
                            raise RuntimeError("Repeated MCP pagination cursor")
                        seen.add(cursor)
                    self.discovered.emit({
                        "initialize": info.model_dump(mode="json", by_alias=True),
                        "tools": tools,
                    })
                    allowed = {t["name"] for t in tools}
                    while True:
                        item = await self.queue.get()
                        if item is None:
                            break
                        name, arguments, *extra = item
                        start = time.monotonic()
                        try:
                            if name not in allowed:
                                raise ValueError("Unknown tool: " + name)
                            result = await session.call_tool(name, arguments=arguments)
                            payload = result.model_dump(mode="json", by_alias=True)
                        except Exception as exc:
                            payload = {"isError": True, "error": repr(exc)}
                        reply = {
                            "tool": name, "elapsed_ms": round((time.monotonic() - start) * 1000),
                            "result": payload,
                        }
                        if extra:
                            extra[0].set_result(reply)
                        self.response.emit(reply)


class MCPPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.worker = None
        self.tools = {}
        self.calling = False
        self.chat_locked = False
        self.state = 'offline'
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("MCP | Manual tool explorer"))
        row = QHBoxLayout()
        self.command = QLineEdit("uvx")
        self.command.setPlaceholderText("Executable")
        self.args = QLineEdit('["mcp-for-blender"]')
        self.args.setPlaceholderText("Arguments as JSON array")
        self.connect_button = QPushButton("Connect MCP")
        self.disconnect_button = QPushButton("Disconnect")
        for w in (self.command, self.args, self.connect_button, self.disconnect_button):
            row.addWidget(w)
        layout.addLayout(row)
        self.status = QLabel("MCP disconnected")
        layout.addWidget(self.status)
        self.selector = QComboBox()
        layout.addWidget(self.selector)
        layout.addWidget(QLabel('Tools exposed to model (opt-in)'))
        self.enabled_tools = QListWidget()
        self.enabled_tools.setMaximumHeight(120)
        layout.addWidget(self.enabled_tools)
        split = QSplitter()
        self.schema = QPlainTextEdit()
        self.schema.setReadOnly(True)
        self.arguments = QPlainTextEdit("{}")
        self.arguments.setPlaceholderText("Tool arguments as JSON object")
        split.addWidget(self.schema)
        split.addWidget(self.arguments)
        layout.addWidget(split)
        self.execute = QPushButton("Run selected tool")
        layout.addWidget(self.execute)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("MCP requests and responses")
        layout.addWidget(self.log, 2)
        self.connect_button.clicked.connect(self.connect_mcp)
        self.disconnect_button.clicked.connect(self.disconnect_mcp)
        self.selector.currentTextChanged.connect(self.select_tool)
        self.execute.clicked.connect(self.call_tool)
        self.set_state("offline")

    def log_json(self, label, value):
        self.log.appendPlainText(label + "\n" + json.dumps(value, indent=2, ensure_ascii=False))

    def set_state(self, state):
        self.state = state
        offline = state == "offline" and not self.chat_locked
        ready = state == "ready" and not self.chat_locked
        self.enabled_tools.setEnabled(ready)
        self.command.setEnabled(offline)
        self.args.setEnabled(offline)
        self.connect_button.setEnabled(offline)
        self.disconnect_button.setEnabled(ready)
        self.selector.setEnabled(ready)
        self.arguments.setEnabled(ready)
        self.execute.setEnabled(ready and bool(self.tools))

    def connect_mcp(self):
        try:
            args = json.loads(self.args.text())
            if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
                raise ValueError("Arguments must be an array of strings")
            command = self.command.text().strip()
            if not command:
                raise ValueError("Executable is required")
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.tools = {}
        self.selector.clear()
        self.enabled_tools.clear()
        self.schema.clear()
        self.set_state("busy")
        self.status.setText("Starting MCP server...")
        self.log_json("START", {"command": command, "args": args})
        self.worker = MCPWorker(command, args, self)
        self.worker.discovered.connect(self.on_discovered)
        self.worker.response.connect(self.on_response)
        self.worker.failed.connect(self.on_error)
        self.worker.finished.connect(self.on_finished)
        self.worker.start()

    def on_discovered(self, data):
        self.tools = {t["name"]: t for t in data["tools"]}
        self.selector.addItems(self.tools.keys())
        self.enabled_tools.clear()
        for name in sorted(self.tools):
            item = QListWidgetItem(name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            self.enabled_tools.addItem(item)
        self.select_tool(self.selector.currentText())
        self.log_json("INITIALIZE / TOOLS LIST", data)
        self.status.setText(f"MCP connected | {len(self.tools)} tools")
        self.set_state("ready")

    def selected_tools(self):
        if self.state != 'ready' or not self.worker or not self.worker.isRunning():
            return []
        return [self.tools[item.text()] for i in range(self.enabled_tools.count())
                if (item := self.enabled_tools.item(i)).checkState() == Qt.CheckState.Checked]

    def lock_for_chat(self, locked):
        self.chat_locked = locked
        self.set_state(self.state)

    def select_tool(self, name):
        tool = self.tools.get(name)
        self.schema.setPlainText(json.dumps(tool, indent=2, ensure_ascii=False) if tool else "")
        self.arguments.setPlainText("{}")

    def call_tool(self):
        name = self.selector.currentText()
        if name not in self.tools or self.calling:
            return
        try:
            args = json.loads(self.arguments.toPlainText())
            if not isinstance(args, dict):
                raise ValueError("Tool arguments must be a JSON object")
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        answer = QMessageBox.question(
            self, "Approve MCP call",
            f"Execute {name}?\n\n{json.dumps(args, indent=2, ensure_ascii=False)}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        if not self.worker or not self.worker.submit((name, args)):
            self.status.setText("MCP session is unavailable")
            return
        self.calling = True
        self.set_state("busy")
        self.status.setText("Executing " + name)
        self.log_json("REQUEST", {"name": name, "arguments": args})

    def on_response(self, result):
        self.calling = False
        self.log_json("RESPONSE", result)
        self.status.setText("Tool error" if result["result"].get("isError") else "Tool completed")
        self.set_state("ready")

    def on_error(self, message):
        self.log.appendPlainText("ERROR: " + message)
        self.status.setText("MCP error — see log")

    def on_finished(self):
        self.calling = False
        self.tools = {}
        self.selector.clear()
        self.schema.clear()
        self.set_state("offline")
        self.log.appendPlainText("MCP session closed. Server stderr: " + str(LOG))
        if self.status.text().startswith("MCP error"):
            try:
                self.log.appendPlainText(LOG.read_text(encoding="utf-8", errors="replace")[-8000:])
            except OSError:
                pass
        else:
            self.status.setText("MCP disconnected")
        worker, self.worker = self.worker, None
        if worker:
            worker.deleteLater()

    def disconnect_mcp(self):
        if self.worker and self.worker.isRunning() and self.worker.submit(None):
            self.set_state("busy")
            self.status.setText("Disconnecting...")

    def can_close(self):
        if self.worker and self.worker.isRunning():
            if self.disconnect_button.isEnabled():
                self.disconnect_mcp()
            self.log.appendPlainText("Wait for the MCP operation/session to finish, then close again.")
            return False
        return True
