from __future__ import annotations

import configparser
import copy
import sqlite3
import uuid
from pathlib import Path

from PyQt5.QtCore import QEvent, QSize, Qt, QTimer
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QListWidget,
                             QListWidgetItem, QMainWindow, QMessageBox, QPushButton,
                             QMenu, QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget, QWidgetAction)

from .backend import ModelEngine
from .attachments import FILE_FILTER, MAX_FILES
from .config import CONFIG_PATH, AppConfig, ConfigStore
from .history import HistoryStore, now
from .image_files import has_images, is_image, thumbnail_path
from .knowledge import KnowledgeStore
from .reasoning import ThinkStream
from .settings import SettingsDialog
from .widgets import (COMPOSER_CONTROL_HEIGHT, ChatInput, ComposerComboBox, HistoryTitle, MessageBubble, STYLE,
                      Switch, app_icon, icon, tool_button)
from .workers import ChatWorker, FileParseWorker, LoadWorker


class MainWindow(QMainWindow):
    def __init__(self, config_store=None, history_store=None, auto_load=True, auth_store=None, knowledge=None):
        super().__init__()
        self.setWindowIcon(app_icon())
        self.resize(1440, 920)
        self.setStyleSheet(STYLE)
        self.auth_store = auth_store
        self.auth_locked = False
        self.exit_after_auth = False
        self.config_store = config_store or ConfigStore()
        self.setWindowTitle(self.config_store.load_title())
        startup_error = ""
        try:
            self.config = self.config_store.load()
        except Exception as exc:
            self.config = AppConfig()
            startup_error = f"配置读取失败，已使用默认参数。原配置文件未修改：{exc}"
        self.history = history_store or HistoryStore()
        self.knowledge = knowledge if knowledge is not None else KnowledgeStore()
        self.current = self.history.conversations[0] if self.history.conversations else None
        self.engine = ModelEngine()
        self.loader = None
        self.chat_worker = None
        self.ready = False
        self.closing = False
        self.busy = False
        self.loading = False
        self.parsing = False
        self.file_worker = None
        self.attachments = []
        self.active_message = None
        self.think_stream = None
        self.sent_draft = None
        self.next_draft = None
        self.stopping = False
        self.active_bubble = None
        self.dirty = False
        self.follow_output = True
        self._build()
        self.refresh_history()
        self.render_conversation()
        self.refresh_models()
        self.render_timer = QTimer(self)
        self.render_timer.setInterval(70)
        self.render_timer.timeout.connect(self.flush_stream)
        self.render_timer.start()
        self.autosave_timer = QTimer(self)
        self.autosave_timer.setInterval(2000)
        self.autosave_timer.timeout.connect(self.autosave)
        self.autosave_timer.start()
        if self.auth_store is not None:
            self.auth_poll = QTimer(self)
            self.auth_poll.timeout.connect(self.check_authentication)
            self.auth_deadline = QTimer(self)
            self.auth_deadline.setSingleShot(True)
            self.auth_deadline.timeout.connect(self.check_authentication)
            self.arm_authentication()
        if startup_error or self.history.warning:
            self.show_error(startup_error or self.history.warning)
        if auto_load and self.current_remote() is None:
            QTimer.singleShot(100, self.load_model)
        elif self.current_remote() is not None:
            self.status.setText("已选择远程模型，可开始提问")

    def _build(self):
        root = QWidget()
        self.setCentralWidget(root)
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setMinimumWidth(164)
        sidebar.setMaximumWidth(278)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(16, 20, 16, 20)
        side.setSpacing(18)
        self.new_button = QPushButton("  新会话")
        self.new_button.setObjectName("primary")
        self.new_button.setIcon(icon("plus", "white"))
        self.new_button.setFixedHeight(42)
        self.new_button.clicked.connect(self.new_conversation)
        side.addWidget(self.new_button)
        history_header = QHBoxLayout()
        label = QLabel("历史对话")
        label.setObjectName("sectionTitle")
        history_header.addWidget(label)
        history_header.addStretch()
        self.clear_button = tool_button("trash", "清空全部历史对话", self.clear_history)
        history_header.addWidget(self.clear_button)
        side.addLayout(history_header)
        self.history_list = QListWidget()
        self.history_list.setSpacing(3)
        self.history_list.currentItemChanged.connect(self.select_conversation)
        side.addWidget(self.history_list, 1)
        side_line = QFrame()
        side_line.setFixedHeight(1)
        side_line.setStyleSheet("background: #e4e8f0;")
        side.addWidget(side_line)
        self.settings_button = QPushButton("  设置")
        self.settings_button.setObjectName("textButton")
        self.settings_button.setIcon(icon("settings"))
        self.settings_button.clicked.connect(self.open_settings)
        side.addWidget(self.settings_button)
        layout.addWidget(sidebar)
        main = QWidget()
        column = QVBoxLayout(main)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        header = QFrame()
        header.setObjectName("header")
        header.setFixedHeight(72)
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(34, 18, 30, 18)
        self.conversation_title = QLabel("开始一段新对话")
        self.conversation_title.setObjectName("pageTitle")
        header_layout.addWidget(self.conversation_title, 1)
        self.reload_button = tool_button("refresh", "重新加载本地模型", self.reload_local_model)
        header_layout.addWidget(self.reload_button)
        column.addWidget(header)
        self.license_banner = QFrame()
        self.license_banner.setObjectName("licenseBanner")
        self.license_banner.setStyleSheet("QFrame#licenseBanner { background: #fff8e9; border-bottom: 1px solid #f1dfb2; }")
        license_row = QHBoxLayout(self.license_banner)
        license_row.setContentsMargins(16, 10, 12, 10)
        self.license_warning = QLabel()
        self.license_warning.setStyleSheet("color: #9a691b;")
        self.license_warning.setWordWrap(True)
        self.license_warning.setTextFormat(Qt.PlainText)
        license_row.addWidget(self.license_warning, 1)
        renewal = QPushButton("更新授权")
        renewal.clicked.connect(self.open_settings)
        license_row.addWidget(renewal)
        column.addWidget(self.license_banner)
        self.license_banner.hide()
        self.error_banner = QFrame()
        self.error_banner.setObjectName("errorBanner")
        error_row = QHBoxLayout(self.error_banner)
        error_row.setContentsMargins(16, 10, 12, 10)
        self.error_text = QLabel()
        self.error_text.setObjectName("errorText")
        self.error_text.setWordWrap(True)
        self.error_text.setTextFormat(Qt.PlainText)
        self.error_text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        error_row.addWidget(self.error_text, 1)
        self.error_configure = QPushButton("打开设置")
        self.error_configure.clicked.connect(self.open_settings)
        error_row.addWidget(self.error_configure)
        close = tool_button("close", "收起提示", self.error_banner.hide)
        error_row.addWidget(close)
        column.addWidget(self.error_banner)
        self.error_banner.hide()
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.viewport().installEventFilter(self)
        bar = self.scroll.verticalScrollBar()
        bar.rangeChanged.connect(lambda minimum, maximum: QTimer.singleShot(0, self.follow_bottom))
        bar.actionTriggered.connect(self.user_scrolled)
        bar.sliderMoved.connect(lambda value: setattr(self, "follow_output", bar.maximum() - value < 70))
        self.chat_content = QWidget()
        self.chat_content.setObjectName("chatContent")
        self.messages_layout = QVBoxLayout(self.chat_content)
        self.messages_layout.setContentsMargins(30, 24, 30, 24)
        self.messages_layout.setSpacing(28)
        self.scroll.setWidget(self.chat_content)
        column.addWidget(self.scroll, 1)
        input_region = QWidget()
        input_layout = QVBoxLayout(input_region)
        input_layout.setContentsMargins(34, 5, 34, 15)
        input_layout.setSpacing(10)
        self.status = QLabel("准备就绪后即可开始对话")
        self.status.setObjectName("status")
        input_layout.addWidget(self.status)
        composer = QFrame()
        composer.setObjectName("composer")
        composer_layout = QVBoxLayout(composer)
        composer_layout.setContentsMargins(16, 12, 16, 10)
        composer_layout.setSpacing(8)
        self.attachment_scroll = QScrollArea()
        self.attachment_scroll.setWidgetResizable(True)
        self.attachment_scroll.setFixedHeight(66)
        self.attachment_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.attachment_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        attachment_container = QWidget()
        attachment_container.setObjectName("attachmentContainer")
        self.attachment_layout = QHBoxLayout(attachment_container)
        self.attachment_layout.setContentsMargins(0, 0, 0, 0)
        self.attachment_layout.setSpacing(8)
        self.attachment_scroll.setWidget(attachment_container)
        self.attachment_scroll.hide()
        composer_layout.addWidget(self.attachment_scroll)
        self.input = ChatInput()
        self.input.setObjectName("input")
        self.input.setPlaceholderText("输入您的问题，也可上传或拖入图片、文件，按回车键发送…")
        self.input.setFixedHeight(83)
        self.input.submitted.connect(self.send_or_stop)
        self.input.files_added.connect(self.add_files)
        composer_layout.addWidget(self.input)
        line = QFrame()
        line.setObjectName("composerLine")
        line.setFixedHeight(1)
        composer_layout.addWidget(line)
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.upload_button = QToolButton()
        self.upload_button.setObjectName("composerUpload")
        self.upload_button.setFixedHeight(COMPOSER_CONTROL_HEIGHT)
        self.upload_button.setText("上传附件")
        self.upload_button.setIcon(icon("attach", "#6574aa", 16))
        self.upload_button.setIconSize(QSize(16, 16))
        self.upload_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.upload_button.setCursor(Qt.PointingHandCursor)
        self.upload_button.setToolTip("上传图片或文档，也可拖入输入框 · 最多 5 个，每个不超过 20 MB\n支持 PNG、JPEG、WebP、静态 GIF，以及 TXT、PDF、DOCX、XLSX 等文档")
        self.upload_button.clicked.connect(self.choose_files)
        toolbar.addWidget(self.upload_button)
        self.context_switch = Switch("启用上下文")
        self.context_switch.setChecked(self.config.use_context)
        self.context_switch.toggled.connect(self.context_changed)
        toolbar.addWidget(self.context_switch)
        self.model_combo = ComposerComboBox()
        self.model_combo.setFixedHeight(COMPOSER_CONTROL_HEIGHT)
        self.model_combo.setMinimumWidth(144)
        self.model_combo.setMaximumWidth(240)
        self.model_combo.setCursor(Qt.PointingHandCursor)
        self.model_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.model_combo.setMinimumContentsLength(10)
        self.model_combo.setToolTip("选择本地模型或已添加的远程模型")
        self.model_combo.currentIndexChanged.connect(self.model_selection_changed)
        toolbar.addWidget(self.model_combo)
        self.skill_button = QToolButton()
        self.skill_button.setObjectName("skillSelector")
        self.skill_button.setFixedHeight(COMPOSER_CONTROL_HEIGHT)
        self.skill_button.setMinimumWidth(90)
        self.skill_button.setCursor(Qt.PointingHandCursor)
        self.skill_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.skill_button.setLayoutDirection(Qt.RightToLeft)
        self.skill_button.setIcon(icon("chevron", "#6574aa", 14))
        self.skill_button.setIconSize(QSize(14, 14))
        self.skill_button.setPopupMode(QToolButton.InstantPopup)
        self.skill_button.setToolTip("选择要搜索的知识库技能")
        skill_menu = QMenu(self.skill_button)
        skill_menu.setObjectName("skillMenu")
        self.skill_button.setMenu(skill_menu)
        self.refresh_skill_menu()
        toolbar.addWidget(self.skill_button)
        toolbar.addStretch()
        tip = QLabel("Shift + Enter 换行")
        tip.setObjectName("muted")
        tip.setWordWrap(True)
        toolbar.addWidget(tip)
        self.send_button = QPushButton()
        self.send_button.setObjectName("send")
        self.send_button.setFixedSize(40, 40)
        self.send_icon = icon("send", "white", 22)
        self.pause_icon = icon("pause", "white", 22)
        self.send_button.clicked.connect(self.send_or_stop)
        self.input.textChanged.connect(self.update_send_button)
        toolbar.addWidget(self.send_button)
        composer_layout.addLayout(toolbar)
        input_layout.addWidget(composer)
        column.addWidget(input_region)
        layout.addWidget(main, 1)
        self.update_controls()

    def update_controls(self):
        remote = self.current_remote()
        self.update_send_button()
        for widget in (self.settings_button, self.context_switch, self.model_combo, self.skill_button):
            widget.setEnabled(not self.busy)
        self.reload_button.setEnabled(not self.busy and not self.loading)
        self.reload_button.setVisible(remote is None)
        self.new_button.setEnabled(not self.busy)
        self.clear_button.setEnabled(not self.busy)
        self.history_list.setEnabled(not self.busy)
        self.upload_button.setEnabled(not self.busy and not self.parsing and not self.closing)

    def has_draft(self):
        return bool(self.input.toPlainText().strip() or self.attachments)

    def update_send_button(self):
        has_draft = self.has_draft()
        available = self.current_remote() is not None or (self.ready and not self.loading)
        pause = self.busy and not has_draft and self.next_draft is None
        if self.busy:
            enabled = self.next_draft is None and (has_draft or not self.stopping)
        else:
            enabled = has_draft and available and not self.parsing
        self.send_button.setEnabled(enabled and not self.closing)
        self.send_button.setIcon(self.pause_icon if pause else self.send_icon)
        if self.next_draft is not None:
            tooltip = "正在切换到新问题…"
        elif pause:
            tooltip = "正在暂停…" if self.stopping else "暂停生成（回车）"
        elif self.busy:
            tooltip = "停止当前回复并发送（回车）"
        else:
            tooltip = "发送消息（回车）"
        self.send_button.setToolTip(tooltip)

    def show_error(self, text, settings=True):
        self.error_text.setText(text)
        self.error_configure.setVisible(settings)
        self.error_banner.show()

    def choose_files(self):
        if not self.check_authentication():
            return
        paths, _ = QFileDialog.getOpenFileNames(self, "选择附件", "", FILE_FILTER)
        if paths:
            self.add_files(paths)

    def add_files(self, paths):
        if self.busy or self.parsing or self.closing:
            return
        if not self.check_authentication():
            return
        existing = {str(Path(a["path"]).resolve()).casefold() for a in self.attachments}
        jobs = []
        for value in paths:
            path = Path(value).expanduser().resolve()
            if str(path).casefold() in existing:
                continue
            if len(self.attachments) >= MAX_FILES:
                self.show_error("每次最多上传 5 个文件，请先移除部分附件。", settings=False)
                break
            item = {"id": uuid.uuid4().hex, "path": str(path), "name": path.name,
                    "size": 0, "text": "", "warnings": [], "status": "parsing"}
            self.attachments.append(item)
            existing.add(str(path).casefold())
            jobs.append(dict(item))
        if not jobs:
            return
        self.parsing = True
        self.refresh_attachments()
        self.update_controls()
        self.file_worker = FileParseWorker(jobs, self)
        self.file_worker.progress.connect(self.status.setText)
        self.file_worker.parsed.connect(self.file_parsed)
        self.file_worker.failed.connect(self.file_failed)
        self.file_worker.finished.connect(self.files_finished)
        self.file_worker.start()

    def file_parsed(self, attachment_id, value):
        for item in self.attachments:
            if item["id"] == attachment_id:
                item.update(value)
                break
        self.refresh_attachments()

    def file_failed(self, attachment_id, error):
        for item in self.attachments:
            if item["id"] == attachment_id:
                item.update(status="error", error=error)
                self.show_error(f"{item['name']}：{error}", settings=False)
                break
        self.refresh_attachments()

    def files_finished(self):
        self.parsing = False
        ready = sum(item["status"] == "ready" for item in self.attachments)
        failed = sum(item["status"] == "error" for item in self.attachments)
        if self.attachments:
            self.status.setText(f"已解析 {ready} 个附件" + (f"，{failed} 个失败，请移除或重新选择" if failed else "，可输入问题一起发送"))
        else:
            self.status.setText("模型已就绪，开始提问吧" if self.ready else "准备就绪后即可开始对话")
        self.update_controls()
        self.finish_close_if_needed()

    def remove_attachment(self, attachment_id):
        self.attachments = [a for a in self.attachments if a["id"] != attachment_id]
        if not self.attachments and self.file_worker and self.file_worker.isRunning():
            self.file_worker.requestInterruption()
        if not any(a["status"] == "error" for a in self.attachments) and self.error_configure.isHidden():
            self.error_banner.hide()
        self.refresh_attachments()

    def refresh_attachments(self):
        while self.attachment_layout.count():
            widget = self.attachment_layout.takeAt(0).widget()
            if widget:
                widget.hide()
                widget.deleteLater()
        for item in self.attachments:
            chip = QFrame()
            chip.setObjectName("attachmentChip")
            chip.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
            row = QHBoxLayout(chip)
            row.setContentsMargins(10, 6, 6, 6)
            row.setSpacing(8)
            if is_image(item):
                preview = QLabel()
                try:
                    pixmap = QPixmap(str(thumbnail_path(item)))
                    preview.setPixmap(pixmap.scaled(44, 44, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                except ValueError:
                    pass
                preview.setFixedSize(44, 44)
                preview.setAlignment(Qt.AlignCenter)
                row.addWidget(preview)
            labels = QVBoxLayout()
            labels.setSpacing(2)
            name = QLabel()
            name.setTextFormat(Qt.PlainText)
            name.setText(name.fontMetrics().elidedText(item["name"], Qt.ElideMiddle, 210))
            labels.addWidget(name)
            if item["status"] == "parsing":
                detail = "正在解析…"
            elif item["status"] == "error":
                detail = "解析失败，请移除后重新选择"
            elif is_image(item):
                detail = f"图片已就绪 · {item['width']} × {item['height']}"
            else:
                detail = f"已解析 · {len(item['text']):,} 字符"
                if item.get("warnings"):
                    detail += " · 有提示"
            status = QLabel(detail)
            status.setObjectName("muted")
            if item["status"] == "error":
                status.setStyleSheet("color: #c16d67; font-size: 11px;")
            labels.addWidget(status)
            row.addLayout(labels)
            remove = tool_button("close", "移除附件", lambda checked=False, value=item["id"]: self.remove_attachment(value))
            remove.setFixedSize(24, 24)
            row.addWidget(remove)
            chip.setToolTip(item["name"] + "\n" + item.get("error", "") + "\n" + "\n".join(item.get("warnings", [])))
            self.attachment_layout.addWidget(chip)
        self.attachment_layout.addStretch()
        self.attachment_scroll.setVisible(bool(self.attachments))
        self.update_send_button()

    def reload_local_model(self):
        if self.loading or self.busy or self.closing or not self.check_authentication():
            return
        try:
            updated = self.config_store.load()
        except (OSError, ValueError, configparser.Error) as exc:
            self.show_error(f"配置读取失败：{exc}", settings=False)
            return
        for key, value in updated.model_options().items():
            setattr(self.config, key, value)
        self.config.max_tokens = updated.max_tokens
        self.load_model()

    def load_model(self):
        if self.loading or self.busy or self.closing:
            return
        if not self.check_authentication():
            return
        self.loading, self.ready = True, False
        self.error_banner.hide()
        self.status.setText("正在启动模型进程…")
        self.update_controls()
        self.loader = LoadWorker(self.engine, self.config.model_options(), self)
        self.loader.progress.connect(self.local_progress)
        self.loader.loaded.connect(self.model_loaded)
        self.loader.failed.connect(self.model_failed)
        self.loader.finished.connect(self.load_finished)
        self.loader.start()

    def model_loaded(self, info):
        self.ready = True
        if self.current_remote() is None and not self.busy:
            self.status.setText(info.get("note") or "模型已就绪，开始提问吧")

    def local_progress(self, text):
        if self.current_remote() is None and not self.busy:
            self.status.setText(text)

    def model_failed(self, message):
        self.ready = False
        if self.current_remote() is None:
            self.status.setText("请检查模型配置后重新加载")
            if not self.closing:
                self.show_error(message, settings=False)

    def load_finished(self):
        self.loading = False
        self.update_controls()
        self.finish_close_if_needed()

    def refresh_history(self):
        self.history_list.blockSignals(True)
        self.history_list.clear()
        for conversation in self.history.conversations:
            item = QListWidgetItem()
            item.setData(Qt.UserRole, conversation["id"])
            item.setSizeHint(QSize(0, 82))
            self.history_list.addItem(item)
            widget = QWidget()
            widget.setObjectName("historyItem")
            item_layout = QVBoxLayout(widget)
            item_layout.setContentsMargins(11, 9, 8, 8)
            top = QHBoxLayout()
            top.setSpacing(3)
            title = HistoryTitle(conversation["title"])
            top.addWidget(title, 1)
            delete = tool_button("trash", "删除此对话", lambda checked=False, cid=conversation["id"]: self.delete_conversation(cid))
            delete.setFixedSize(25, 25)
            top.addWidget(delete)
            item_layout.addLayout(top)
            timestamp = conversation["updated"][:16].replace("T", "  ").replace("-", "/")
            date = QLabel(timestamp)
            date.setObjectName("historyDate")
            item_layout.addWidget(date)
            self.history_list.setItemWidget(item, widget)
            if self.current and self.current["id"] == conversation["id"]:
                self.history_list.setCurrentItem(item)
        self.history_list.blockSignals(False)

    def select_conversation(self, item, previous=None):
        if item is None or self.busy:
            return
        if not self.check_authentication():
            return
        cid = item.data(Qt.UserRole)
        self.current = next(c for c in self.history.conversations if c["id"] == cid)
        self.render_conversation()

    def new_conversation(self):
        if self.busy:
            return
        if not self.check_authentication():
            return
        self.current = None
        if self.config.selected_skills:
            self.config.selected_skills = []
            self.refresh_skill_menu()
            self.save_config()
        self.refresh_history()
        self.render_conversation()
        self.input.clear()
        if self.file_worker and self.file_worker.isRunning():
            self.file_worker.requestInterruption()
        self.attachments = []
        self.refresh_attachments()
        self.input.setFocus()

    def delete_conversation(self, cid):
        if self.busy:
            return
        self.history.delete(cid)
        if self.current and self.current["id"] == cid:
            self.current = self.history.conversations[0] if self.history.conversations else None
            self.render_conversation()
        self.refresh_history()

    def clear_history(self):
        if self.busy or not self.history.conversations:
            return
        if QMessageBox.question(self, "清空历史对话", "确定删除全部历史对话？此操作无法撤销。") == QMessageBox.Yes:
            self.history.clear()
            self.current = None
            self.refresh_history()
            self.render_conversation()

    def render_conversation(self):
        self.follow_output = True
        while self.messages_layout.count():
            item = self.messages_layout.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        if not self.current or not self.current["messages"]:
            self.conversation_title.setText("开始一段新对话")
            self.messages_layout.addStretch(1)
            self.messages_layout.addWidget(self.make_welcome())
            self.messages_layout.addStretch(2)
        else:
            self.conversation_title.setText(self.current["title"])
            for message in self.current["messages"]:
                self.add_bubble(message)
            self.messages_layout.addStretch()
            QTimer.singleShot(0, self.follow_bottom)

    def make_welcome(self):
        outer = QWidget()
        row = QHBoxLayout(outer)
        row.setContentsMargins(0, 0, 0, 0)
        row.addStretch()
        content = QWidget()
        content.setMaximumWidth(790)
        column = QVBoxLayout(content)
        column.setSpacing(17)
        mark = QLabel()
        mark.setPixmap(icon("spark", "#636ee7", 50).pixmap(50, 50))
        column.addWidget(mark)
        eyebrow = QLabel("YOUR LOCAL AI ASSISTANT")
        eyebrow.setObjectName("eyebrow")
        column.addWidget(eyebrow)
        title = QLabel("你好，有什么可以帮你？")
        title.setObjectName("heroTitle")
        title.setWordWrap(True)
        column.addWidget(title)
        desc = QLabel("从一个问题开始，让灵感和答案在这里发生。\n使用本地模型，也可以连接远程模型服务。")
        desc.setObjectName("heroDescription")
        desc.setWordWrap(True)
        desc.setStyleSheet("line-height: 1.8; color: #8b95aa; font-size: 14px;")
        column.addWidget(desc)
        column.addSpacing(17)
        for title, prompt in (("写作与表达", "请帮我写一份简洁的工作周报模板。"),
                              ("知识与学习", "请用容易理解的方式解释什么是大语言模型。"),
                              ("思路与规划", "请帮我制定一个为期一周的 Python 学习计划。")):
            button = QPushButton(title + "   →")
            button.setObjectName("suggestion")
            button.clicked.connect(lambda checked=False, text=prompt: self.fill_prompt(text))
            column.addWidget(button)
        row.addWidget(content, 3)
        row.addStretch()
        return outer

    def fill_prompt(self, text):
        self.input.setPlainText(text)
        self.input.setFocus()

    def add_bubble(self, message):
        row_widget = QWidget()
        row_widget.setObjectName("messageRow")
        row_widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        container = QHBoxLayout(row_widget)
        container.setContentsMargins(0, 0, 0, 0)
        container.setSpacing(0)
        column = QWidget()
        column.setMaximumWidth(920)
        container.addStretch()
        container.addWidget(column, 1)
        container.addStretch()
        row = QHBoxLayout(column)
        row.setContentsMargins(0, 0, 0, 0)
        bubble = MessageBubble(message, reference_lookup=self.knowledge.reference_text)
        if message["role"] == "user":
            row.addStretch(1)
            row.addWidget(bubble, 2)
        else:
            row.addWidget(bubble)
        self.messages_layout.addWidget(row_widget)
        return bubble

    def scroll_bottom(self):
        bar = self.scroll.verticalScrollBar()
        bar.setValue(bar.maximum())

    def follow_bottom(self):
        if self.follow_output:
            self.scroll_bottom()

    def user_scrolled(self, *args):
        self.follow_output = False
        QTimer.singleShot(0, self.update_scroll_follow)

    def update_scroll_follow(self):
        bar = self.scroll.verticalScrollBar()
        self.follow_output = bar.maximum() - bar.value() < 70

    def eventFilter(self, watched, event):
        if hasattr(self, "scroll") and watched is self.scroll.viewport() and event.type() == QEvent.Wheel:
            self.user_scrolled()
        return super().eventFilter(watched, event)

    def send_or_stop(self):
        if self.closing or self.next_draft is not None:
            return
        if self.has_draft():
            self.send_message()
        elif self.busy:
            self.stop_generation()

    def send_message(self):
        if self.closing or self.next_draft is not None or not self.check_authentication():
            return
        text = self.input.toPlainText().strip()
        if (not text and not self.attachments) or self.parsing:
            return
        remote = self.current_remote()
        if any(item["status"] != "ready" for item in self.attachments):
            self.show_error("有附件尚未成功解析，请移除失败的附件或重新选择后发送。", settings=False)
            return
        if remote is None and (not self.ready or self.loading):
            self.show_error(f"本地模型尚未就绪。请检查 {CONFIG_PATH}，或选择已配置的远程模型。", settings=False)
            return
        if remote is None and not self.engine.supports_vision and any(is_image(item) for item in self.attachments):
            self.show_error("当前本地模型未启用图片输入，请加载带视觉投影的 Qwen3-VL 或选择支持图片的远程模型。", settings=False)
            return
        draft = {"text": self.input.toPlainText(), "attachments": copy.deepcopy(self.attachments)}
        self.input.clear()
        self.attachments = []
        self.refresh_attachments()
        self.input.setFocus()
        if self.busy:
            self.next_draft = draft
            self.stop_generation()
        else:
            self.start_message(draft)

    def start_message(self, draft):
        remote = self.current_remote()
        self.sent_draft = draft
        text = draft["text"].strip()
        images_present = any(is_image(a) for a in draft["attachments"])
        text = text or ("请结合上传的图片和附件进行分析。" if images_present else "请总结附件的主要内容。")
        fields = ("id", "name", "size", "text", "warnings", "truncated", "kind", "asset", "mime_type", "width", "height")
        attachments = [{key: item[key] for key in fields if key in item} for item in draft["attachments"]]
        if self.current is None:
            self.current = self.history.create()
        if not self.current["messages"]:
            self.current["title"] = " ".join(text.split())[:40]
        message = {"role": "user", "content": text, "time": now()}
        if attachments:
            message["attachments"] = attachments
        self.current["messages"].append(message)
        messages = self.history.messages_for_model(
            self.current, self.config.use_context, include_images=remote is not None or self.engine.supports_vision,
        )
        model_name = self.config.selected_model if remote else "本地模型"
        self.active_message = {"role": "assistant", "content": "", "status": "pending", "time": now(),
                               "notices": [], "model": model_name}
        self.think_stream = ThinkStream() if remote is None else None
        self.current["messages"].append(self.active_message)
        self.history.touch(self.current)
        self.refresh_history()
        self.render_conversation()
        # The active bubble is the final row before the trailing stretch.
        row = self.messages_layout.itemAt(self.messages_layout.count() - 2).widget()
        self.active_bubble = row.findChild(MessageBubble)
        self.busy = True
        self.update_controls()
        if remote is None:
            self.engine.begin_turn()
        self.chat_worker = ChatWorker(self.engine, copy.deepcopy(self.config), messages,
                                      remote=copy.deepcopy(remote), model=self.config.selected_model,
                                      parent=self, knowledge=self.knowledge)
        self.chat_worker.delta.connect(self.receive_delta)
        self.chat_worker.phase.connect(self.status.setText)
        self.chat_worker.notice.connect(self.receive_notice)
        self.chat_worker.references.connect(self.receive_references)
        self.chat_worker.result.connect(self.chat_result)
        self.chat_worker.failed.connect(self.chat_failed)
        self.chat_worker.image_failed.connect(self.chat_image_failed)
        self.chat_worker.stopped.connect(self.chat_stopped)
        self.chat_worker.finished.connect(self.chat_finished)
        self.chat_worker.start()

    def receive_delta(self, text):
        if self.stopping:
            return
        if self.think_stream is None:
            self.append_output("", text)
        else:
            self.append_output(*self.think_stream.feed(text))

    def append_output(self, reasoning, answer):
        if reasoning:
            self.active_message["reasoning"] = self.active_message.get("reasoning", "") + reasoning
        self.active_message["content"] += answer
        self.dirty = True

    def finish_output(self):
        if self.think_stream is not None:
            self.append_output(*self.think_stream.finish())
            self.think_stream = None

    def receive_notice(self, text):
        self.active_message["notices"].append(text)
        self.dirty = True

    def receive_references(self, references):
        self.active_message["knowledge_references"] = references
        self.dirty = True

    def flush_stream(self):
        if self.dirty and self.active_bubble:
            self.active_bubble.refresh(thinking=self.think_stream is not None and self.think_stream.thinking)
            self.dirty = False
            if self.follow_output:
                QTimer.singleShot(0, self.follow_bottom)

    def autosave(self):
        if self.busy:
            try:
                self.history.save()
            except OSError as exc:
                self.show_error(f"历史记录保存失败：{exc}")

    def chat_result(self, result):
        self.finish_output()
        self.active_message["status"] = "done"
        self.active_message["elapsed_seconds"] = result["elapsed"]
        self.active_message["meta"] = f"{result.get('source', '本地模型')} · {result['elapsed']:.1f} 秒"
        if result.get("finish_reason") == "length":
            self.active_message["meta"] += " · 已达到输出上限，可提高最大输出 tokens 后继续提问"
        if self.active_message["content"].strip() or not self.active_message.get("reasoning"):
            self.status.setText("回答完成")
        else:
            self.active_message["meta"] += " · 未生成正文"
            self.status.setText("未生成正文")

    def chat_failed(self, error):
        self.finish_output()
        self.active_message["status"] = "error"
        self.active_message["meta"] = "生成失败：" + error
        if not self.active_message["content"]:
            self.active_message["content"] = "本次回答未完成，请检查错误提示后重试。"
        self.status.setText("生成失败，请重试")
        if self.chat_worker.remote is not None:
            if not self.closing:
                self.show_error(error)
        elif self.engine.process is None or not self.engine.process.is_alive():
            self.ready = False
            if not self.closing:
                self.show_error(error, settings=False)

    def chat_image_failed(self, error):
        self.chat_failed(error)
        if self.restore_image_draft():
            self.show_error(error, settings=False)
            self.status.setText("图片请求未完成，问题和附件已保留，可切换模型后重试")

    def restore_image_draft(self):
        if not self.sent_draft or self.closing or self.next_draft is not None or self.has_draft():
            return False
        self.input.setPlainText(self.sent_draft["text"])
        self.attachments = copy.deepcopy(self.sent_draft["attachments"])
        self.refresh_attachments()
        return True

    def chat_stopped(self):
        self.finish_output()
        self.active_message["status"] = "cancelled"
        replaced = self.next_draft is not None
        paused = self.stopping and not replaced
        self.active_message["meta"] = "已暂停生成" if paused else "已停止生成"
        if not self.active_message["content"]:
            self.active_message["content"] = "已暂停本次回答。" if paused else "已停止本次回答。"
        if replaced:
            self.status.setText("正在切换到新问题…")
        else:
            self.status.setText("已暂停，可继续提问" if paused else "已停止，可继续提问")
        if has_images(self.chat_worker.messages):
            self.restore_image_draft()

    def chat_finished(self):
        self.dirty = True
        self.flush_stream()
        self.history.touch(self.current)
        self.refresh_history()
        self.busy = False
        self.stopping = False
        self.active_bubble = None
        self.active_message = None
        self.sent_draft = None
        self.chat_worker.deleteLater()
        self.chat_worker = None
        draft, self.next_draft = self.next_draft, None
        if draft is not None and not self.closing:
            remote = self.current_remote()
            if remote is None and (self.engine.process is None or not self.engine.process.is_alive()):
                self.ready = False
            if not self.auth_locked and (remote is not None or (self.ready and not self.loading)):
                self.start_message(draft)
                return
            # Keep the requested prompt and anything typed while cancellation was pending.
            texts = (draft["text"], self.input.toPlainText())
            self.input.setPlainText("\n\n".join(text for text in texts if text))
            self.attachments = draft["attachments"] + self.attachments
            self.refresh_attachments()
            if not self.auth_locked:
                self.status.setText("新问题已保留，重新加载模型后可发送")
        self.update_controls()
        self.finish_close_if_needed()

    def stop_generation(self):
        if self.busy:
            if not self.stopping:
                self.stopping = True
                self.chat_worker.cancel()
            self.status.setText("正在切换到新问题…" if self.next_draft is not None else "正在暂停生成…")
            self.update_send_button()
            self.input.setFocus()

    def context_changed(self, enabled):
        self.config.use_context = enabled
        self.save_config()

    def refresh_skill_menu(self):
        try:
            skills = self.knowledge.skills()
        except sqlite3.Error:
            skills = {}
        self.config.selected_skills = [key for key in self.config.selected_skills if key in skills]
        self.skill_button.setVisible(bool(skills))
        menu = self.skill_button.menu()
        menu.clear()
        self.skill_checks = {}
        for key, name in skills.items():
            item = QWidgetAction(menu)
            option = QCheckBox(name.replace("&", "&&"))
            option.setChecked(key in self.config.selected_skills)
            option.toggled.connect(self.skills_changed)
            item.setDefaultWidget(option)
            menu.addAction(item)
            self.skill_checks[key] = option
        self.refresh_skill_label()

    def skills_changed(self):
        self.config.selected_skills = [key for key, option in self.skill_checks.items() if option.isChecked()]
        self.refresh_skill_label()
        self.save_config()

    def refresh_skill_label(self):
        count = len(self.config.selected_skills)
        self.skill_button.setText(f"技能 ({count})" if count else "技能")
        if self.skill_button.property("hasSelection") != bool(count):
            self.skill_button.setProperty("hasSelection", bool(count))
            style = self.skill_button.style()
            style.unpolish(self.skill_button)
            style.polish(self.skill_button)

    def save_config(self):
        try:
            self.config_store.save(self.config)
            return True
        except OSError as exc:
            self.show_error(f"配置保存失败：{exc}")
            return False

    def current_remote(self):
        return next((r for r in self.config.remotes if r.id == self.config.selected_provider
                     and self.config.selected_model in r.models), None)

    def refresh_models(self):
        selected = (self.config.selected_provider, self.config.selected_model)
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        self.model_combo.addItem("本地模型", ("local", ""))
        for remote in self.config.remotes:
            for model in remote.models:
                self.model_combo.addItem(model, (remote.id, model))
                self.model_combo.setItemData(self.model_combo.count() - 1,
                                            remote.name + "\n" + remote.base_url, Qt.ToolTipRole)
        index = next((i for i in range(self.model_combo.count()) if self.model_combo.itemData(i) == selected), 0)
        self.model_combo.setCurrentIndex(index)
        self.config.selected_provider, self.config.selected_model = self.model_combo.itemData(index)
        self.model_combo.blockSignals(False)
        self.update_controls()

    def model_selection_changed(self, index):
        if index < 0:
            return
        self.config.selected_provider, self.config.selected_model = self.model_combo.itemData(index)
        self.save_config()
        self.error_banner.hide()
        if self.current_remote() is not None:
            self.status.setText("已选择远程模型，可开始提问")
        elif not self.ready and not self.loading:
            self.load_model()
        else:
            self.status.setText("本地模型已就绪" if self.ready else "正在加载本地模型…")
        self.update_controls()

    def open_settings(self):
        if self.busy:
            return
        if not self.check_authentication():
            return
        dialog = SettingsDialog(self.config, self, auth_store=self.auth_store, knowledge=self.knowledge)
        result = dialog.exec_()
        previous_skills = self.config.selected_skills
        self.refresh_skill_menu()
        if result == QDialog.Accepted:
            dialog.value.selected_skills = self.config.selected_skills.copy()
            try:
                self.config_store.save(dialog.value)
            except OSError as exc:
                self.show_error(f"配置保存失败：{exc}")
                return
            self.config = dialog.value
            self.arm_authentication()
            self.refresh_models()
            if self.current_remote() is None and not self.ready and not self.loading:
                self.load_model()
            else:
                if dialog.activation_updated and self.auth_store is not None:
                    self.status.setText(f"授权已更新，到期时间：{self.auth_store.expiry_text()}")
                else:
                    self.status.setText("配置已保存")
        elif self.config.selected_skills != previous_skills:
            self.save_config()

    def arm_authentication(self):
        if self.auth_store is None or self.closing:
            return
        policy = self.auth_store.settings()
        self.config.license_months = policy.validity_months
        self.config.license_warning_days = policy.warning_days
        self.config.license_token = policy.token
        self.auth_poll.start(30000)
        session = self.auth_store.valid_session()
        remaining = (session.expires_at - self.auth_store.clock().timestamp()) if session else 0
        self.auth_deadline.start(max(1, min(2147483647, int(remaining * 1000))))
        message = self.auth_store.warning_message()
        self.license_warning.setText(message)
        self.license_banner.setVisible(bool(message))

    def check_authentication(self):
        if self.auth_store is None:
            return True
        if self.closing or self.auth_locked:
            return False
        if self.auth_store.valid_session() is not None:
            self.arm_authentication()
            return True
        from .login import LoginDialog
        self.auth_locked = True
        self.auth_poll.stop()
        self.auth_deadline.stop()
        if self.chat_worker and self.chat_worker.isRunning():
            self.chat_worker.cancel()
        if self.file_worker and self.file_worker.isRunning():
            self.file_worker.requestInterruption()
        for dialog in self.findChildren(SettingsDialog):
            dialog.reject()
        self.hide()
        app = QApplication.instance()
        previous_quit = app.quitOnLastWindowClosed()
        app.setQuitOnLastWindowClosed(False)
        dialog = LoginDialog(self.auth_store)
        accepted = dialog.exec_() == QDialog.Accepted and self.auth_store.valid_session() is not None
        app.setQuitOnLastWindowClosed(previous_quit)
        if accepted:
            self.auth_locked = False
            self.show()
            self.raise_()
            self.activateWindow()
            self.arm_authentication()
            self.update_controls()
            return True
        self.exit_after_auth = True
        self.close()
        return False

    def finish_close_if_needed(self):
        if self.closing:
            QTimer.singleShot(0, self.close)

    def closeEvent(self, event):
        active = any(worker and worker.isRunning() for worker in (self.loader, self.chat_worker, self.file_worker))
        if active:
            self.closing = True
            self.engine.closing = True
            self.engine.cancel()
            if self.chat_worker and self.chat_worker.isRunning():
                self.chat_worker.cancel()
            if self.file_worker and self.file_worker.isRunning():
                self.file_worker.requestInterruption()
            self.status.setText("正在释放模型并关闭…")
            self.setEnabled(False)
            event.ignore()
            return
        self.engine.shutdown()
        self.closing = True
        if self.auth_store is not None:
            self.auth_poll.stop()
            self.auth_deadline.stop()
        if self.exit_after_auth:
            QTimer.singleShot(0, QApplication.instance().quit)
        super().closeEvent(event)
