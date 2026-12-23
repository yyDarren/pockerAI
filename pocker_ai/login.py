from PyQt5.QtCore import Qt, QRegularExpression
from PyQt5.QtGui import QRegularExpressionValidator
from PyQt5.QtWidgets import QDialog, QLabel, QLineEdit, QPushButton, QVBoxLayout

from .widgets import STYLE, app_icon, icon


class LoginDialog(QDialog):
    def __init__(self, auth_store, parent=None):
        super().__init__(parent)
        self.auth_store = auth_store
        self.session = None
        self.setWindowTitle(f"软件授权 · {auth_store.config_store.load_title()}")
        self.setWindowIcon(app_icon())
        self.setStyleSheet(STYLE)
        self.setFixedSize(450, 420)
        self.setWindowModality(Qt.ApplicationModal)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(38, 32, 38, 30)
        layout.setSpacing(12)
        mark = QLabel()
        mark.setPixmap(icon("spark", "#616be2", 40).pixmap(40, 40))
        layout.addWidget(mark)
        title = QLabel("授权使用")
        title.setStyleSheet("font-size: 26px; font-weight: 600;")
        layout.addWidget(title)
        record = auth_store.license_record()
        text = f"原授权到期时间：{auth_store.expiry_text(record)}" if record else "输入授权码后进入智能助手（YYYYYY*333-4）"
        subtitle = QLabel(text)
        subtitle.setObjectName("muted")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)
        layout.addSpacing(10)
        layout.addWidget(QLabel("授权码"))
        self.authorization_code = QLineEdit()
        self.authorization_code.setEchoMode(QLineEdit.Password)
        self.authorization_code.setMaxLength(4)
        self.authorization_code.setValidator(QRegularExpressionValidator(QRegularExpression("[0-9]{0,4}"), self))
        self.authorization_code.setPlaceholderText("请输入 4 位授权码")
        self.authorization_code.setMinimumHeight(42)
        self.authorization_code.returnPressed.connect(self.login)
        layout.addWidget(self.authorization_code)
        self.error = QLabel()
        self.error.setStyleSheet("color: #c56d65; font-size: 12px;")
        self.error.setTextFormat(Qt.PlainText)
        self.error.setWordWrap(True)
        self.error.setMinimumHeight(30)
        layout.addWidget(self.error)
        self.login_button = QPushButton("验证授权")
        self.login_button.setObjectName("primary")
        self.login_button.setMinimumHeight(42)
        self.login_button.clicked.connect(self.login)
        layout.addWidget(self.login_button)
        try:
            months = auth_store.settings().validity_months
            hint_text = f"授权有效期 {months} 个月"
        except (ValueError, OSError):
            hint_text = "请检查配置文件中的授权有效期设置"
        hint = QLabel(hint_text)
        hint.setObjectName("muted")
        hint.setAlignment(Qt.AlignCenter)
        layout.addWidget(hint)
        self.authorization_code.setFocus()

    def login(self):
        try:
            self.session = self.auth_store.authenticate(self.authorization_code.text())
        except ValueError as exc:
            self.error.setText(str(exc))
            self.authorization_code.selectAll()
            self.authorization_code.setFocus()
            return
        except Exception:
            self.error.setText("无法保存授权，请检查配置文件权限和授权配置。")
            return
        self.authorization_code.clear()
        self.accept()
