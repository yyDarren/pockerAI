from __future__ import annotations

import copy
from PyQt5.QtCore import Qt, QRegularExpression
from PyQt5.QtGui import QRegularExpressionValidator
from PyQt5.QtWidgets import (QDialog, QDoubleSpinBox, QFormLayout, QFrame, QGroupBox, QHBoxLayout,
                             QHeaderView, QLabel, QLineEdit, QListWidget, QPushButton,
                             QScrollArea, QSpinBox, QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .config import RemoteLLM, normalize_base_url
from .knowledge import KnowledgeStore
from .knowledge_ui import KnowledgePage
from .widgets import fit_window_to_screen, icon
from .workers import ModelsWorker


def _scrollable_page(content):
    scroll = QScrollArea()
    scroll.setFrameShape(QFrame.NoFrame)
    scroll.setWidgetResizable(True)
    scroll.setWidget(content)
    return scroll


class _SettingsDialogBase(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self._tracking_screen = False

    def showEvent(self, event):
        super().showEvent(event)
        if event.spontaneous():
            return
        parent = self.parentWidget()
        screen = parent.window().screen() if parent is not None else self.screen()
        fit_window_to_screen(self, screen, center=True)
        if not self._tracking_screen:
            self.windowHandle().screenChanged.connect(self._fit_current_screen, Qt.QueuedConnection)
            self._tracking_screen = True

    def _fit_current_screen(self):
        if self.isVisible() and not self.isMinimized() and not self.isMaximized():
            fit_window_to_screen(self, self.screen())


class RemoteDialog(_SettingsDialogBase):
    def __init__(self, remote=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("编辑远程服务" if remote else "添加远程服务")
        self.resize(890, 480)
        self.value = copy.deepcopy(remote or RemoteLLM())
        self.models = list(self.value.models)
        self.fetcher = None
        self.pending_close = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(26, 22, 26, 22)
        outer.setSpacing(18)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(18)
        title = QLabel("OpenAI 兼容服务")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        columns = QHBoxLayout()
        columns.setSpacing(22)
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        form = QFormLayout()
        form.setSpacing(14)
        self.name = QLineEdit(self.value.name)
        self.url = QLineEdit(self.value.base_url)
        self.url.setPlaceholderText("http://127.0.0.1:8000/v1")
        self.api_key = QLineEdit(self.value.api_key)
        self.api_key.setEchoMode(QLineEdit.Password)
        self.api_key.setPlaceholderText("可选，服务需要认证时填写")
        self.context = QSpinBox()
        self.context.setRange(2048, 1048576)
        self.context.setSingleStep(4096)
        self.context.setValue(self.value.context_window)
        for name, widget in (("服务名称", self.name), ("API 地址", self.url),
                              ("API Key", self.api_key), ("上下文长度", self.context)):
            form.addRow(name, widget)
        left_layout.addLayout(form)
        hint = QLabel("支持 API 根地址或完整的 /chat/completions 地址。\n获取模型后，右侧会列出服务返回的模型名称。")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        left_layout.addWidget(hint)
        self.fetch_button = QPushButton("获取模型")
        self.fetch_button.setIcon(icon("refresh"))
        self.fetch_button.clicked.connect(self.fetch_models)
        left_layout.addWidget(self.fetch_button)
        self.status = QLabel()
        self.status.setObjectName("status")
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        left_layout.addWidget(self.status)
        left_layout.addStretch()
        columns.addWidget(left, 3)
        group = QGroupBox("可用模型")
        right = QVBoxLayout(group)
        self.models_list = QListWidget()
        self.models_list.addItems(self.models)
        right.addWidget(self.models_list)
        columns.addWidget(group, 2)
        layout.addLayout(columns, 1)
        outer.addWidget(_scrollable_page(content), 1)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.save_button = QPushButton("保存服务")
        self.save_button.setObjectName("primary")
        self.save_button.setEnabled(bool(self.models))
        self.save_button.clicked.connect(self.save)
        buttons.addWidget(self.save_button)
        outer.addLayout(buttons)
        self.url.textChanged.connect(self.invalidate_models)
        self.api_key.textChanged.connect(self.invalidate_models)

    def invalidate_models(self):
        self.models = []
        self.models_list.clear()
        self.save_button.setEnabled(False)
        self.status.setText("地址或认证已修改，请重新获取模型。")

    def read_value(self):
        value = copy.deepcopy(self.value)
        value.name = self.name.text().strip()
        value.base_url = normalize_base_url(self.url.text())
        value.api_key = self.api_key.text().strip()
        value.context_window = self.context.value()
        value.models = list(self.models)
        value.validate()
        return value

    def fetch_models(self):
        try:
            value = self.read_value()
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.models = []
        self.models_list.clear()
        self.status.setText("正在获取模型列表…")
        for widget in (self.name, self.url, self.api_key, self.context, self.fetch_button, self.save_button):
            widget.setEnabled(False)
        self.fetcher = ModelsWorker(value, self)
        self.fetcher.models.connect(self.models_ready)
        self.fetcher.failed.connect(self.status.setText)
        self.fetcher.finished.connect(self.fetch_finished)
        self.fetcher.start()

    def models_ready(self, models):
        self.models = models
        self.models_list.clear()
        self.models_list.addItems(models)
        self.status.setText(f"已获取 {len(models)} 个模型。")

    def fetch_finished(self):
        for widget in (self.name, self.url, self.api_key, self.context, self.fetch_button):
            widget.setEnabled(True)
        self.save_button.setEnabled(bool(self.models))
        if self.pending_close is not None:
            super().done(self.pending_close)

    def save(self):
        try:
            self.value = self.read_value()
            if not self.value.models:
                raise ValueError("请先获取模型列表。")
            self.accept()
        except ValueError as exc:
            self.status.setText(str(exc))

    def done(self, result):
        if self.fetcher and self.fetcher.isRunning():
            self.pending_close = result
            self.fetcher.requestInterruption()
            return
        super().done(result)


class SettingsDialog(_SettingsDialogBase):
    def __init__(self, config, parent=None, auth_store=None, knowledge=None):
        super().__init__(parent)
        self.setWindowTitle("设置")
        self.resize(1020, 810)
        self.value = copy.deepcopy(config)
        self.auth_store = auth_store if auth_store is not None else getattr(parent, "auth_store", None)
        self.activation_updated = False
        self.close_result = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 18, 24, 18)
        self.tabs = QTabWidget()
        outer.addWidget(self.tabs, 1)
        general_page = QWidget()
        self.knowledge_page = KnowledgePage(knowledge if knowledge is not None else KnowledgeStore())
        layout = QVBoxLayout(general_page)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(18)
        header = QHBoxLayout()
        title = QLabel("远程 LLM 配置")
        title.setObjectName("pageTitle")
        header.addWidget(title)
        header.addStretch()
        self.add_button = QPushButton("添加服务")
        self.add_button.setObjectName("primary")
        self.add_button.setIcon(icon("plus", "white"))
        self.add_button.clicked.connect(lambda: self.edit_remote())
        header.addWidget(self.add_button)
        layout.addLayout(header)
        columns = QHBoxLayout()
        columns.setSpacing(18)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["服务名称", "API 地址", "操作"])
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.setColumnWidth(2, 130)
        self.table.itemSelectionChanged.connect(self.show_models)
        columns.addWidget(self.table, 3)
        model_group = QGroupBox("服务提供的模型")
        model_layout = QVBoxLayout(model_group)
        self.models_list = QListWidget()
        model_layout.addWidget(self.models_list)
        columns.addWidget(model_group, 2)
        layout.addLayout(columns, 1)
        self.empty = QLabel("点击“添加服务”，填写 OpenAI 兼容地址并获取模型。保存后在聊天输入区选择模型。")
        self.empty.setObjectName("muted")
        self.empty.setWordWrap(True)
        layout.addWidget(self.empty)
        general = QGroupBox("回答参数")
        form = QFormLayout(general)
        self.tokens = QSpinBox()
        self.tokens.setRange(16, min(8192, config.n_ctx // 2))
        self.tokens.setValue(config.max_tokens)
        self.temperature = QDoubleSpinBox()
        self.temperature.setRange(0, 2)
        self.temperature.setSingleStep(0.1)
        self.temperature.setValue(config.temperature)
        form.addRow("最大输出 tokens", self.tokens)
        form.addRow("回答温度", self.temperature)
        layout.addWidget(general)
        authorization = QGroupBox("授权管理")
        auth_form = QFormLayout(authorization)
        self.license_status = QLabel("未授权")
        if self.auth_store is not None:
            record = self.auth_store.license_record()
            if record is not None:
                state = "有效" if self.auth_store.valid_session() is not None else "已失效"
                self.license_status.setText(f"{state} · 到期时间：{self.auth_store.expiry_text(record)}")
        auth_form.addRow("当前授权", self.license_status)
        self.authorization_code = QLineEdit()
        self.authorization_code.setEchoMode(QLineEdit.Password)
        self.authorization_code.setMaxLength(4)
        self.authorization_code.setValidator(QRegularExpressionValidator(QRegularExpression("[0-9]{0,4}"), self))
        self.authorization_code.setPlaceholderText("输入新的授权码，保存配置后更新授权")
        self.authorization_code.setEnabled(self.auth_store is not None)
        auth_form.addRow("授权码", self.authorization_code)
        self.authorization_hint = QLabel(f"本次更新有效期 {config.license_months} 个月；留空保留当前授权。")
        self.authorization_hint.setObjectName("muted")
        self.authorization_hint.setWordWrap(True)
        auth_form.addRow(self.authorization_hint)
        self.authorization_error = QLabel()
        self.authorization_error.setStyleSheet("color: #c56d65;")
        self.authorization_error.setWordWrap(True)
        self.authorization_error.hide()
        auth_form.addRow(self.authorization_error)
        self.authorization_code.textChanged.connect(self.authorization_error.hide)
        layout.addWidget(authorization)
        self.tabs.addTab(_scrollable_page(general_page), "常规设置")
        self.tabs.addTab(_scrollable_page(self.knowledge_page), "知识库")
        footer = QHBoxLayout()
        clear = QPushButton("清空远程配置")
        clear.setObjectName("danger")
        clear.clicked.connect(self.reset_remotes)
        footer.addWidget(clear)
        self.tabs.currentChanged.connect(lambda index: clear.setVisible(index == 0))
        footer.addStretch()
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        save = QPushButton("保存配置")
        save.setObjectName("primary")
        save.clicked.connect(self.save)
        footer.addWidget(save)
        outer.addLayout(footer)
        self.knowledge_page.importing.connect(lambda active: save.setEnabled(not active))
        self.knowledge_page.importing.connect(self.finish_deferred_close)
        self.refresh_table()

    def done(self, result):
        if self.knowledge_page.worker is not None:
            self.close_result = result
            self.knowledge_page.worker.requestInterruption()
            return
        super().done(result)

    def finish_deferred_close(self, importing):
        if not importing and self.close_result is not None:
            self.done(self.close_result)

    def edit_remote(self, index=None):
        dialog = RemoteDialog(self.value.remotes[index] if index is not None else None, self)
        if dialog.exec_() == QDialog.Accepted:
            if index is None:
                self.value.remotes.append(dialog.value)
                index = len(self.value.remotes) - 1
            else:
                self.value.remotes[index] = dialog.value
            self.refresh_table()
            self.table.selectRow(index)

    def delete_remote(self, index):
        self.value.remotes.pop(index)
        self.refresh_table()

    def refresh_table(self):
        self.table.setRowCount(len(self.value.remotes))
        for row, remote in enumerate(self.value.remotes):
            for col, text in enumerate((remote.name, remote.base_url)):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                self.table.setItem(row, col, item)
            actions = QWidget()
            row_layout = QHBoxLayout(actions)
            row_layout.setContentsMargins(3, 4, 3, 4)
            for label, action in (("编辑", self.edit_remote), ("删除", self.delete_remote)):
                button = QPushButton(label)
                button.setStyleSheet("padding: 3px 9px;")
                button.clicked.connect(lambda checked=False, index=row, callback=action: callback(index))
                row_layout.addWidget(button)
            self.table.setCellWidget(row, 2, actions)
            self.table.setRowHeight(row, 48)
        self.empty.setVisible(not self.value.remotes)
        if self.value.remotes:
            self.table.selectRow(0)
        self.show_models()

    def show_models(self):
        self.models_list.clear()
        row = self.table.currentRow()
        if 0 <= row < len(self.value.remotes):
            self.models_list.addItems(self.value.remotes[row].models)

    def reset_remotes(self):
        self.value.remotes = []
        self.refresh_table()

    def save(self):
        self.value.max_tokens = self.tokens.value()
        self.value.temperature = self.temperature.value()
        if self.value.selected_provider != "local" and not any(
            r.id == self.value.selected_provider and self.value.selected_model in r.models for r in self.value.remotes
        ):
            self.value.selected_provider, self.value.selected_model = "local", ""
        try:
            self.value.validate()
            code = self.authorization_code.text().strip()
            if code:
                if self.auth_store is None:
                    raise ValueError("请从主程序打开设置以更新授权。")
                _, token = self.auth_store.prepare_activation(code, self.value.license_months)
                self.value.license_token = token
                self.activation_updated = True
                self.authorization_code.clear()
            self.accept()
        except ValueError as exc:
            self.authorization_error.setText(str(exc))
            self.authorization_error.show()
        except Exception:
            self.authorization_error.setText("无法更新授权，请检查授权配置和 Windows 加密组件。")
            self.authorization_error.show()
