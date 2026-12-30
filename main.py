import os
import sys
import subprocess
import ctypes
from ctypes import wintypes
from datetime import datetime
from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QMenu, QMessageBox
from PySide6.QtCore import Qt, QObject, QAbstractNativeEventFilter, QLockFile
from PySide6.QtGui import QIcon, QPixmap, QPainter, QColor, QFont

import settings
from network import NetworkManager
from ui.window_frame import WindowFrame, ConfirmDialog, load_school_logo_pixmap
from ui.role_dialog import RoleDialog
from ui.admin_widget import AdminWidget
from ui.teacher_widget import TeacherWidget

WM_HOTKEY = 0x0312
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
VK_O = 0x4F
HOTKEY_ID = 1001


class WinHotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, callback):
        super().__init__()
        self.callback = callback

    def nativeEventFilter(self, eventType, message):
        if eventType == b"windows_generic_MSG":
            try:
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                    if self.callback:
                        self.callback()
                    return True, 0
            except Exception:
                pass
        return False, 0


class WidgetAppController(QObject):
    def __init__(self, qt_app: QApplication):
        super().__init__()
        self.app = qt_app
        self.network = None
        self.window = None
        self.content_widget = None
        self.tray_icon = None
        self.avoid_overlap_act = None
        self.duplicate_dialog_active = False
        self.hotkey_filter = None

    def start(self):
        try:
            user_settings = settings.load_settings()
        except settings.SettingsReadError as e:
            QMessageBox.critical(
                None,
                "설정 로드 오류",
                f"설정 파일을 읽을 수 없습니다. 프로그램이 이미 실행 중이거나 다른 프로세스가 사용하고 있을 수 있습니다.\n\n상세 오류: {e}"
            )
            sys.exit(1)

        if not user_settings.get("role") or not user_settings.get("name"):
            dialog = RoleDialog()
            if dialog.exec() != RoleDialog.Accepted:
                sys.exit(0)
            user_settings = settings.load_settings()

        self.setup_tray()
        self.init_widget(user_settings)
        self.register_global_hotkey()

    def init_widget(self, user_settings: dict):
        if self.network:
            try:
                self.network.stop()
                self.network.deleteLater()
            except Exception:
                pass

        if self.window:
            try:
                self.window.cleanup()
                self.window.bypass_confirm = True
                self.window.close()
            except Exception:
                pass

        name = user_settings.get("name", "")
        role = user_settings.get("role", "teacher")
        port = int(user_settings.get("port", 58250))

        self.network = NetworkManager(name=name, role=role, port=port)
        self.network.duplicate_detected.connect(self.handle_duplicate_user)
        self.network.connection_error.connect(self.handle_connection_error)
        self.network.start()

        if role == "teacher":
            self.content_widget = TeacherWidget(
                self.network,
                reload_callback=self.reload_profile,
                tray_notify_callback=self.show_tray_notification
            )
            title = "Wizet (교직원 통합 위젯)"
        else:
            self.content_widget = AdminWidget(
                self.network,
                reload_callback=self.reload_profile
            )
            title = "Wizet (관리자 통합 위젯)"

        self.window = WindowFrame(
            title=title,
            content_widget=self.content_widget,
            app_controller=self
        )
        self.sync_overlap_tray_action(self.window.avoid_browser_overlap)
        self.window.show()

    def reload_profile(self):
        try:
            user_settings = settings.load_settings()
            self.init_widget(user_settings)
        except settings.SettingsReadError as e:
            print(f"Error reloading profile: {e}")

    def register_global_hotkey(self):
        if sys.platform != "win32":
            return
        try:
            ctypes.windll.user32.RegisterHotKey(None, HOTKEY_ID, MOD_CONTROL | MOD_SHIFT, VK_O)
            self.hotkey_filter = WinHotkeyFilter(self.on_global_hotkey)
            self.app.installNativeEventFilter(self.hotkey_filter)
        except Exception as e:
            settings.write_debug_log(f"Failed to register hotkey: {e}")

    def on_global_hotkey(self):
        if isinstance(self.content_widget, AdminWidget):
            self.content_widget.toggle_mouse_click_mode()
            self.show_window()
        elif isinstance(self.content_widget, TeacherWidget):
            self.content_widget.switch_tab(1)
            self.show_window()

    def setup_tray(self):
        icon = self.create_tray_icon()
        self.tray_icon = QSystemTrayIcon(icon, self.app)
        self.tray_icon.setToolTip("Wizet 데스크톱 위젯 (복무·기안 + 시간외 통합)")

        menu = QMenu()
        open_duty_act = menu.addAction("📋 복무·기안 탭 열기")
        open_duty_act.triggered.connect(lambda: self.open_specific_tab(0))

        open_ot_act = menu.addAction("⏱ 시간외 관리 탭 열기")
        open_ot_act.triggered.connect(lambda: self.open_specific_tab(1))

        click_mode_act = menu.addAction("🖱 나이스 마우스 행 클릭 자동입력 ON/OFF")
        click_mode_act.triggered.connect(self.on_global_hotkey)

        menu.addSeparator()
        self.avoid_overlap_act = menu.addAction("◫ 브라우저 겹침 자동 방지")
        self.avoid_overlap_act.setCheckable(True)
        self.avoid_overlap_act.setChecked(True)
        self.avoid_overlap_act.triggered.connect(self.toggle_browser_overlap_guard)

        arrange_now_act = menu.addAction("↔ 지금 브라우저·위젯 겹침 해소")
        arrange_now_act.triggered.connect(self.arrange_browsers_now)

        menu.addSeparator()
        exit_action = menu.addAction("종료")
        exit_action.triggered.connect(self.confirm_exit)

        self.tray_icon.setContextMenu(menu)
        self.tray_icon.activated.connect(self.on_tray_activated)
        self.tray_icon.show()

    def open_specific_tab(self, tab_idx: int):
        if self.content_widget and hasattr(self.content_widget, "switch_tab"):
            self.content_widget.switch_tab(tab_idx)
        self.show_window()

    def sync_overlap_tray_action(self, enabled: bool):
        if self.avoid_overlap_act is not None:
            self.avoid_overlap_act.blockSignals(True)
            self.avoid_overlap_act.setChecked(bool(enabled))
            self.avoid_overlap_act.blockSignals(False)

    def toggle_browser_overlap_guard(self, checked: bool):
        if self.window and hasattr(self.window, "set_avoid_browser_overlap"):
            self.window.set_avoid_browser_overlap(checked)

    def arrange_browsers_now(self):
        if self.window and hasattr(self.window, "arrange_browsers_now"):
            self.window.arrange_browsers_now()

    def show_tray_notification(self, title: str, message: str, is_warning: bool = False):
        if self.tray_icon:
            icon_type = QSystemTrayIcon.Warning if is_warning else QSystemTrayIcon.Information
            self.tray_icon.showMessage(title, message, icon_type, 7000)

    def create_tray_icon(self) -> QIcon:
        logo_pix = load_school_logo_pixmap(32)
        if not logo_pix.isNull():
            return QIcon(logo_pix)
        pixmap = QPixmap(32, 32)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(QColor("#3B82F6"))
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(2, 2, 28, 28, 8, 8)
        font = QFont("Segoe UI", 16, QFont.Bold)
        painter.setFont(font)
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(pixmap.rect(), Qt.AlignCenter, "W")
        painter.end()
        return QIcon(pixmap)

    def show_window(self):
        if self.window:
            self.window.show()
            self.window.raise_()
            self.window.activateWindow()

    def on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.DoubleClick:
            if self.window and self.window.isVisible():
                self.window.hide()
            else:
                self.show_window()

    def confirm_exit(self):
        if self.window:
            self.window.show()
            self.window.raise_()
            self.window.close()
        else:
            self.exit_app()

    def handle_duplicate_user(self, name: str, role: str, peer_ip: str):
        if self.duplicate_dialog_active:
            return
        self.duplicate_dialog_active = True
        dialog = ConfirmDialog(
            "중복 사용자 감지",
            f"네트워크에 동일한 이름('{name}')과 직위('{role}')를 사용하는 다른 사용자가 감지되었습니다 (IP: {peer_ip}).\n\n설정을 변경하거나 프로그램을 종료해 주세요.",
            ["설정 변경", "프로그램 종료"]
        )
        dialog.exec()
        if dialog.clicked_button_index == 0:
            role_dlg = RoleDialog()
            if role_dlg.exec() == RoleDialog.Accepted:
                self.duplicate_dialog_active = False
                settings.restart_program()
            else:
                self.duplicate_dialog_active = False
                self.handle_duplicate_user(name, role, peer_ip)
        else:
            self.exit_app()

    def handle_connection_error(self, error_msg: str):
        dialog = ConfirmDialog(
            "네트워크 바인딩 오류",
            f"네트워크 포트(UDP 58249) 바인딩에 실패했습니다.\n\n다른 위젯 프로그램이 실행 중인지 확인하고 종료 후 다시 실행해 주십시오.\n\n상세 오류: {error_msg}",
            ["확인 (종료)"]
        )
        dialog.exec()
        self.exit_app()

    def exit_app(self):
        if self.window:
            try:
                self.window.cleanup()
            except Exception:
                pass
        if sys.platform == "win32":
            try:
                ctypes.windll.user32.UnregisterHotKey(None, HOTKEY_ID)
            except Exception:
                pass
        if self.network:
            try:
                self.network.stop()
            except Exception:
                pass
        try:
            import neis_extractor
            neis_extractor.shutdown_workers()
        except Exception:
            pass
        if self.tray_icon:
            self.tray_icon.hide()
        self.app.quit()
        os._exit(0)


def kill_other_instances():
    if not getattr(sys, "frozen", False):
        return
    try:
        current_pid = os.getpid()
        for exe_name in ("Wizet.exe", "시간외_Wizet.exe"):
            cmd = f'tasklist /FI "IMAGENAME eq {exe_name}" /FO CSV /NH'
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            output = subprocess.check_output(
                cmd,
                startupinfo=startupinfo,
                creationflags=subprocess.CREATE_NO_WINDOW
            ).decode("utf-8", errors="ignore")
            for line in output.splitlines():
                line = line.strip()
                if not line or "," not in line:
                    continue
                parts = [p.strip('"') for p in line.split(",")]
                if len(parts) > 1:
                    try:
                        pid = int(parts[1])
                        if pid != current_pid:
                            subprocess.run(
                                f"taskkill /F /PID {pid}",
                                startupinfo=startupinfo,
                                creationflags=subprocess.CREATE_NO_WINDOW
                            )
                    except ValueError:
                        pass
    except Exception as e:
        print(f"Error cleaning other processes: {e}")


def main():
    try:
        log_dir = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
        log_path = os.path.join(log_dir, "startup_debug.log")
        with open(log_path, "a", encoding="utf-8") as lf:
            lf.write(f"\n--- Wizet Startup Diagnostic: {datetime.now()} ---\n")
            lf.write(f"CWD: {os.getcwd()}\n")
            lf.write(f"sys.executable: {sys.executable}\n")
    except Exception:
        pass

    kill_other_instances()

    app = QApplication(sys.argv)
    lock_dir = os.path.dirname(settings.SETTINGS_FILE)
    lock_path = os.path.join(lock_dir, "wizet.lock")
    lock_file = QLockFile(lock_path)
    if not lock_file.tryLock(1500):
        print("Another instance of Wizet is already running. Exiting.")
        sys.exit(0)

    app.setQuitOnLastWindowClosed(False)
    controller = WidgetAppController(app)
    controller.start()
    code = app.exec()
    lock_file.unlock()
    sys.exit(code)


if __name__ == "__main__":
    main()
