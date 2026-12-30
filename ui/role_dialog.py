from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QComboBox, QPushButton, QMessageBox, QCheckBox, QStyleOption, QStyle
)
from PySide6.QtGui import QPainter
from ui.style import STYLE_SHEET
import settings


class RoleDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("사용자 설정")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Dialog)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setObjectName("RoleDialog")
        self.setStyleSheet(STYLE_SHEET)
        self.setFixedSize(450, 410)

        app_settings = settings.load_settings()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(25, 22, 25, 22)
        layout.setSpacing(12)

        header = QLabel("기본 사용자 설정 (복무·기안 + 시간외 통합)")
        header.setObjectName("HeaderLabel")
        header.setAlignment(Qt.AlignCenter)
        layout.addWidget(header)

        layout.addWidget(QLabel("사용자 이름"))
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("이름을 입력하세요 (예: 홍길동)")
        self.name_edit.setMinimumHeight(38)
        self.name_edit.setStyleSheet("QLineEdit { font-size: 14px; padding: 6px 12px; }")
        self.name_edit.setText(app_settings.get("name", ""))
        layout.addWidget(self.name_edit)

        layout.addWidget(QLabel("직위 선택"))
        self.role_combo = QComboBox()
        self.role_combo.setMinimumHeight(38)
        self.role_combo.setStyleSheet("QComboBox { font-size: 14px; padding: 6px 12px; }")
        self.role_combo.addItem("교사 (직원)", "teacher")
        self.role_combo.addItem("교감 (관리자)", "vice_principal")
        self.role_combo.addItem("교장 (최종 관리자)", "principal")

        saved_role = app_settings.get("role")
        idx = self.role_combo.findData(saved_role)
        if idx != -1:
            self.role_combo.setCurrentIndex(idx)
        layout.addWidget(self.role_combo)

        self.startup_check = QCheckBox("윈도우 시작 시 자동 실행 (시작 프로그램 등록)")
        self.startup_check.setChecked(bool(app_settings.get("auto_start", False)))
        self.startup_check.setStyleSheet(
            "QCheckBox { color: #0F172A; font-size: 13px; } QCheckBox::indicator { width: 18px; height: 18px; }"
        )
        layout.addWidget(self.startup_check)

        layout.addWidget(QLabel("추가 검색 대역 (게이트웨이 또는 서브넷 IP)"))
        self.subnets_edit = QLineEdit()
        self.subnets_edit.setPlaceholderText("예: 210.100.5.1, 192.168.10.1 (쉼표 구분)")
        self.subnets_edit.setMinimumHeight(34)
        self.subnets_edit.setText(app_settings.get("additional_subnets", ""))
        layout.addWidget(self.subnets_edit)

        layout.addStretch()

        btn_row = QHBoxLayout()
        btn_row.setSpacing(12)

        cancel_btn = QPushButton("닫기")
        cancel_btn.setMinimumHeight(38)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        confirm_btn = QPushButton("확정")
        confirm_btn.setObjectName("PrimaryBtn")
        confirm_btn.setMinimumHeight(38)
        confirm_btn.clicked.connect(self.on_confirm)
        btn_row.addWidget(confirm_btn)

        layout.addLayout(btn_row)

    def on_confirm(self):
        name = self.name_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "입력 오류", "사용자 이름을 입력해 주세요.")
            return

        role = self.role_combo.currentData()
        auto_start = self.startup_check.isChecked()
        subnets = self.subnets_edit.text().strip()

        settings.save_settings_dict({
            "name": name,
            "role": role,
            "auto_start": auto_start,
            "additional_subnets": subnets
        })
        settings.set_startup(auto_start)
        self.accept()

    def paintEvent(self, event):
        opt = QStyleOption()
        opt.initFrom(self)
        p = QPainter(self)
        self.style().drawPrimitive(QStyle.PE_Widget, opt, p, self)
