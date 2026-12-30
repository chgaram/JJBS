from PySide6.QtCore import Qt, QDateTime
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QDateTimeEdit, QMessageBox, QStyleOption, QStyle
)
from PySide6.QtGui import QPainter
from ui.style import STYLE_SHEET, STATUS_LABELS
from ui.window_frame import WarningDialog


class ScheduleDialog(QDialog):
    def __init__(self, schedule_type: str = "leave", network_manager=None, ignore_idx: int = None,
                 start_dt: str = None, end_dt: str = None, parent=None):
        super().__init__(parent)
        self.schedule_type = schedule_type
        self.network = network_manager
        self.ignore_idx = ignore_idx
        self.start_dt = ""
        self.end_dt = ""

        type_label = "연가" if schedule_type == "leave" else "출장"
        self.setWindowTitle(f"{type_label} 기간 설정")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Dialog)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setObjectName("ScheduleDialog")
        self.setStyleSheet(STYLE_SHEET)
        self.setFixedSize(380, 260)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        header = QLabel(f"{type_label} 기간 입력")
        header.setObjectName("HeaderLabel")
        header.setAlignment(Qt.AlignCenter)
        layout.addWidget(header)

        now = QDateTime.currentDateTime()

        layout.addWidget(QLabel("시작 일시"))
        self.start_edit = QDateTimeEdit()
        self.start_edit.setCalendarPopup(True)
        self.start_edit.setMinimumHeight(34)
        self.start_edit.setDisplayFormat("yyyy-MM-dd HH:mm")
        if start_dt:
            dt = QDateTime.fromString(start_dt, "yyyy-MM-dd HH:mm")
            self.start_edit.setDateTime(dt if dt.isValid() else now)
        else:
            self.start_edit.setDateTime(now)
        layout.addWidget(self.start_edit)

        layout.addWidget(QLabel("종료 일시"))
        self.end_edit = QDateTimeEdit()
        self.end_edit.setCalendarPopup(True)
        self.end_edit.setMinimumHeight(34)
        self.end_edit.setDisplayFormat("yyyy-MM-dd HH:mm")
        if end_dt:
            dt2 = QDateTime.fromString(end_dt, "yyyy-MM-dd HH:mm")
            self.end_edit.setDateTime(dt2 if dt2.isValid() else now.addSecs(28800))
        else:
            self.end_edit.setDateTime(now.addSecs(28800))
        layout.addWidget(self.end_edit)

        layout.addStretch()

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        cancel_btn = QPushButton("취소")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        confirm_btn = QPushButton("설정")
        confirm_btn.setObjectName("PrimaryBtn")
        confirm_btn.clicked.connect(self.on_confirm)
        btn_row.addWidget(confirm_btn)

        layout.addLayout(btn_row)

    def on_confirm(self):
        st_dt = self.start_edit.dateTime()
        ed_dt = self.end_edit.dateTime()
        if ed_dt <= st_dt:
            QMessageBox.warning(self, "입력 오류", "종료 일시는 시작 일시보다 이후여야 합니다.")
            return
        if ed_dt <= QDateTime.currentDateTime():
            QMessageBox.warning(self, "입력 오류", "이미 지나간 종료 일시는 등록할 수 없습니다.\n종료 일시를 현재 시각 이후로 설정해 주세요.")
            return

        st_str = st_dt.toString("yyyy-MM-dd HH:mm")
        ed_str = ed_dt.toString("yyyy-MM-dd HH:mm")

        if self.network:
            for idx, s in enumerate(self.network.schedules):
                if self.ignore_idx is not None and idx == self.ignore_idx:
                    continue
                if max(st_str, s.get("start", "")) < min(ed_str, s.get("end", "")):
                    s_label = STATUS_LABELS.get(s.get("type"), "일정")
                    warn = WarningDialog(
                        "일정 중복",
                        f"기존 일정({s_label}: {s.get('start')} ~ {s.get('end')})과 겹치는 기간입니다.\n다른 일시를 선택해 주세요.",
                        parent=self
                    )
                    warn.exec()
                    if warn.clicked_button_index == 1:
                        self.reject()
                    return

        self.start_dt = st_str
        self.end_dt = ed_str
        self.accept()

    def paintEvent(self, event):
        opt = QStyleOption()
        opt.initFrom(self)
        p = QPainter(self)
        self.style().drawPrimitive(QStyle.PE_Widget, opt, p, self)
