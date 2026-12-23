"""Windows entry point. Run with the Python interpreter from nlp_env."""
import multiprocessing
import sys


def main():
    multiprocessing.freeze_support()
    from PyQt5.QtCore import Qt
    from PyQt5.QtGui import QFont
    from PyQt5.QtWidgets import QApplication, QDialog
    from pocker_ai.auth import AuthStore
    from pocker_ai.login import LoginDialog
    from pocker_ai.window import MainWindow
    from pocker_ai.widgets import app_icon, fit_window_to_screen

    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setOrganizationName("PockerAI")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    app.setWindowIcon(app_icon())
    app.setQuitOnLastWindowClosed(False)
    auth_store = AuthStore()
    app.setApplicationName(auth_store.config_store.load_title())
    if auth_store.valid_session() is None:
        login = LoginDialog(auth_store)
        if login.exec_() != QDialog.Accepted:
            return 0
    window = MainWindow(config_store=auth_store.config_store, auth_store=auth_store)
    window.show()
    fit_window_to_screen(window, window.screen())
    app.setQuitOnLastWindowClosed(True)
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
