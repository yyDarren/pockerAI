from __future__ import annotations

import math
import re

from PyQt5.QtCore import QByteArray, QRegularExpression, QSize, Qt, QUrl, pyqtSignal
from PyQt5.QtGui import QColor, QDesktopServices, QIcon, QPainter, QPixmap, QTextCharFormat, QTextDocument
from PyQt5.QtSvg import QSvgRenderer
from PyQt5.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFrame, QGridLayout,
                             QHBoxLayout, QLabel, QPlainTextEdit, QSizePolicy, QTextBrowser, QTextEdit, QToolButton,
                             QVBoxLayout)
from .image_files import is_image, thumbnail_path
from .paths import BUNDLE_ROOT

PATHS = {
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "trash": '<path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7M14 10v7"/>',
    "settings": '<path d="m9 3-.5 3-2 1-2.7-1-2 3.5L4 11v2l-2.2 1.5 2 3.5 2.7-1 2 1 .5 3h4l.5-3 2-1 2.7 1 2-3.5L18 13v-2l2.2-1.5-2-3.5-2.7 1-2-1L13 3Z"/><circle cx="11" cy="12" r="3"/>',
    "send": '<path d="m5 12 7-7 7 7M12 5v15"/>',
    "pause": '<path d="M9 5v14m6-14v14" stroke-width="2.5"/>',
    "chevron": '<path d="m7 10 5 5 5-5"/>',
    "chevronRight": '<path d="m10 7 5 5-5 5"/>',
    "refresh": '<path d="M20 7v5h-5M20 12a8 8 0 1 0-2 5"/>',
    "spark": '<path d="m12 2 2.5 7.5L22 12l-7.5 2.5L12 22l-2.5-7.5L2 12l7.5-2.5Z"/>',
    "close": '<path d="m6 6 12 12M18 6 6 18"/>',
    "model": '<rect x="5" y="5" width="14" height="14" rx="3"/><path d="M9 2v3M15 2v3M9 19v3M15 19v3M2 9h3M2 15h3M19 9h3M19 15h3"/><rect x="9" y="9" width="6" height="6" rx="1"/>',
    "attach": '<path d="m9 14 7-7a3 3 0 0 1 4 4L10 21a5 5 0 0 1-7-7L13 4a3 3 0 0 1 4 4l-9 9a1 1 0 0 1-2-2l8-8"/>',
    "edit": '<path d="m15 4 5 5M4 16 16 4a3 3 0 0 1 4 4L8 20H4Z"/>',
}


def icon(name, color="#7d879f", size=20):
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">{PATHS[name]}</svg>'
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(QByteArray(svg.encode())).render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)


def tool_button(name, tooltip, callback=None):
    button = QToolButton()
    button.setIcon(icon(name))
    button.setIconSize(QSize(18, 18))
    button.setToolTip(tooltip)
    button.setCursor(Qt.PointingHandCursor)
    button.setFixedSize(32, 32)
    if callback:
        button.clicked.connect(callback)
    return button


def app_icon():
    path = BUNDLE_ROOT / "assets" / "pocker_ai.ico"
    return QIcon(str(path)) if path.is_file() else icon("spark", "#5864df", 32)


def fit_window_to_screen(window, screen, *, center=False):
    area = screen.availableGeometry().adjusted(10, 10, -10, -10)
    frame = window.frameGeometry()
    decoration_size = frame.size() - window.size()
    window.resize(window.size().boundedTo(area.size() - decoration_size))
    frame.setSize(window.size() + decoration_size)
    if center:
        frame.moveCenter(area.center())
    x = max(area.left(), min(frame.x(), area.right() - frame.width() + 1))
    y = max(area.top(), min(frame.y(), area.bottom() - frame.height() + 1))
    frame.moveTo(x, y)
    if window.pos() != frame.topLeft():
        window.move(frame.topLeft())


STYLE = """
QMainWindow, QDialog { background: #ffffff; color: #24314d; }
QWidget { font-family: 'Microsoft YaHei UI', 'Segoe UI'; font-size: 13px; color: #24314d; }
QFrame#sidebar { background: #f5f6fa; border-right: 1px solid #e7eaf2; }
QLabel#muted { color: #929cb1; font-size: 12px; }
QLabel#sectionTitle { color: #8993aa; font-size: 14px; font-weight: 600; }
QLabel#historyTitle { font-size: 15px; }
QLabel#historyDate { color: #939db2; font-size: 12px; }
QLabel#pageTitle { font-size: 17px; font-weight: 600; }
QLabel#heroTitle { font-size: 30px; font-weight: 600; color: #263351; }
QLabel#heroDescription { color: #8b95aa; font-size: 14px; }
QLabel#eyebrow { color: #6973cd; font-size: 11px; font-weight: 600; letter-spacing: 2px; }
QLabel#status { color: #818ba2; font-size: 12px; }
QFrame#header { border-bottom: 1px solid #eef0f6; background: white; }
QPushButton { background: white; border: 1px solid #dfe4ef; border-radius: 9px; padding: 9px 16px; color: #626f8d; }
QPushButton:hover { background: #f6f7ff; border-color: #b9c0ed; }
QPushButton:disabled { background: #f5f6f9; color: #b5bdce; border-color: #eef0f5; }
QPushButton#primary { background: #535fe1; color: white; border: 0; font-weight: 600; }
QPushButton#primary:hover { background: #4652cd; }
QPushButton#primary:disabled { background: #c6cbef; color: white; }
QPushButton#danger { color: #cf6d70; border-color: #f1d6d7; background: #fffafa; }
QPushButton#textButton { border: 0; background: transparent; padding: 5px; color: #7c879f; }
QPushButton#suggestion { background: #fbfbfe; text-align: left; padding: 18px; border-radius: 12px; }
QPushButton#suggestion:hover { background: #f4f4ff; border-color: #bec5f3; }
QToolButton { background: transparent; border: 0; border-radius: 7px; padding: 5px; }
QToolButton:hover { background: #e9ecf6; }
QToolButton:disabled { background: transparent; }
QListWidget { border: 0; outline: 0; background: transparent; padding: 0; }
QListWidget::item { border-radius: 10px; margin: 3px 0; border-left: 2px solid transparent; }
QListWidget::item:selected { background: #e9ecfa; border-left: 2px solid #6972f0; }
QListWidget::item:hover:!selected { background: #eef0f6; }
QScrollArea { background: white; border: 0; }
QWidget#settingsContent, QWidget#chatContent { background: white; }
QWidget#messageRow, QWidget#historyItem { background: transparent; }
QScrollBar:vertical { width: 6px; background: transparent; margin: 3px 0; }
QScrollBar::handle:vertical { background: #d4d9e5; border-radius: 3px; min-height: 32px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QFrame#composer { border: 1px solid #dfe3f1; border-radius: 18px; background: white; }
QFrame#attachmentChip { background: #f5f6ff; border: 1px solid #e4e8f5; border-radius: 9px; }
QWidget#attachmentContainer { background: white; }
QLabel#attachmentNames { color: #6674a9; font-size: 12px; }
QFrame#composer:focus-within { border-color: #8993ed; }
QTextEdit#input { border: 0; background: transparent; padding: 5px 2px; font-size: 16px; color: #27344f; selection-background-color: #dfe3ff; }
QFrame#composerLine { background: #edf0f6; max-height: 1px; }
QPushButton#send { background: #535fe1; border: 0; border-radius: 12px; padding: 0; }
QPushButton#send:hover { background: #4652cd; }
QPushButton#send:disabled { background: #c6cbef; }
QToolButton#composerUpload, QToolButton#skillSelector, QComboBox#modelSelector {
    background: #f7f8fd; border: 1px solid #e2e7f3; border-radius: 9px;
    color: #4c5977; padding: 0 10px; font-size: 13px;
}
QToolButton#composerUpload:hover, QToolButton#skillSelector:hover, QComboBox#modelSelector:hover {
    background: #eff2fc; border-color: #cfd7f2;
}
QToolButton#composerUpload:focus, QToolButton#skillSelector:focus, QComboBox#modelSelector:focus {
    border-color: #929bed;
}
QToolButton#composerUpload:disabled, QToolButton#skillSelector:disabled, QComboBox#modelSelector:disabled {
    background: #f8f9fc; border-color: #edf0f6; color: #9aa4b9;
}
QToolButton#skillSelector[hasSelection="true"]:enabled { color: #4d5bd1; background: #eef1ff; }
QToolButton#skillSelector::menu-indicator, QComboBox#modelSelector::down-arrow { image: none; width: 0; height: 0; }
QComboBox#modelSelector { padding-right: 28px; }
QComboBox#modelSelector::drop-down { width: 25px; border: 0; }
QComboBox#modelSelector QAbstractItemView {
    background: white; border: 1px solid #dfe5f3; padding: 4px;
    selection-background-color: #eef1ff; selection-color: #4d5bd1;
}
QMenu#skillMenu QCheckBox { padding: 6px 10px; color: #4c5977; border-radius: 6px; }
QMenu#skillMenu QCheckBox:hover, QMenu#skillMenu QCheckBox:focus { background: #eef1ff; }
QMenu { background: white; border: 1px solid #e0e5ef; padding: 6px; border-radius: 8px; }
QMenu::item { padding: 8px 25px 8px 12px; }
QMenu::item:selected { background: #eef1ff; }
QFrame#userBubble { background: #e8f2fc; border-radius: 18px; }
QFrame#assistantBubble { background: transparent; }
QToolButton#reasoningToggle { color: #747e90; font-size: 12px; padding: 4px 0; }
QLabel#messageMeta { color: #9aa3b7; font-size: 11px; }
QLabel#messageNotice { background: #f7f8fc; border: 1px solid #ebedf5; border-radius: 8px; padding: 10px; color: #7c86a1; font-size: 11px; }
QFrame#errorBanner { background: #fff5f3; border: 1px solid #f5dcd5; border-radius: 10px; }
QLabel#errorText { color: #b86b55; font-size: 12px; }
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit { background: #fafbfe; border: 1px solid #e2e6f0; border-radius: 7px; padding: 7px; selection-background-color: #dce1ff; }
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus { border-color: #929aed; }
QGroupBox { border: 1px solid #e7eaf2; border-radius: 12px; margin-top: 12px; padding: 16px; }
QGroupBox::title { subcontrol-origin: margin; left: 15px; padding: 0 6px; color: #5d69d5; font-weight: 600; }
QTableWidget { background: white; alternate-background-color: #fafbff; border: 1px solid #e5e9f2; border-radius: 8px; gridline-color: #eef0f5; }
QHeaderView::section { background: #f7f8fc; color: #7f89a0; border: 0; padding: 9px; font-weight: 400; }
QCheckBox { spacing: 7px; color: #7a859d; }
QCheckBox::indicator { width: 15px; height: 15px; }
QToolTip { background: #29354d; color: white; border: 0; padding: 7px; }
"""


class ChatInput(QTextEdit):
    submitted = pyqtSignal()
    files_added = pyqtSignal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptRichText(False)

    def canInsertFromMimeData(self, source):
        return any(url.isLocalFile() for url in source.urls()) or super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source):
        paths = [url.toLocalFile() for url in source.urls() if url.isLocalFile()]
        if paths:
            self.files_added.emit(paths)
        else:
            super().insertFromMimeData(source)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and not event.modifiers() & Qt.ShiftModifier:
            if not event.isAutoRepeat():
                self.submitted.emit()
            event.accept()
        else:
            super().keyPressEvent(event)


COMPOSER_CONTROL_HEIGHT = 34


class HistoryTitle(QLabel):
    def __init__(self, title):
        super().__init__(title)
        self.full_title = title
        self.setObjectName("historyTitle")
        self.setTextFormat(Qt.PlainText)
        self.setToolTip(title)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.setText(self.fontMetrics().elidedText(self.full_title, Qt.ElideRight, self.contentsRect().width()))


class ComposerComboBox(QComboBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("modelSelector")
        self.arrow = icon("chevron", "#6574aa", 14)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        mode = QIcon.Normal if self.isEnabled() else QIcon.Disabled
        self.arrow.paint(painter, self.width() - 24, (self.height() - 14) // 2, 14, 14, mode=mode)


class Switch(QCheckBox):
    def __init__(self, text, parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(COMPOSER_CONTROL_HEIGHT)

    def sizeHint(self):
        return QSize(53 + self.fontMetrics().horizontalAdvance(self.text()), COMPOSER_CONTROL_HEIGHT)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        border = "#929bed" if self.hasFocus() else "#cfd7f2" if self.underMouse() and self.isEnabled() else "#e2e7f3"
        painter.setPen(QColor(border))
        painter.setBrush(QColor("#eff2fc" if self.underMouse() and self.isEnabled() else "#f7f8fd"))
        painter.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 9, 9)
        y = (self.height() - 16) // 2
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#5864df" if self.isChecked() and self.isEnabled() else "#c9d2e8"))
        painter.drawRoundedRect(9, y, 28, 16, 8, 8)
        painter.setBrush(QColor("white"))
        painter.drawEllipse(24 if self.isChecked() else 11, y + 2, 12, 12)
        painter.setPen(QColor("#4c5977" if self.isEnabled() else "#9aa4b9"))
        painter.drawText(44, 0, self.width() - 44, self.height(), Qt.AlignVCenter, self.text())


class SafeBrowser(QTextBrowser):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.NoFrame)
        self.setStyleSheet("background: transparent; border: 0; font-size: 16px; color: #283650;")
        self.document().setDefaultStyleSheet("p { margin-top: 4px; margin-bottom: 10px; } pre { background: #f5f6fa; padding: 12px; } code { font-family: Consolas; } a { color: #5664dd; } th, td { padding: 6px; }")
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setOpenLinks(False)
        self.anchorClicked.connect(self.open_link)
        self.document().documentLayout().documentSizeChanged.connect(self.adjust_height)

    def loadResource(self, kind, url):
        # Do not automatically load URLs/local files embedded in model output.
        return None

    def open_link(self, url: QUrl):
        if url.scheme() in ("http", "https"):
            QDesktopServices.openUrl(url)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.document().setTextWidth(max(30, self.viewport().width()))
        self.adjust_height()

    def adjust_height(self, *args):
        height = math.ceil(self.document().size().height()) + 6
        if height != self.height():
            self.setFixedHeight(max(30, height))


class MessageBubble(QFrame):
    ELAPSED_IN_META = re.compile(r" · (\d+(?:\.\d+)?) 秒(?= · |$)")
    CITATION_NUMBER = r"知识\s*([0-9]{1,3})"
    CITATION = rf"[\[【]\s*{CITATION_NUMBER}(?:\s*[|｜、,，;；]\s*{CITATION_NUMBER})*\s*[\]】]"
    LIST_HEADING = re.compile(r"( {0,3}\d+[.)] +)\*\*.+?\*\* {2,}$")

    def __init__(self, message, parent=None, reference_lookup=None):
        super().__init__(parent)
        self.message = message
        self.reference_lookup = reference_lookup
        self.references = {}
        user = message["role"] == "user"
        self.setObjectName("userBubble" if user else "assistantBubble")
        layout = QVBoxLayout(self)
        margins = (13, 7, 13, 7) if user else (0, 0, 0, 0)
        layout.setContentsMargins(*margins)
        layout.setSpacing(5)
        self.attachment_label = QLabel()
        self.attachment_label.setObjectName("attachmentNames")
        self.attachment_label.setWordWrap(True)
        self.attachment_label.setTextFormat(Qt.PlainText)
        layout.addWidget(self.attachment_label)
        self.image_previews = QFrame()
        self.preview_layout = QGridLayout(self.image_previews)
        self.preview_layout.setContentsMargins(0, 0, 0, 0)
        self.preview_layout.setSpacing(8)
        self.preview_assets = None
        layout.addWidget(self.image_previews)
        self.log_label = QLabel()
        self.log_label.setObjectName("messageNotice")
        self.log_label.setWordWrap(True)
        self.log_label.setTextFormat(Qt.PlainText)
        self.log_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        if user:
            layout.addWidget(self.log_label)
        else:
            self.reasoning_panel = QFrame()
            reasoning_layout = QVBoxLayout(self.reasoning_panel)
            reasoning_layout.setContentsMargins(0, 0, 0, 0)
            reasoning_layout.setSpacing(2)
            self.reasoning_toggle = QToolButton()
            self.reasoning_toggle.setObjectName("reasoningToggle")
            self.reasoning_toggle.setCheckable(True)
            self.reasoning_toggle.setCursor(Qt.PointingHandCursor)
            self.reasoning_toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            self.reasoning_toggle.setLayoutDirection(Qt.RightToLeft)
            self.reasoning_toggle.setIconSize(QSize(14, 14))
            self.reasoning_arrows = (
                icon("chevronRight", "#747e90", 14),
                icon("chevron", "#747e90", 14),
            )
            reasoning_layout.addWidget(self.reasoning_toggle, alignment=Qt.AlignLeft)
            self.reasoning_details = QFrame()
            details_layout = QVBoxLayout(self.reasoning_details)
            details_layout.setContentsMargins(0, 0, 0, 0)
            details_layout.setSpacing(6)
            details_layout.addWidget(self.log_label)
            self.reasoning_browser = SafeBrowser()
            self.reasoning_browser.setStyleSheet("background: transparent; border: 0; font-size: 13px; color: #65718b;")
            details_layout.addWidget(self.reasoning_browser)
            reasoning_layout.addWidget(self.reasoning_details)
            self.was_thinking = False
            self.reasoning_toggle.toggled.connect(self.toggle_reasoning)
            self.toggle_reasoning(False)
            layout.addWidget(self.reasoning_panel)
        self.browser = SafeBrowser()
        if not user:
            self.browser.anchorClicked.connect(self.preview_reference)
        self.browser.setContextMenuPolicy(Qt.CustomContextMenu)
        self.browser.customContextMenuRequested.connect(self.show_message_menu)
        if user:
            self.browser.ensurePolished()
            metrics = self.browser.fontMetrics()
            lines = message.get("content", "").splitlines()
            text_width = max((metrics.horizontalAdvance(line) for line in lines), default=0)
            width = 620 if message.get("attachments") else max(54, min(620, text_width + 42))
            self.setMaximumWidth(width)
        layout.addWidget(self.browser)
        self.meta = QLabel()
        self.meta.setObjectName("messageMeta")
        self.meta.setWordWrap(True)
        self.meta.setTextFormat(Qt.PlainText)
        layout.addWidget(self.meta)
        self.refresh()

    def copy_content(self):
        QApplication.clipboard().setText(self.message.get("content", ""))

    def show_message_menu(self, position):
        menu = self.browser.createStandardContextMenu(position)
        menu.addSeparator()
        menu.addAction("复制消息", self.copy_content)
        menu.exec_(self.browser.viewport().mapToGlobal(position))
        menu.deleteLater()

    def toggle_reasoning(self, expanded):
        self.reasoning_details.setVisible(expanded)
        self.reasoning_toggle.setIcon(self.reasoning_arrows[expanded])
        self.reasoning_toggle.setToolTip("收起思考过程" if expanded else "展开思考过程")

    @classmethod
    def answer_markdown(cls, text):
        # Qt renders Markdown hard breaks as separate numbered blocks. A Unicode
        # line separator preserves a visual break within the same list item.
        lines = text.split("\n")
        fence = ""
        for index in range(len(lines) - 1):
            line = lines[index]
            if line is None:
                continue
            marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
            if marker:
                token = marker[1]
                if not fence:
                    fence = token
                elif token.startswith(fence) and not line[marker.end():].strip():
                    fence = ""
                continue
            heading = cls.LIST_HEADING.fullmatch(line) if not fence else None
            if heading is None:
                continue
            indent = " " * len(heading[1])
            following = lines[index + 1]
            if not following.startswith(indent):
                continue
            continuation = following[len(indent):]
            if re.match(r"\S", continuation) and not re.match(r"(?:\d+[.)]|[-+*>#])\s", continuation):
                lines[index] = line.rstrip() + "\u2028" + continuation
                lines[index + 1] = None
        return "\n".join(line for line in lines if line is not None)

    def render_references(self, logs):
        self.references = {entry["number"]: entry for entry in self.message.get("knowledge_references", [])}
        if not self.references and self.reference_lookup is not None:
            for log in logs:
                if log.startswith("知识库参考（"):
                    self.references = {number: {"source": source}
                                       for number, source in enumerate(log.splitlines()[1:], 1)}
                    break
        if not self.references:
            return
        document = self.browser.document()
        pattern = QRegularExpression(self.CITATION)
        offset = 0
        while True:
            cursor = document.find(pattern, offset)
            if cursor.isNull():
                break
            offset = cursor.selectionEnd()
            base_style = cursor.charFormat()
            if base_style.isAnchor():
                continue
            numbers = re.findall(self.CITATION_NUMBER, cursor.selectedText())
            grouped = len(numbers) > 1
            if grouped:
                cursor.removeSelectedText()
            for digits in numbers:
                number = int(digits)
                style = QTextCharFormat(base_style) if grouped else QTextCharFormat()
                if number in self.references:
                    style.setAnchor(True)
                    style.setAnchorHref(f"pocker-knowledge:{number}")
                    style.setForeground(QColor("#5664dd"))
                    style.setFontUnderline(True)
                if grouped:
                    cursor.insertText(f"[知识{number}]", style)
                elif number in self.references:
                    cursor.mergeCharFormat(style)
            if grouped:
                offset = cursor.position()

    def preview_reference(self, url):
        reference_id = url.path()
        if url.scheme() != "pocker-knowledge" or not re.fullmatch(r"[0-9]{1,3}", reference_id):
            return
        number = int(reference_id)
        reference = self.references.get(number)
        if reference is None:
            return
        text = reference.get("text")
        if text is None and self.reference_lookup is not None:
            text = self.reference_lookup(reference["source"])
        dialog = QDialog(self)
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.setWindowTitle(f"知识 {number} · 片段预览")
        dialog.resize(580, 340)
        layout = QVBoxLayout(dialog)
        source = QLabel(reference["source"])
        source.setTextFormat(Qt.PlainText)
        source.setWordWrap(True)
        layout.addWidget(source)
        body = QPlainTextEdit()
        body.setReadOnly(True)
        body.setPlainText(text or "当前知识库中无法定位这条历史引用。")
        layout.addWidget(body, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(dialog.close)
        layout.addWidget(buttons)
        dialog.open()

    def refresh(self, thinking=False):
        text = self.message.get("content", "")
        logs = self.message.get("notices", [])
        meta = self.message.get("meta", "")
        if self.message["role"] == "user":
            self.browser.setPlainText(text)
        else:
            reasoning = self.message.get("reasoning", "").strip()
            has_details = thinking or bool(reasoning or logs)
            self.reasoning_panel.setVisible(has_details)
            title = "正在思考…" if thinking else "思考过程"
            if has_details and self.message.get("status", "done") == "done":
                elapsed = self.message.get("elapsed_seconds")
                if not isinstance(elapsed, (int, float)):
                    legacy = self.ELAPSED_IN_META.search(meta)
                    elapsed = float(legacy[1]) if legacy else None
                if elapsed is not None and math.isfinite(elapsed) and elapsed >= 0:
                    minutes, seconds = divmod(round(elapsed), 60)
                    duration = f"{minutes}m{seconds}s" if minutes else f"{seconds}s"
                    title = f"思考过程 · {duration}"
                    meta = self.ELAPSED_IN_META.sub("", meta, count=1)
            self.reasoning_toggle.setText(title)
            if self.message.get("status", "done") == "done":
                if meta == "本地模型":
                    meta = ""
                elif meta.startswith("本地模型 · "):
                    meta = meta[len("本地模型 · "):]
            if reasoning != self.reasoning_browser.toPlainText():
                self.reasoning_browser.setPlainText(reasoning)
            self.reasoning_browser.setVisible(bool(reasoning))
            if thinking != self.was_thinking:
                self.was_thinking = thinking
                self.reasoning_toggle.setChecked(thinking)
            if not text.strip() and not (thinking or reasoning) and self.message.get("status") == "pending":
                text = "正在生成…"
            self.browser.document().setMarkdown(self.answer_markdown(text), QTextDocument.MarkdownDialectGitHub)
            self.render_references(logs)
            self.browser.setVisible(bool(text.strip()))
        attachments = self.message.get("attachments", [])
        self.attachment_label.setText("\n".join(("图片：" if is_image(a) else "附件：") + a["name"] +
            ("（解析内容有节选）" if a.get("truncated") else "") for a in attachments))
        self.attachment_label.setVisible(bool(attachments))
        images = [a for a in attachments if is_image(a)]
        assets = tuple(a.get("asset") for a in images)
        if assets != self.preview_assets:
            while self.preview_layout.count():
                widget = self.preview_layout.takeAt(0).widget()
                if widget:
                    widget.hide()
                    widget.deleteLater()
            for index, attachment in enumerate(images):
                label = QLabel()
                label.setFixedSize(140, 105)
                label.setAlignment(Qt.AlignCenter)
                label.setToolTip(attachment["name"])
                try:
                    pixmap = QPixmap(str(thumbnail_path(attachment)))
                    label.setPixmap(pixmap.scaled(140, 105, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                except ValueError:
                    label.setText("图片缓存不可用")
                self.preview_layout.addWidget(label, index // 3, index % 3)
            self.preview_assets = assets
        self.image_previews.setVisible(bool(images))
        self.log_label.setText("\n".join(logs))
        self.log_label.setVisible(bool(logs))
        self.meta.setText(meta)
        self.meta.setVisible(bool(self.meta.text()))
        self.browser.adjust_height()
