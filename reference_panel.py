"""Session-local reference images, exposed by ID rather than filesystem path."""
import base64
from pathlib import Path

from PySide6.QtCore import Qt, QSize, QByteArray, QBuffer, QIODevice
from PySide6.QtGui import QImage, QPixmap, QIcon
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QListWidget, QListWidgetItem, QFileDialog, QApplication,
    QDialog, QScrollArea, QLineEdit)

MAX_EDGE = 1536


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
        self.setAcceptDrops(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QLabel("Reference images"))
        self.list = QListWidget()
        self.list.setIconSize(QSize(72, 72))
        self.list.setAcceptDrops(False)
        layout.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.add = QPushButton("+")
        self.add.setToolTip("Add image files")
        self.paste = QPushButton("Paste")
        self.remove = QPushButton("−")
        self.remove.setToolTip("Remove selected image")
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

    def choose_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Reference images", "",
            "Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif);;All files (*)")
        for path in paths:
            self.add_file(path)

    def add_file(self, path):
        self.add_image(QImage(path), Path(path).name)

    def paste_image(self):
        clipboard = QApplication.clipboard()
        if clipboard.mimeData().hasImage():
            self.add_image(clipboard.image(), "Clipboard")
        else:
            self.status.setText("Clipboard contains no image")

    def add_image(self, image, name):
        try:
            encoded = encode_image(image)
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.sequence += 1
        ref = f"IMG{self.sequence}"
        self.entries[ref] = {"id": ref, "name": name, "alias": "", "data": encoded,
                             "width": image.width(), "height": image.height()}
        thumbnail = QPixmap.fromImage(image).scaled(
            72, 72, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation)
        item = QListWidgetItem(QIcon(thumbnail), f"{ref} | {name}")
        item.setData(Qt.ItemDataRole.UserRole, ref)
        self.list.addItem(item)
        self.list.setCurrentItem(item)
        self.status.setText(f"{len(self.entries)} reference image(s)")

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
        entry["alias"] = alias
        item.setText(f'{ref} | {entry["name"]}' + (f'\nAlias: {alias}' if alias else ""))
        self.status.setText("Alias saved" if alias else "Alias cleared")

    def remove_selected(self):
        for item in self.list.selectedItems():
            self.entries.pop(item.data(Qt.ItemDataRole.UserRole), None)
            self.list.takeItem(self.list.row(item))
        self.status.setText(f"{len(self.entries)} reference image(s)")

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
        return {key: dict(value) for key, value in self.entries.items()}
