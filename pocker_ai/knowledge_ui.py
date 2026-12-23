"""Knowledge base controls for the settings dialog."""
from pathlib import Path

from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
                             QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .attachments import AttachmentCancelled


class PackageImportWorker(QThread):
    progress = pyqtSignal(str)
    result = pyqtSignal(str)

    def __init__(self, store, files, parent=None):
        super().__init__(parent)
        self.store, self.files = store, files

    def run(self):
        added = duplicates = 0
        errors = []
        for file in self.files:
            if self.isInterruptionRequested():
                break
            name = Path(file).name
            self.progress.emit(f"正在导入知识包 {name}")
            try:
                imported, skipped = self.store.import_package(None, file, self.isInterruptionRequested)
                added += imported
                duplicates += skipped
            except AttachmentCancelled:
                break
            except Exception as exc:
                errors.append(f"{name}：{exc}")
        summary = f"已导入 {added} 份资料，跳过 {duplicates} 份重复资料"
        if errors:
            summary += f"，{len(errors)} 个知识包导入失败\n" + "\n".join(errors[:4])
        if self.isInterruptionRequested():
            summary += "\n已停止导入。"
        self.result.emit(summary)


class KnowledgePage(QWidget):
    importing = pyqtSignal(bool)

    def __init__(self, store, parent=None):
        super().__init__(parent)
        self.store = store
        self.worker = None
        layout = QVBoxLayout(self)
        tools = QHBoxLayout()
        self.skill_label = QLabel("技能")
        tools.addWidget(self.skill_label)
        self.skill = QComboBox()
        tools.addWidget(self.skill)
        tools.addStretch()
        self.add_button = QPushButton("导入已处理知识包")
        self.add_button.setObjectName("primary")
        self.add_button.clicked.connect(self.choose_files)
        tools.addWidget(self.add_button)
        self.remove_button = QPushButton("移除所选文件")
        self.remove_button.clicked.connect(self.remove_file)
        tools.addWidget(self.remove_button)
        layout.addLayout(tools)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["文件", "片段数", "解析提示"])
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        layout.addWidget(self.table, 1)
        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.status)
        hint = QLabel("导入服务器生成的知识包后，客户端用本地 BGE 模型处理问题并检索。"
                      "选用远程对话模型时，命中的片段会随问题发送到对话服务。")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.table.itemSelectionChanged.connect(self.update_controls)
        self.skill.currentIndexChanged.connect(self.refresh)
        self.refresh_skills()

    def refresh_skills(self):
        previous = self.skill.currentData()
        try:
            skills = self.store.skills()
        except Exception as exc:
            self.status.setText(f"无法读取知识库：{exc}")
            self.skill_label.hide()
            self.skill.hide()
            self.table.setRowCount(0)
            self.update_controls()
            return
        added = [key for key in skills if self.skill.findData(key) < 0]
        self.skill.blockSignals(True)
        self.skill.clear()
        for key, name in skills.items():
            self.skill.addItem(name, key)
        current = added[0] if len(added) == 1 else previous
        self.skill.setCurrentIndex(max(0, self.skill.findData(current)))
        self.skill.blockSignals(False)
        self.skill_label.setVisible(bool(skills))
        self.skill.setVisible(bool(skills))
        self.refresh()

    def refresh(self):
        self.table.setRowCount(0)
        if self.skill.currentData() is None:
            self.status.setText("尚未导入知识包。")
            self.update_controls()
            return
        try:
            documents = self.store.documents(self.skill.currentData())
        except Exception as exc:
            self.status.setText(f"无法读取知识库：{exc}")
            self.update_controls()
            return
        for row, (document_id, name, count, warnings) in enumerate(documents):
            self.table.insertRow(row)
            file_item = QTableWidgetItem(name)
            file_item.setData(Qt.UserRole, document_id)
            self.table.setItem(row, 0, file_item)
            self.table.setItem(row, 1, QTableWidgetItem(str(count)))
            warning_item = QTableWidgetItem(warnings)
            warning_item.setToolTip(warnings)
            self.table.setItem(row, 2, warning_item)
        self.status.setText(f"已加载 {len(documents)} 份资料" if documents else "此技能还没有导入知识包。")
        self.update_controls()

    def update_controls(self):
        idle = self.worker is None
        self.add_button.setEnabled(idle)
        self.skill.setEnabled(idle)
        self.remove_button.setEnabled(idle and bool(self.table.selectedItems()))

    def choose_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "导入服务器知识包", "", "知识包 (*.sqlite3 *.kbpack)")
        if files:
            self.start_import(files)

    def start_import(self, files):
        if self.worker is not None:
            return
        self.worker = PackageImportWorker(self.store, files, self)
        self.worker.progress.connect(self.status.setText)
        self.worker.result.connect(self.import_result)
        self.worker.finished.connect(self.import_finished)
        self.importing.emit(True)
        self.update_controls()
        self.worker.start()

    def import_result(self, summary):
        self.refresh_skills()
        self.status.setText(summary)

    def import_finished(self):
        self.worker.deleteLater()
        self.worker = None
        self.update_controls()
        self.importing.emit(False)

    def remove_file(self):
        item = self.table.item(self.table.currentRow(), 0)
        if item is None or self.worker is not None:
            return
        answer = QMessageBox.question(self, "移除知识库文件", f"从当前技能移除「{item.text()}」的索引？")
        if answer == QMessageBox.Yes:
            try:
                self.store.remove_document(self.skill.currentData(), item.data(Qt.UserRole))
            except Exception as exc:
                self.status.setText(f"移除失败：{exc}")
                return
            self.refresh_skills()

