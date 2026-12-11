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
from PySide6.QtCore import QThread, Signal, Qt, QTimer
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QComboBox, QPlainTextEdit, QSplitter, QListWidget, QListWidgetItem, QDialog,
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
                        name, arguments, future, timeout_seconds = item
                        start = time.monotonic()
                        try:
                            if name not in allowed:
                                raise ValueError("Unknown tool: " + name)
                            result = await session.call_tool(name, arguments=arguments,
                                read_timeout_seconds=timedelta(seconds=timeout_seconds))
                            payload = result.model_dump(mode="json", by_alias=True)
                        except Exception as exc:
                            payload = {"isError": True, "error": repr(exc), "client_failure": True}
                        reply = {
                            "tool": name, "elapsed_ms": round((time.monotonic() - start) * 1000),
                            "result": payload,
                        }
                        if future is not None:
                            future.set_result(reply)
                        self.response.emit(reply)


class MCPPanel(QWidget):
    availability_changed = Signal()
    def __init__(self):
        super().__init__()
        self.worker = None
        self.tools = {}
        self.calling = False
        self.chat_locked = False
        self.timeout_seconds = 1800
        self.state = 'offline'
        self.profiles = json.loads(Path(__file__).with_name('mcp_targets.json').read_text(encoding='utf-8'))
        self.target_name = None
        self.switch_pending = False
        layout = QVBoxLayout(self)
        header = QHBoxLayout()
        header.addWidget(QLabel("Target"), 1)
        self.settings_button = QPushButton("Advanced")
        header.addWidget(self.settings_button)
        layout.addLayout(header)
        self.target = QComboBox()
        self.target.addItem("None")
        for profile in self.profiles:
            self.target.addItem(profile["name"])
        layout.addWidget(self.target)
        self.status = QLabel("No target selected")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.connect_button = QPushButton("Retry connection")
        layout.addWidget(self.connect_button)
        self.disconnect_button = QPushButton("Disconnect")
        self.disconnect_button.hide()
        layout.addWidget(QLabel('Activity'))
        self.activity = QPlainTextEdit()
        self.activity.setReadOnly(True)
        self.activity.document().setMaximumBlockCount(300)
        self.activity.setPlaceholderText('Tool calls appear here automatically.')
        layout.addWidget(self.activity, 1)

        self.enabled_tools = QListWidget()
        self.enabled_tools.setToolTip("Optional technical restrictions for the selected target.")
        self.selection_status = QLabel()
        self.enabled_tools.itemChanged.connect(self.update_selection_status)

        self.advanced = QDialog(self)
        self.advanced.setWindowTitle("MCP settings and diagnostics")
        self.advanced.resize(960, 680)
        details = QVBoxLayout(self.advanced)
        config = QHBoxLayout()
        self.command = QLineEdit("uvx")
        self.command.setPlaceholderText("Executable")
        self.args = QLineEdit('["mcp-for-blender"]')
        self.args.setPlaceholderText("Arguments as JSON array")
        config.addWidget(QLabel("Executable"))
        config.addWidget(self.command, 1)
        config.addWidget(QLabel("Arguments"))
        config.addWidget(self.args, 2)
        details.addLayout(config)
        details.addWidget(QLabel("Tools exposed to model (advanced restrictions)"))
        self.enabled_tools.setMaximumHeight(150)
        details.addWidget(self.enabled_tools)
        details.addWidget(self.selection_status)
        details.addWidget(QLabel("Manual tool explorer"))
        self.selector = QComboBox()
        details.addWidget(self.selector)
        split = QSplitter()
        self.schema = QPlainTextEdit()
        self.schema.setReadOnly(True)
        self.arguments = QPlainTextEdit("{}")
        self.arguments.setPlaceholderText("Tool arguments as JSON object")
        split.addWidget(self.schema)
        split.addWidget(self.arguments)
        details.addWidget(split, 1)
        self.execute = QPushButton("Run selected tool")
        details.addWidget(self.execute)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("MCP requests and responses")
        details.addWidget(self.log, 2)
        close = QPushButton("Close")
        close.clicked.connect(self.advanced.hide)
        details.addWidget(close)
        self.settings_button.clicked.connect(self.advanced.show)
        self.connect_button.clicked.connect(self.retry_target)
        self.target.currentIndexChanged.connect(self.change_target)
        self.disconnect_button.clicked.connect(self.disconnect_mcp)
        self.selector.currentTextChanged.connect(self.select_tool)
        self.execute.clicked.connect(self.call_tool)
        self.set_state("offline")

    def retry_target(self):
        if self.target.currentIndex() > 0 and self.state == "offline":
            self.start_target()

    def change_target(self, *_):
        if self.worker and self.worker.isRunning():
            self.switch_pending = True
            self.disconnect_mcp()
        else:
            self.start_target()

    def start_target(self):
        index = self.target.currentIndex()
        if index <= 0:
            self.target_name = None
            self.status.setText("No target selected")
            self.set_state("offline")
            return
        profile = self.profiles[index - 1]
        self.target_name = profile["name"]
        self.activity.clear()
        self.command.setText(profile["command"])
        self.args.setText(json.dumps(profile["args"]))
        self.connect_mcp()

    def target_available(self):
        return self.target.currentIndex() == 0 or self.state == "ready"

    def update_selection_status(self, *_):
        count = sum(self.enabled_tools.item(i).checkState() == Qt.CheckState.Checked
                    for i in range(self.enabled_tools.count()))
        self.selection_status.setText(f"{count} tools enabled for model")

    def note_request(self, request, label="REQUEST"):
        name = request["name"]
        self.append_activity("Running: " + name)
        self.status.setText("Executing " + name)
        self.log_json(label, request)

    @staticmethod
    def append_follow(widget, text):
        widget.appendPlainText(text)
        widget.moveCursor(QTextCursor.MoveOperation.End)
        widget.ensureCursorVisible()
        bar = widget.verticalScrollBar()
        bar.setValue(bar.maximum())
        # Qt can update the scroll range after text layout finishes.
        QTimer.singleShot(0, lambda: bar.setValue(bar.maximum()))

    def append_activity(self, text):
        self.append_follow(self.activity, text)

    def append_log(self, text):
        self.append_follow(self.log, text)

    def log_json(self, label, value):
        self.append_log(label + "\n" + json.dumps(value, indent=2, ensure_ascii=False))

    def set_state(self, state):
        self.state = state
        offline = state == "offline" and not self.chat_locked
        ready = state == "ready" and not self.chat_locked
        self.enabled_tools.setEnabled(ready)
        self.command.setEnabled(offline)
        self.args.setEnabled(offline)
        self.target.setEnabled(not self.chat_locked and state in ("offline", "ready"))
        self.connect_button.setVisible(offline and self.target.currentIndex() > 0)
        self.connect_button.setEnabled(offline and self.target.currentIndex() > 0)
        self.command.setReadOnly(True)
        self.args.setReadOnly(True)
        self.disconnect_button.setEnabled(ready)
        self.selector.setEnabled(ready)
        self.arguments.setEnabled(ready)
        self.execute.setEnabled(ready and bool(self.tools))
        self.availability_changed.emit()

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
        self.update_selection_status()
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
            item.setCheckState(Qt.CheckState.Checked)
            self.enabled_tools.addItem(item)
        self.update_selection_status()
        self.select_tool(self.selector.currentText())
        self.log_json("INITIALIZE / TOOLS LIST", data)
        self.status.setText(f"{self.target_name} connected")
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
        if not self.worker or not self.worker.submit((name, args, None, self.timeout_seconds)):
            self.status.setText("MCP session is unavailable")
            return
        self.calling = True
        self.set_state("busy")
        self.status.setText("Executing " + name)
        self.note_request({"name": name, "arguments": args})

    def on_local_response(self, result):
        self.log_json("LOCAL RESPONSE", result)
        outcome = "Error" if result["result"].get("isError") else "Done"
        self.append_activity(f'{outcome}: {result["tool"]} ({result["elapsed_ms"]} ms)')
        self.status.setText("Tool error" if result["result"].get("isError") else
                            (f"{self.target_name} connected" if self.target_name else "No target selected"))

    def on_response(self, result):
        self.calling = False
        self.log_json("RESPONSE", result)
        outcome = "Error" if result["result"].get("isError") else "Done"
        self.append_activity(f'{outcome}: {result["tool"]} ({result["elapsed_ms"]} ms)')
        self.status.setText("Tool error" if result["result"].get("isError") else "Tool completed")
        self.set_state("ready")

    def on_error(self, message):
        self.append_log("ERROR: " + message)
        self.status.setText("MCP error — see log")
        self.append_activity("MCP connection error")

    def on_finished(self):
        self.calling = False
        self.tools = {}
        self.selector.clear()
        self.enabled_tools.clear()
        self.update_selection_status()
        self.schema.clear()
        self.set_state("offline")
        self.append_log("MCP session closed. Server stderr: " + str(LOG))
        if self.status.text().startswith("MCP error"):
            try:
                self.append_log(LOG.read_text(encoding="utf-8", errors="replace")[-8000:])
            except OSError:
                pass
        else:
            self.status.setText("MCP disconnected")
        worker, self.worker = self.worker, None
        if worker and not self.chat_locked:
            worker.deleteLater()
        if self.switch_pending:
            self.switch_pending = False
            self.start_target()

    def disconnect_mcp(self):
        if self.worker and self.worker.isRunning() and self.worker.submit(None):
            self.set_state("busy")
            self.status.setText("Disconnecting...")

    def can_close(self):
        if self.worker and self.worker.isRunning():
            if self.state == "ready" and not self.chat_locked:
                self.disconnect_mcp()
            self.append_log("Wait for the MCP operation/session to finish, then close again.")
            return False
        return True
