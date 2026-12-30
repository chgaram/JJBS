from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QFrame, QWidget, QStyleOption, QStyle
)
from PySide6.QtGui import QPainter
from ui.style import STYLE_SHEET
from ui.schedule_dialog import ScheduleDialog
from ui.duty_history_dialog import DutyHistoryDialog
from ui.window_frame import ConfirmDialog
import settings


class ScheduleManagerDialog(QDialog):
    def __init__(self, network_manager, parent=None):
        super().__init__(parent)
        self.network = network_manager
        self.setWindowTitle("나의 스케줄 관리")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Dialog)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setObjectName("ScheduleManagerDialog")
        self.setStyleSheet(STYLE_SHEET)
        self.setFixedSize(400, 360)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)

        header = QLabel("나의 스케줄 관리 (연가 / 출장)")
        header.setObjectName("HeaderLabel")
        header.setAlignment(Qt.AlignCenter)
        layout.addWidget(header)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet(
            "QScrollArea { border: 1px solid rgba(0,0,0,0.1); border-radius: 8px; background: rgba(0,0,0,0.02); }"
        )
        self.scroll_content = QWidget()
        self.scroll_layout = QVBoxLayout(self.scroll_content)
        self.scroll_layout.setContentsMargins(6, 6, 6, 6)
        self.scroll_layout.setSpacing(5)
        self.scroll_layout.addStretch()
        self.scroll.setWidget(self.scroll_content)
        layout.addWidget(self.scroll)

        btn_row = QHBoxLayout()
        add_btn = QPushButton("+ 새 스케줄 추가")
        add_btn.setObjectName("PrimaryBtn")
        add_btn.clicked.connect(self.on_add_schedule)
        btn_row.addWidget(add_btn)

        hist_btn = QPushButton("📑 복무 누가기록")
        hist_btn.clicked.connect(self.on_open_history)
        btn_row.addWidget(hist_btn)

        close_btn = QPushButton("닫기")
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)

        layout.addLayout(btn_row)
        self.render_schedules()

    def on_open_history(self):
        dlg = DutyHistoryDialog(user_name=self.network.name, parent=self)
        dlg.exec()

    def render_schedules(self):
        self.network.prune_expired_schedules(emit_signal=False)
        while self.scroll_layout.count() > 1:
            item = self.scroll_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        if not self.network.schedules:
            lbl = QLabel("등록된 스케줄이 없습니다.")
            lbl.setStyleSheet("color: #64748B; font-style: italic; padding: 10px;")
            lbl.setAlignment(Qt.AlignCenter)
            self.scroll_layout.insertWidget(0, lbl)
            return

        for idx, s in enumerate(self.network.schedules):
            row = QFrame()
            row.setStyleSheet(
                "background: rgba(0,0,0,0.02); border: 1px solid rgba(0,0,0,0.05); border-radius: 6px;"
            )
            h = QHBoxLayout(row)
            h.setContentsMargins(8, 4, 8, 4)

            stype = s.get("type", "leave")
            tname = s.get("label") or ("연가" if stype == "leave" else "출장")
            icon = "🌸" if stype == "leave" else "💼"
            info_lbl = QLabel(f"<b>{icon} {tname}</b><br><font color='#475569'>{s.get('start')} ~ {s.get('end')}</font>")
            info_lbl.setStyleSheet("font-size: 11px; border: none; background: transparent;")
            h.addWidget(info_lbl)
            h.addStretch()

            edit_btn = QPushButton("수정")
            edit_btn.setFixedSize(42, 24)
            edit_btn.setStyleSheet("QPushButton { font-size: 10px; padding: 2px; border-radius: 4px; }")
            edit_btn.clicked.connect(lambda checked=False, i=idx: self.on_edit_schedule(i))
            h.addWidget(edit_btn)

            del_btn = QPushButton("삭제")
            del_btn.setFixedSize(42, 24)
            del_btn.setStyleSheet(
                "QPushButton { font-size: 10px; padding: 2px; border-radius: 4px; background-color: rgba(239, 68, 68, 0.1); color: #EF4444; border: 1px solid rgba(239, 68, 68, 0.2); }"
                "QPushButton:hover { background-color: #EF4444; color: #FFFFFF; }"
            )
            del_btn.clicked.connect(lambda checked=False, i=idx: self.on_delete_schedule(i))
            h.addWidget(del_btn)

            self.scroll_layout.insertWidget(idx, row)

    def on_add_schedule(self):
        dlg = ConfirmDialog("스케줄 추가", "등록할 스케줄 종류를 선택하세요.", ["연가 🌸", "출장 💼", "취소"], parent=self)
        dlg.exec()
        if dlg.clicked_button_index == 0:
            stype = "leave"
        elif dlg.clicked_button_index == 1:
            stype = "trip"
        else:
            return

        sdlg = ScheduleDialog(stype, network_manager=self.network, parent=self)
        if sdlg.exec() == QDialog.Accepted:
            self.network.add_schedule(stype, sdlg.start_dt, sdlg.end_dt)
            self.render_schedules()

    def on_edit_schedule(self, idx: int):
        if idx < 0 or idx >= len(self.network.schedules):
            return
        s = self.network.schedules[idx]
        stype = s.get("type", "leave")
        sdlg = ScheduleDialog(
            stype,
            network_manager=self.network,
            ignore_idx=idx,
            start_dt=s.get("start"),
            end_dt=s.get("end"),
            parent=self
        )
        if sdlg.exec() == QDialog.Accepted:
            self.network.schedules[idx] = {
                "type": stype,
                "start": sdlg.start_dt,
                "end": sdlg.end_dt
            }
            self.network.schedules.sort(key=lambda x: x.get("start", ""))
            settings.save_settings_dict({"schedules": self.network.schedules})
            self.network.check_status_and_update()
            self.render_schedules()

    def on_delete_schedule(self, idx: int):
        if idx < 0 or idx >= len(self.network.schedules):
            return
        dlg = ConfirmDialog("삭제 확인", "선택한 스케줄을 삭제하시겠습니까?", ["예 (삭제)", "아니오"], parent=self)
        dlg.exec()
        if dlg.clicked_button_index == 0:
            self.network.remove_schedule(idx)
            self.render_schedules()

    def paintEvent(self, event):
        opt = QStyleOption()
        opt.initFrom(self)
        p = QPainter(self)
        self.style().drawPrimitive(QStyle.PE_Widget, opt, p, self)
