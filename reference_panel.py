"""Persistent folder-backed reference images, exposed by ID rather than filesystem path."""
import base64
import json
import shutil
import os
import tempfile
from pathlib import Path

from PySide6.QtCore import Qt, QSize, QByteArray, QBuffer, QIODevice
from PySide6.QtGui import QImage, QPixmap, QIcon
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QListWidget, QListWidgetItem, QFileDialog, QApplication,
    QDialog, QScrollArea, QLineEdit)

MAX_EDGE = 1536
DEFAULT_DIRECTORY = Path(__file__).with_name("references")
PREFERENCES = Path(__file__).with_name("reference_config.json")
MANIFEST = ".mcp-references.json"
EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"}


def read_json(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"Invalid metadata: {path.name}")
    return value


def write_json(path, value):
    fd, temp = tempfile.mkstemp(prefix=".mcp-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(value, file, ensure_ascii=False, indent=2)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def encode_image(image):
    if image.isNull():
        raise ValueError("Invalid image")
    if max(image.width(), image.height()) > MAX_EDGE:
        image = image.scaled(MAX_EDGE, MAX_EDGE, Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise ValueError("Image encoding failed")
    return base64.b64encode(bytes(data)).decode("ascii")


class ReferencePanel(QWidget):
    def __init__(self):
        super().__init__()
        self.entries = {}
        self.sequence = 0
        self.directory = None
        self.metadata = {}
        self.setAcceptDrops(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        header = QHBoxLayout()
        header.addWidget(QLabel("Reference images"), 1)
        self.browse = QPushButton("…")
        self.browse.setFixedWidth(32)
        self.browse.setToolTip("Choose reference image directory")
        self.browse.clicked.connect(self.choose_directory)
        header.addWidget(self.browse)
        layout.addLayout(header)
        self.list = QListWidget()
        self.list.setIconSize(QSize(72, 72))
        self.list.setAcceptDrops(False)
        layout.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.add = QPushButton("+")
        self.add.setToolTip("Add image files")
        self.paste = QPushButton("Paste")
        self.remove = QPushButton("−")
        self.remove.setToolTip("Hide selected image from reference bank (keep file on disk)")
        for button in (self.add, self.paste, self.remove):
            row.addWidget(button)
        layout.addLayout(row)
        alias_row = QHBoxLayout()
        self.alias = QLineEdit()
        self.alias.setPlaceholderText("Alias")
        self.alias.setEnabled(False)
        self.save_alias = QPushButton("Set")
        self.save_alias.setEnabled(False)
        alias_row.addWidget(self.alias, 1)
        alias_row.addWidget(self.save_alias)
        layout.addLayout(alias_row)
        self.list.currentItemChanged.connect(self.select_alias)
        self.save_alias.clicked.connect(self.apply_alias)
        self.alias.returnPressed.connect(self.apply_alias)
        self.status = QLabel("Drop images here")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.add.clicked.connect(self.choose_files)
        self.paste.clicked.connect(self.paste_image)
        self.remove.clicked.connect(self.remove_selected)
        self.list.itemDoubleClicked.connect(self.preview)
        self.list.itemChanged.connect(self.update_checked)
        try:
            preferred = read_json(PREFERENCES).get("directory", str(DEFAULT_DIRECTORY))
            directory = Path(preferred).expanduser()
            if directory == DEFAULT_DIRECTORY:
                directory.mkdir(exist_ok=True)
            self.open_directory(directory)
        except (OSError, ValueError, TypeError) as exc:
            self.status.setText(f"Reference directory: {exc}")

    def choose_directory(self):
        chosen = QFileDialog.getExistingDirectory(self, "Reference image directory",
            str(self.directory or DEFAULT_DIRECTORY.parent))
        if chosen:
            try:
                self.open_directory(Path(chosen))
            except (OSError, ValueError) as exc:
                self.status.setText(f"Reference directory: {exc}")

    def open_directory(self, directory):
        directory = directory.resolve()
        metadata = read_json(directory / MANIFEST)
        files = metadata.get("files", {})
        if not isinstance(files, dict) or any(not isinstance(v, dict) for v in files.values()):
            raise ValueError("Invalid reference manifest")
        candidates = sorted((p for p in directory.iterdir()
                             if p.is_file() and p.suffix.lower() in EXTENSIONS),
                            key=lambda p: p.name.casefold())
        sequence = max([0] + [int(v["id"][3:]) for v in files.values()
                              if isinstance(v.get("id"), str) and
                              v["id"].startswith("IMG") and v["id"][3:].isdigit()])
        entries = {}
        for path in candidates:
            record = files.setdefault(path.name, {})
            if record.get("hidden"):
                continue
            image = QImage(str(path))
            if image.isNull():
                continue
            ref = record.get("id")
            if not isinstance(ref, str) or not ref.startswith("IMG") or not ref[3:].isdigit() or ref in entries:
                sequence += 1
                ref = f"IMG{sequence}"
            alias = record.get("alias", "")
            if not isinstance(alias, str):
                alias = ""
            record.update(id=ref, alias=alias, enabled=bool(record.get("enabled", True)))
            entries[ref] = self.make_entry(image, path.name, ref, alias)
        write_json(directory / MANIFEST, {"files": files})
        write_json(PREFERENCES, {"directory": str(directory)})
        self.directory = directory
        self.metadata = files
        self.sequence = sequence
        self.list.clear()
        self.entries = entries
        for entry in entries.values():
            self.add_item(entry)
        self.browse.setToolTip(str(directory))
        self.update_status()

    def update_status(self):
        enabled = sum(bool(self.metadata[e["name"]].get("enabled", True))
                      for e in self.entries.values())
        self.status.setText(f"{enabled}/{len(self.entries)} reference images active")
        self.status.setToolTip(str(self.directory or ""))

    def save_metadata(self):
        write_json(self.directory / MANIFEST, {"files": self.metadata})

    def choose_files(self):
        if self.directory is None:
            self.choose_directory()
        if self.directory is None:
            return
        paths, _ = QFileDialog.getOpenFileNames(self, "Reference images", str(self.directory),
            "Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff);;All files (*)")
        for path in paths:
            self.add_file(path)

    def unique_path(self, name):
        path = self.directory / Path(name).name
        index = 2
        while path.exists():
            path = self.directory / f"{Path(name).stem}_{index}{Path(name).suffix}"
            index += 1
        return path

    def add_file(self, path):
        if self.directory is None:
            self.status.setText("Choose a reference directory first")
            return
        try:
            source = Path(path).resolve()
            image = QImage(str(source))
            if image.isNull():
                raise ValueError("Invalid image")
            if source.parent == self.directory and source.suffix.lower() in EXTENSIONS:
                target = source
            else:
                name = source.name if source.suffix.lower() in EXTENSIONS else source.stem + ".png"
                target = self.unique_path(name)
                if source.suffix.lower() in EXTENSIONS:
                    shutil.copyfile(source, target)
                elif not image.save(str(target), "PNG"):
                    raise OSError("Image save failed")
            self.register_file(target, image)
        except (OSError, ValueError) as exc:
            self.status.setText(str(exc))

    def paste_image(self):
        clipboard = QApplication.clipboard()
        if clipboard.mimeData().hasImage():
            self.add_image(clipboard.image(), "Clipboard")
        else:
            self.status.setText("Clipboard contains no image")

    def add_image(self, image, name):
        if self.directory is None:
            self.status.setText("Choose a reference directory first")
            return
        try:
            if image.isNull():
                raise ValueError("Invalid image")
            target = self.unique_path(name + ".png")
            if not image.save(str(target), "PNG"):
                raise OSError("Image save failed")
            self.register_file(target, image)
        except (OSError, ValueError) as exc:
            self.status.setText(str(exc))

    def make_entry(self, image, name, ref, alias):
        return {"id": ref, "name": name, "alias": alias, "data": encode_image(image),
                "width": image.width(), "height": image.height()}

    def add_item(self, entry):
        pixmap = QPixmap()
        pixmap.loadFromData(base64.b64decode(entry["data"]))
        thumbnail = pixmap.scaled(72, 72, Qt.AspectRatioMode.KeepAspectRatio,
                                  Qt.TransformationMode.SmoothTransformation)
        text = f'{entry["id"]} | {entry["name"]}'
        if entry["alias"]:
            text += "\nAlias: " + entry["alias"]
        item = QListWidgetItem(QIcon(thumbnail), text)
        item.setToolTip(text)
        item.setData(Qt.ItemDataRole.UserRole, entry["id"])
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(Qt.CheckState.Checked if self.metadata[entry["name"]].get("enabled", True)
                           else Qt.CheckState.Unchecked)
        self.list.addItem(item)
        return item

    def register_file(self, path, image):
        record = self.metadata.get(path.name, {})
        ref = record.get("id")
        if ref in self.entries and self.entries[ref]["name"] == path.name:
            return
        if not isinstance(ref, str) or not ref.startswith("IMG") or not ref[3:].isdigit() or ref in self.entries:
            self.sequence += 1
            ref = f"IMG{self.sequence}"
        entry = self.make_entry(image, path.name, ref, record.get("alias", ""))
        old = self.metadata.get(path.name)
        self.metadata[path.name] = {"id": ref, "alias": entry["alias"], "enabled": True}
        try:
            self.save_metadata()
        except OSError:
            if old is None:
                self.metadata.pop(path.name, None)
            else:
                self.metadata[path.name] = old
            raise
        self.entries[ref] = entry
        self.list.setCurrentItem(self.add_item(entry))
        self.update_status()

    def update_checked(self, item):
        entry = self.entries.get(item.data(Qt.ItemDataRole.UserRole))
        if entry is None:
            return
        record = self.metadata[entry["name"]]
        old = bool(record.get("enabled", True))
        enabled = item.checkState() == Qt.CheckState.Checked
        if enabled == old:
            return
        record["enabled"] = enabled
        try:
            self.save_metadata()
        except OSError as exc:
            record["enabled"] = old
            blocked = self.list.blockSignals(True)
            try:
                item.setCheckState(Qt.CheckState.Checked if old else Qt.CheckState.Unchecked)
            finally:
                self.list.blockSignals(blocked)
            self.status.setText(str(exc))
            return
        self.update_status()

    def select_alias(self, current, previous=None):
        entry = self.entries.get(current.data(Qt.ItemDataRole.UserRole)) if current else None
        self.alias.setText(entry["alias"] if entry else "")
        self.alias.setEnabled(entry is not None)
        self.save_alias.setEnabled(entry is not None)

    def apply_alias(self):
        item = self.list.currentItem()
        if item is None:
            return
        ref = item.data(Qt.ItemDataRole.UserRole)
        entry = self.entries[ref]
        alias = self.alias.text().strip()
        key = alias.casefold()
        if alias and (key.startswith("img") and key[3:].isdigit() or
                      any(key in (other["name"].casefold(), other["alias"].casefold())
                          for other in self.entries.values() if other["id"] != ref)):
            self.status.setText("Alias conflicts with another image name, alias or IMG ID")
            return
        record = self.metadata[entry["name"]]
        old_alias = record.get("alias", "")
        record["alias"] = alias
        try:
            self.save_metadata()
        except OSError as exc:
            record["alias"] = old_alias
            self.status.setText(str(exc))
            return
        entry["alias"] = alias
        item.setText(f'{ref} | {entry["name"]}' + (f'\nAlias: {alias}' if alias else ""))
        item.setToolTip(item.text())
        self.status.setText("Alias saved" if alias else "Alias cleared")

    def remove_selected(self):
        items = self.list.selectedItems()
        records = [self.metadata[self.entries[item.data(Qt.ItemDataRole.UserRole)]["name"]]
                   for item in items]
        for record in records:
            record["hidden"] = True
        try:
            if items:
                self.save_metadata()
        except OSError as exc:
            for record in records:
                record.pop("hidden", None)
            self.status.setText(str(exc))
            return
        for item in items:
            self.entries.pop(item.data(Qt.ItemDataRole.UserRole), None)
            self.list.takeItem(self.list.row(item))
        self.update_status()

    def preview(self, item):
        entry = self.entries[item.data(Qt.ItemDataRole.UserRole)]
        pixmap = QPixmap()
        pixmap.loadFromData(base64.b64decode(entry["data"]))
        dialog = QDialog(self)
        dialog.setWindowTitle(entry["id"] + " | " + entry["name"])
        layout = QVBoxLayout(dialog)
        scroll = QScrollArea()
        label = QLabel()
        label.setPixmap(pixmap)
        scroll.setWidget(label)
        layout.addWidget(scroll)
        dialog.resize(800, 600)
        dialog.exec()

    def dragEnterEvent(self, event):
        if self.isEnabled() and (event.mimeData().hasUrls() or event.mimeData().hasImage()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        if not self.isEnabled():
            return
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    self.add_file(url.toLocalFile())
        elif event.mimeData().hasImage():
            self.add_image(QImage(event.mimeData().imageData()), "Dropped image")
        event.acceptProposedAction()

    def snapshot(self):
        return {key: dict(value) for key, value in self.entries.items()
                if self.metadata[value["name"]].get("enabled", True)}
