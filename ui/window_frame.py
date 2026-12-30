import os
import sys
import time
import base64
from PySide6.QtCore import Qt, QPoint, QTimer, QByteArray, QRect
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QGraphicsDropShadowEffect, QSlider, QDialog, QStyleOption, QStyle, QApplication
)
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPixmap, QImage, QIcon
from ui.style import STYLE_SHEET
from ui.logo_data import SCHOOL_LOGO_B64
import settings
import window_layout


def load_school_logo_pixmap(size: int = 28) -> QPixmap:
    pix = QPixmap()
    try:
        raw = base64.b64decode(SCHOOL_LOGO_B64)
        img = QImage.fromData(raw)
        if not img.isNull():
            pix = QPixmap.fromImage(img)
    except Exception:
        pass

    if pix.isNull():
        candidates = []
        if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
            candidates.append(os.path.join(sys._MEIPASS, "school_logo.png"))
        candidates.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "school_logo.png"))
        for cpath in candidates:
            if os.path.exists(cpath) and pix.load(cpath):
                break

    if not pix.isNull() and size > 0:
        return pix.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return pix


class SchoolLogoWidget(QWidget):
    """전주부설초 학교 마크를 선명하게 렌더링하는 전용 위젯"""
    def __init__(self, size: int = 28, parent=None):
        super().__init__(parent)
        self.logo_size = size
        self.setFixedSize(size + 2, size + 2)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.pix = load_school_logo_pixmap(size * 2)
        self.setToolTip("전주교육대학교전주부설초등학교")

    def paintEvent(self, event):
        if self.pix.isNull():
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.drawPixmap(QRect(1, 1, self.logo_size, self.logo_size), self.pix)
        p.end()


class ConfirmDialog(QDialog):
    def __init__(self, title: str, message: str, buttons: list = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Dialog)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setObjectName("RoleDialog")
        self.setStyleSheet(STYLE_SHEET)
        self.setMinimumWidth(380)
        self.clicked_button_index = -1

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)

        t_lbl = QLabel(title)
        t_lbl.setStyleSheet("font-weight: bold; font-size: 15px; color: #0F172A;")
        layout.addWidget(t_lbl)

        m_lbl = QLabel(message)
        m_lbl.setWordWrap(True)
        m_lbl.setStyleSheet("color: #334155; font-size: 12px;")
        layout.addWidget(m_lbl)

        layout.addStretch()

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(8)
        buttons = buttons or ["확인", "취소"]
        for idx, btext in enumerate(buttons):
            btn = QPushButton(btext)
            if idx == 0:
                btn.setObjectName("PrimaryBtn")
            btn.setMinimumHeight(32)
            btn.clicked.connect(lambda checked=False, i=idx: self.on_click(i))
            btn_layout.addWidget(btn)

        layout.addLayout(btn_layout)

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(15)
        shadow.setColor(QColor(0, 0, 0, 80))
        shadow.setOffset(0, 4)
        self.setGraphicsEffect(shadow)
        self.adjustSize()

    def on_click(self, idx: int):
        self.clicked_button_index = idx
        self.accept()

    def paintEvent(self, event):
        opt = QStyleOption()
        opt.initFrom(self)
        p = QPainter(self)
        self.style().drawPrimitive(QStyle.PE_Widget, opt, p, self)


class WarningDialog(QDialog):
    def __init__(self, title: str, message: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Dialog)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setObjectName("WarningDialog")
        self.setStyleSheet(STYLE_SHEET + """
            QDialog#WarningDialog {
                background-color: #FFFFFF;
                border: 1px solid rgba(0, 0, 0, 0.15);
                border-radius: 12px;
            }
        """)
        self.setFixedSize(360, 170)
        self.clicked_button_index = -1

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)

        t_lbl = QLabel(title)
        t_lbl.setStyleSheet("font-weight: bold; font-size: 15px; color: #0F172A;")
        layout.addWidget(t_lbl)

        m_lbl = QLabel(message)
        m_lbl.setWordWrap(True)
        m_lbl.setStyleSheet("color: #334155; font-size: 12px;")
        layout.addWidget(m_lbl)

        layout.addStretch()

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)

        edit_btn = QPushButton("일정 수정")
        edit_btn.setObjectName("PrimaryBtn")
        edit_btn.setMinimumHeight(32)
        edit_btn.clicked.connect(lambda: self.on_click(0))
        btn_layout.addWidget(edit_btn)

        cancel_btn = QPushButton("입력 취소")
        cancel_btn.setMinimumHeight(32)
        cancel_btn.clicked.connect(lambda: self.on_click(1))
        btn_layout.addWidget(cancel_btn)

        layout.addLayout(btn_layout)

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(15)
        shadow.setColor(QColor(0, 0, 0, 80))
        shadow.setOffset(0, 4)
        self.setGraphicsEffect(shadow)

    def on_click(self, idx: int):
        self.clicked_button_index = idx
        self.accept()

    def paintEvent(self, event):
        opt = QStyleOption()
        opt.initFrom(self)
        p = QPainter(self)
        self.style().drawPrimitive(QStyle.PE_Widget, opt, p, self)


class WindowFrame(QWidget):
    def __init__(self, title: str = "데스크톱 위젯", content_widget: QWidget = None, app_controller=None):
        super().__init__()
        self.content_widget = content_widget
        self.app_controller = app_controller
        self.drag_position = QPoint()
        self._dragging = False
        self.bypass_confirm = False

        app_settings = settings.load_settings()
        self.is_pinned = app_settings.get("pinned", False)
        self.avoid_browser_overlap = bool(app_settings.get("avoid_browser_overlap", True))
        self.opacity_val = float(app_settings.get("opacity", 0.92))
        self.browser_guard = window_layout.BrowserOverlapGuard(
            self, enabled=self.avoid_browser_overlap
        )

        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.SubWindow)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setObjectName("MainWidget")
        self.setStyleSheet(STYLE_SHEET)
        self.setWindowOpacity(max(0.25, min(1.0, self.opacity_val)))

        icon_pix = load_school_logo_pixmap(48)
        if not icon_pix.isNull():
            self.setWindowIcon(QIcon(icon_pix))

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(15)
        shadow.setColor(QColor(0, 0, 0, 60))
        shadow.setOffset(0, 4)
        self.setGraphicsEffect(shadow)

        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(1, 1, 1, 1)
        self.main_layout.setSpacing(0)

        self.setup_title_bar(title)

        if self.content_widget:
            self.main_layout.addWidget(self.content_widget)
            if hasattr(self.content_widget, "set_frame"):
                self.content_widget.set_frame(self)

        self.setup_opacity_slider()

        self.last_tick_time = time.time()
        self.power_timer = QTimer(self)
        self.power_timer.setInterval(2000)
        self.power_timer.timeout.connect(self.check_power_timer)
        self.power_timer.start()

        self.adjustSize()

    def setup_title_bar(self, title: str):
        self.title_bar = QWidget()
        self.title_bar.setObjectName("TitleBar")
        self.title_bar.setFixedHeight(38)

        t_layout = QHBoxLayout(self.title_bar)
        t_layout.setContentsMargins(8, 2, 6, 2)
        t_layout.setSpacing(6)

        self.logo_widget = SchoolLogoWidget(size=28, parent=self.title_bar)
        t_layout.addWidget(self.logo_widget)

        self.title_label = QLabel(title)
        self.title_label.setObjectName("TitleLabel")
        t_layout.addWidget(self.title_label)

        self.author_label = QLabel("저작자: 전주부설초 최상진")
        self.author_label.setStyleSheet(
            "font-size: 10.5px; font-weight: bold; color: #166534; "
            "background-color: #DCFCE7; border: 1px solid #86EFAC; "
            "border-radius: 5px; padding: 2px 7px;"
        )
        t_layout.addWidget(self.author_label)

        t_layout.addStretch()

        self.overlap_btn = QPushButton("◫")
        self.overlap_btn.setFlat(True)
        self.overlap_btn.clicked.connect(self.toggle_avoid_browser_overlap)
        self._update_overlap_btn_style()
        t_layout.addWidget(self.overlap_btn)

        self.pin_btn = QPushButton("📌" if self.is_pinned else "📍")
        self.pin_btn.setToolTip("화면 우상단 고정/해제")
        self.pin_btn.setFlat(True)
        self.pin_btn.setStyleSheet(
            "QPushButton { border: none; background: transparent; padding: 2px; font-size: 11px; color: #475569; }"
            "QPushButton:hover { background: rgba(0,0,0,0.05); border-radius: 4px; }"
        )
        self.pin_btn.clicked.connect(self.toggle_pin)
        t_layout.addWidget(self.pin_btn)

        close_btn = QPushButton("✕")
        close_btn.setToolTip("닫기/백그라운드 전환")
        close_btn.setFlat(True)
        close_btn.setStyleSheet(
            "QPushButton { border: none; background: transparent; padding: 2px; font-size: 12px; color: #64748B; }"
            "QPushButton:hover { background: rgba(239, 68, 68, 0.15); color: #EF4444; border-radius: 4px; }"
        )
        close_btn.clicked.connect(self.close)
        t_layout.addWidget(close_btn)

        self.main_layout.addWidget(self.title_bar)

    def setup_opacity_slider(self):
        footer = QWidget()
        footer.setFixedHeight(24)
        footer.setStyleSheet(
            "background: rgba(0, 0, 0, 0.03); border-bottom-left-radius: 15px; border-bottom-right-radius: 15px;"
        )
        f_layout = QHBoxLayout(footer)
        f_layout.setContentsMargins(12, 0, 12, 0)
        f_layout.setSpacing(8)

        icon_lbl = QLabel("🌓")
        icon_lbl.setStyleSheet("font-size: 11px; color: #64748B;")
        f_layout.addWidget(icon_lbl)

        self.opacity_slider = QSlider(Qt.Horizontal)
        self.opacity_slider.setRange(20, 100)
        self.opacity_slider.setValue(int(self.opacity_val * 100))
        self.opacity_slider.setToolTip("위젯 투명도 조절")
        self.opacity_slider.valueChanged.connect(self.on_opacity_changed)
        f_layout.addWidget(self.opacity_slider)

        self.main_layout.addWidget(footer)

    def on_opacity_changed(self, val: int):
        self.opacity_val = val / 100.0
        self.setWindowOpacity(self.opacity_val)
        settings.save_settings_dict({"opacity": self.opacity_val})

    def _update_overlap_btn_style(self):
        if self.avoid_browser_overlap:
            self.overlap_btn.setToolTip("브라우저 겹침 자동 방지: ON (클릭 시 해제)")
            self.overlap_btn.setStyleSheet(
                "QPushButton { border: 1px solid #93C5FD; background: #DBEAFE; padding: 1px 4px; font-size: 11px; font-weight: bold; color: #1D4ED8; border-radius: 4px; }"
                "QPushButton:hover { background: #BFDBFE; }"
            )
        else:
            self.overlap_btn.setToolTip("브라우저 겹침 자동 방지: OFF (클릭 시 켜고 즉시 정렬)")
            self.overlap_btn.setStyleSheet(
                "QPushButton { border: none; background: transparent; padding: 1px 4px; font-size: 11px; color: #94A3B8; }"
                "QPushButton:hover { background: rgba(0,0,0,0.05); color: #475569; border-radius: 4px; }"
            )

    def set_avoid_browser_overlap(self, enabled: bool):
        self.avoid_browser_overlap = bool(enabled)
        self._update_overlap_btn_style()
        settings.save_settings_dict({"avoid_browser_overlap": self.avoid_browser_overlap})
        if self.browser_guard:
            self.browser_guard.set_enabled(self.avoid_browser_overlap, arrange_immediately=True)
        if self.app_controller and hasattr(self.app_controller, "sync_overlap_tray_action"):
            self.app_controller.sync_overlap_tray_action(self.avoid_browser_overlap)

    def toggle_avoid_browser_overlap(self):
        self.set_avoid_browser_overlap(not self.avoid_browser_overlap)

    def arrange_browsers_now(self) -> int:
        if self.browser_guard:
            return self.browser_guard.arrange_now(target_hwnd=None)
        return 0

    def cleanup(self):
        if self.browser_guard:
            self.browser_guard.cleanup()

    def toggle_pin(self):
        self.is_pinned = not self.is_pinned
        self.pin_btn.setText("📌" if self.is_pinned else "📍")
        settings.save_settings_dict({"pinned": self.is_pinned})
        if self.is_pinned:
            self.snap_to_top_right()
        if self.browser_guard and self.avoid_browser_overlap:
            self.browser_guard.schedule_arrange(delay_ms=100, force_all=True)

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.LeftButton:
            self._dragging = True
            self.drag_position = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent):
        if event.buttons() & Qt.LeftButton:
            self._dragging = True
            new_pos = event.globalPosition().toPoint() - self.drag_position
            self.move(new_pos)
            if self.is_pinned:
                self.is_pinned = False
                self.pin_btn.setText("📍")
            settings.save_settings_dict({
                "position_x": new_pos.x(),
                "position_y": new_pos.y(),
                "pinned": self.is_pinned
            })
            event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent):
        if event.button() == Qt.LeftButton and self._dragging:
            self._dragging = False
            if self.browser_guard and self.avoid_browser_overlap:
                self.browser_guard.schedule_arrange(delay_ms=100, force_all=True)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def snap_to_top_right(self):
        screen = self.screen() or QApplication.primaryScreen()
        if screen:
            avail = screen.availableGeometry()
            x = avail.x() + avail.width() - self.frameGeometry().width() - 20
            y = avail.y() + 20
            self.move(x, y)
            settings.save_settings_dict({"position_x": x, "position_y": y})

    def adjustSize(self):
        super().adjustSize()
        screen = self.screen() or QApplication.primaryScreen()
        if screen:
            avail = screen.availableGeometry()
            if self.height() > avail.height() - 100:
                self.resize(self.width(), avail.height() - 100)
        if self.is_pinned:
            self.snap_to_top_right()

    def hideEvent(self, event):
        super().hideEvent(event)
        if self.browser_guard:
            self.browser_guard.stop()
        if self.app_controller and self.app_controller.network:
            if not self.app_controller.network.check_active_schedule():
                self.app_controller.network.update_status("busy")

    def showEvent(self, event):
        super().showEvent(event)
        self.adjustSize()
        app_settings = settings.load_settings()
        if self.is_pinned:
            self.snap_to_top_right()
        else:
            px = app_settings.get("position_x", -1)
            py = app_settings.get("position_y", -1)
            if px != -1 and py != -1:
                self.move(px, py)
            else:
                self.snap_to_top_right()
        if self.browser_guard and self.avoid_browser_overlap:
            self.browser_guard.start()
            self.browser_guard.schedule_arrange(delay_ms=180, force_all=True)
        if self.app_controller and self.app_controller.network:
            if not self.app_controller.network.check_active_schedule():
                self.app_controller.network.update_status("present")
            self.app_controller.network.send_query_broadcast()

    def paintEvent(self, event):
        opt = QStyleOption()
        opt.initFrom(self)
        p = QPainter(self)
        self.style().drawPrimitive(QStyle.PE_Widget, opt, p, self)

    def closeEvent(self, event):
        if self.bypass_confirm:
            self.cleanup()
            event.accept()
            return
        dlg = ConfirmDialog(
            "위젯 종료 확인",
            "위젯 프로그램을 어떻게 처리하시겠습니까?",
            ["백그라운드 실행", "프로그램 종료", "취소"],
            self
        )
        dlg.exec()
        if dlg.clicked_button_index == 0:
            event.ignore()
            self.hide()
        elif dlg.clicked_button_index == 1:
            dlg2 = ConfirmDialog(
                "종료 재확인",
                "정말 프로그램을 종료하시겠습니까?\n종료 시 다른 유저와의 실시간 상태 연동이 중단됩니다.",
                ["예 (종료)", "아니오"],
                self
            )
            dlg2.exec()
            if dlg2.clicked_button_index == 0:
                event.accept()
                if self.app_controller:
                    self.app_controller.exit_app()
            else:
                event.ignore()
        else:
            event.ignore()

    def check_power_timer(self):
        now = time.time()
        if now - self.last_tick_time > 8.0:
            if self.app_controller and self.app_controller.network:
                self.app_controller.network.update_status("present")
        self.last_tick_time = now
