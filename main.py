import json
import sys
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from http_errors import describe_http_error
from PySide6.QtCore import QThread, Signal, Qt, QTime
from PySide6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout,
    QLineEdit, QPushButton, QComboBox, QPlainTextEdit, QLabel, QSpinBox, QTextEdit, QTimeEdit, QCheckBox)

from mcp_panel import MCPPanel
from reference_panel import ReferencePanel
from tool_chat import ToolWorker
from PySide6.QtWidgets import QSplitter
from PySide6.QtGui import QTextCursor, QTextCharFormat, QFont

CONFIG = Path(__file__).with_name("config.json")

class PromptInput(QLineEdit):
    """Shell-style recall of submitted prompts, local to this session."""

    def __init__(self):
        super().__init__()
        self.prompts = []
        self.position = 0
        self.draft = ""

    def remember(self, text):
        self.prompts.append(text)
        self.position = len(self.prompts)
        self.draft = ""

    def keyPressEvent(self, event):
        key = event.key()
        if event.modifiers() == Qt.KeyboardModifier.NoModifier:
            if key == Qt.Key.Key_Up:
                if self.position == len(self.prompts):
                    self.draft = self.text()
                if self.position > 0:
                    self.position -= 1
                    self.setText(self.prompts[self.position])
                    self.end(False)
                event.accept()
                return
            if key == Qt.Key.Key_Down:
                if self.position < len(self.prompts):
                    self.position += 1
                    self.setText(self.prompts[self.position]
                                 if self.position < len(self.prompts) else self.draft)
                    self.end(False)
                event.accept()
                return
        super().keyPressEvent(event)


class Worker(QThread):
    chunk = Signal(str)
    result = Signal(object)
    failed = Signal(str)

    def __init__(self, url, payload=None, timeout_seconds=1800):
        super().__init__()
        self.url = url
        self.payload = payload
        self.timeout_seconds = timeout_seconds

    def run(self):
        try:
            if self.payload is None:
                with urlopen(self.url + "/api/tags", timeout=15) as response:
                    self.result.emit(json.load(response))
                return
            request = Request(self.url + "/api/chat",
                data=json.dumps(self.payload).encode(),
                headers={"Content-Type": "application/json"})
            parts = []
            done = False
            with urlopen(request, timeout=self.timeout_seconds) as response:
                for line in response:
                    item = json.loads(line)
                    if item.get("error"):
                        raise RuntimeError(item["error"])
                    text = item.get("message", {}).get("content", "")
                    if text:
                        parts.append(text)
                        self.chunk.emit(text)
                    if item.get("done"):
                        done = True
                        break
            if not done:
                raise RuntimeError("Incomplete Ollama response")
            self.result.emit("".join(parts))
        except HTTPError as exc:
            self.failed.emit(describe_http_error(exc))
        except Exception as exc:
            self.failed.emit(str(exc))

class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("MCP-chat | 0.7.8")
        self.resize(1400, 800)
        self.worker = None
        self.chat_busy = False
        self.connected_url = None
        self.capabilities = {}
        try:
            config = json.loads(CONFIG.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            config = {}
        self.preferred = config.get("model", "qwen3:8b")
        self.url = QLineEdit(config.get("url", "http://192.168.0.18:11434"))
        self.connect_button = QPushButton("Connect")
        self.model = QComboBox()
        self.roles = json.loads(Path(__file__).with_name('roles.json').read_text(encoding='utf-8'))
        self.role = QComboBox()
        for entry in self.roles:
            self.role.addItem(entry['name'], entry['id'])
        self.role.setCurrentIndex(max(0, self.role.findData(config.get('role', 'blender-python'))))
        self.context = QSpinBox()
        self.context.setRange(2048, 262144)
        self.context.setSingleStep(2048)
        self.context.setValue(int(config.get("num_ctx", 16384)))
        self.context.setToolTip("Ollama context length in tokens; larger values require more memory.")
        self.timeout = QTimeEdit()
        self.timeout.setDisplayFormat("HH:mm")
        self.timeout.setMinimumTime(QTime(0, 1))
        self.timeout.setMaximumTime(QTime(23, 59))
        minutes = max(1, min(1439, int(config.get("timeout_seconds", 1800)) // 60))
        self.timeout.setTime(QTime(minutes // 60, minutes % 60))
        self.timeout.setToolTip("Timeout per request, hours:minutes (not total task duration)")
        self.status = QLabel("Disconnected")
        self.chat = QTextEdit()
        self.chat.setAcceptRichText(False)
        self.chat.setReadOnly(True)
        self.input = PromptInput()
        self.input.setPlaceholderText("Message... (Up/Down: prompt history)")
        self.send = QPushButton("Send")
        self.refine = QCheckBox("Refine loop")
        self.refine.setToolTip("Continuously compare the Blender viewport with references and refine until Stop")
        self.stop_button = QPushButton("Stop")
        self.stop_button.hide()
        self.clear = QPushButton("New chat")
        self.send.setEnabled(False)
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(self.url, 1)
        top.addWidget(self.connect_button)
        top.addWidget(self.clear)
        layout.addLayout(top)
        model_row = QHBoxLayout()
        model_row.addWidget(QLabel("Model"))
        model_row.addWidget(self.model, 1)
        model_row.addWidget(QLabel("Context"))
        model_row.addWidget(self.context)
        layout.addLayout(model_row)
        role_row = QHBoxLayout()
        role_row.addWidget(QLabel('Role'))
        role_row.addWidget(self.role, 1)
        role_row.addWidget(QLabel('Timeout'))
        role_row.addWidget(self.timeout)
        layout.addLayout(role_row)
        layout.addWidget(self.status)
        self.mcp_panel = MCPPanel()
        self.mcp_panel.timeout_seconds = self.timeout_seconds()
        self.timeout.timeChanged.connect(self.update_timeout)
        self.mcp_panel.availability_changed.connect(self.refresh_send)
        split = QSplitter()
        split.addWidget(self.chat)
        self.references = ReferencePanel()
        side = QSplitter(Qt.Orientation.Vertical)
        side.addWidget(self.mcp_panel)
        side.addWidget(self.references)
        side.setSizes([450, 300])
        split.addWidget(side)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 1)
        split.setSizes([1100, 270])
        layout.addWidget(split, 1)
        bottom = QHBoxLayout()
        bottom.addWidget(self.input)
        bottom.addWidget(self.refine)
        bottom.addWidget(self.send)
        bottom.addWidget(self.stop_button)
        layout.addLayout(bottom)
        self.connect_button.clicked.connect(self.connect_server)
        self.send.clicked.connect(self.send_message)
        self.stop_button.clicked.connect(self.stop_tool_turn)
        self.input.returnPressed.connect(self.send_message)
        self.clear.clicked.connect(self.reset_chat)
        self.url.textChanged.connect(self.invalidate)
        self.setStyleSheet("QWidget {background:#17191d;color:#e5e7eb;font-size:14px;} QLineEdit,QPlainTextEdit,QTextEdit,QComboBox,QListWidget,QTimeEdit {background:#22262c;border:1px solid #454b54;padding:8px;} QPushButton {background:#343b45;padding:8px;border:1px solid #515966;} QPushButton:disabled {color:#777;}")

    def timeout_seconds(self):
        value = self.timeout.time()
        return value.hour() * 3600 + value.minute() * 60

    def update_timeout(self, *_):
        self.mcp_panel.timeout_seconds = self.timeout_seconds()

    def invalidate(self):
        self.connected_url = None
        self.send.setEnabled(False)
        self.status.setText("Disconnected")

    def reset_chat(self, *_):
        self.chat.clear()

    def refresh_send(self):
        self.send.setEnabled(not self.chat_busy and bool(self.connected_url)
                             and bool(self.model.currentText()) and self.mcp_panel.target_available())

    def busy(self, state):
        self.chat_busy = state
        if not state:
            self.stop_button.hide()
        for widget in (self.url, self.connect_button, self.model, self.clear, self.context, self.role, self.timeout, self.refine):
            widget.setEnabled(not state)
        self.refresh_send()
        self.mcp_panel.lock_for_chat(state)
        self.references.setEnabled(not state)

    def connect_server(self):
        self.invalidate()
        self.busy(True)
        self.status.setText("Connecting...")
        self.worker = Worker(self.url.text().strip().rstrip("/"))
        self.worker.result.connect(self.connected)
        self.worker.failed.connect(self.error)
        self.worker.finished.connect(lambda: self.busy(False))
        self.worker.start()

    def connected(self, data):
        self.capabilities.clear()
        self.model.clear()
        self.model.addItems(sorted((m["name"] for m in data.get("models", [])), key=str.casefold))
        index = self.model.findText(self.preferred)
        if index >= 0:
            self.model.setCurrentIndex(index)
        self.connected_url = self.url.text().strip().rstrip("/")
        self.reset_chat()
        self.status.setText(f"Connected | {self.model.count()} models")

    def error(self, message):
        self.status.setText("Error: " + message)
        self.append_chunk("\n[Error] " + message)

    def model_vision(self, name):
        # Ollama reports model capabilities through /api/show.
        key = (self.connected_url, name)
        if key not in self.capabilities:
            try:
                request = Request(self.connected_url + "/api/show",
                    data=json.dumps({"model": name}).encode(),
                    headers={"Content-Type": "application/json"})
                with urlopen(request, timeout=5) as response:
                    capabilities = json.load(response).get("capabilities", [])
                self.capabilities[key] = "vision" in capabilities
            except Exception:
                return False
        return self.capabilities[key]

    def send_message(self):
        if not self.send.isEnabled():
            return
        message = self.input.text().strip()
        if not message:
            return
        self.input.remember(message)
        self.input.clear()
        self.append_chunk("\n")
        self.append_label("Q: ")
        self.append_chunk(message + "\n\n")
        self.append_label("A: ")
        self.pending = {"role": "user", "content": message}
        role = self.roles[self.role.currentIndex()]
        messages = [{"role": "system", "content": role["system_prompt"]}, self.pending]
        tools = self.mcp_panel.selected_tools()
        # Role restrictions apply before schemas are exposed to the model.
        if "allowed_tools" in role:
            allowed = set(role["allowed_tools"])
            descriptions = role.get("tool_descriptions", {})
            tools = [{**t, "description": descriptions.get(t["name"], t.get("description", ""))}
                     for t in tools if t["name"] in allowed]
        if self.mcp_panel.target.currentIndex() > 0:
            missing = set(role.get("required_tools", [])) - {t["name"] for t in tools}
            if missing:
                self.error("Selected role requires unavailable tools: " + ", ".join(sorted(missing)))
                return
        refs = self.references.snapshot()
        vision = self.model_vision(self.model.currentText()) if (tools or refs) else False
        refine = self.refine.isChecked()
        if refine and (not refs or not vision or not {"look", "execute_blender_code"} <= {t["name"] for t in tools}):
            self.error("Refine loop requires checked reference images, a vision model, and enabled look and execute_blender_code tools.")
            return
        self.busy(True)
        self.status.setText("Generating...")
        self.preferred = self.model.currentText()
        try:
            CONFIG.write_text(json.dumps({"url": self.connected_url, "model": self.preferred, "num_ctx": self.context.value(), "role": self.role.currentData(), "timeout_seconds": self.timeout_seconds()}, indent=2), encoding="utf-8")
        except OSError as exc:
            self.status.setText("Config error: " + str(exc))
        if refs and not vision:
            self.append_chunk("[Reference images unavailable: model vision capability not reported.]\n")
        if tools or (refs and vision):
            self.worker = ToolWorker(self.connected_url, self.preferred,
                                     messages, tools,
                                     self.mcp_panel.worker, self.context.value(), refs, vision, self.timeout_seconds(), refine=refine)
            self.stop_button.setEnabled(True)
            self.stop_button.show()
            self.mcp_panel.log_json("MODEL TURN", {
                "model": self.preferred, "role": role["id"],
                "messages": self.worker.messages,
                "tools": [t["function"]["name"] for t in self.worker.tools],
                "vision": vision, "num_ctx": self.context.value(),
                "timeout_seconds": self.timeout_seconds(), "refine": refine})
            self.worker.refine_round.connect(self.on_refine_round)
            self.worker.refine_view.connect(self.on_refine_view)
            self.worker.request_log.connect(self.log_tool_request)
            self.worker.local_response.connect(self.mcp_panel.on_local_response)
            self.worker.result.connect(self.complete_tool_turn)
        else:
            self.worker = Worker(self.connected_url, {"model": self.preferred,
                "messages": messages, "stream": True,
                "options": {"num_ctx": self.context.value()}}, timeout_seconds=self.timeout_seconds())
            self.worker.result.connect(self.complete)
        self.worker.chunk.connect(self.append_chunk)
        self.worker.failed.connect(self.error)
        self.worker.finished.connect(lambda: self.busy(False))
        self.worker.start()

    def on_refine_round(self, number):
        if self.stop_button.isEnabled():
            self.status.setText(f"Refining | Round {number}")
        self.append_chunk(f"\n[Refinement round {number}]\n")
        self.mcp_panel.append_activity(f"Refinement round {number}")

    def on_refine_view(self, label):
        self.mcp_panel.append_activity("Viewport: " + label)

    def stop_tool_turn(self):
        if isinstance(self.worker, ToolWorker) and self.worker.isRunning():
            self.worker.stop()
            self.stop_button.setEnabled(False)
            self.status.setText('Stopping after current request...')

    def log_tool_request(self, request):
        self.mcp_panel.note_request(request, "MODEL REQUEST")

    def complete_tool_turn(self, messages):
        if not self.status.text().startswith("Error:"):
            self.status.setText("Connected")

    def append_label(self, text):
        self.insert_chat_text(text, bold=True)

    def append_chunk(self, text):
        self.insert_chat_text(text, bold=False)

    def insert_chat_text(self, text, bold=False):
        cursor = self.chat.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        fmt = QTextCharFormat()
        fmt.setFontWeight(QFont.Weight.Bold if bold else QFont.Weight.Normal)
        cursor.insertText(text, fmt)
        self.chat.setTextCursor(cursor)
        self.chat.ensureCursorVisible()

    def complete(self, text):
        self.status.setText("Connected")

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            self.status.setText("Request running; close after it completes.")
            event.ignore()
        elif not self.mcp_panel.can_close():
            event.ignore()
        else:
            event.accept()

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = Window()
    window.show()
    sys.exit(app.exec())
