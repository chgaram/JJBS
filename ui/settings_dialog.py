from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QSpinBox, QPushButton, QTableWidget, QTableWidgetItem,
    QHeaderView, QMessageBox, QCheckBox, QWidget, QGraphicsDropShadowEffect
)
from PySide6.QtGui import QColor
from ui.style import STYLE_SHEET
import settings


class SettingsDialog(QDialog):
    """
    연간 시간외 수당 총액, 1인당 연간 수당 배정 금액, 개인별 1시간당 수당 단가를 설정하는 다이얼로그.
    * 단가나 배정 금액을 아직 입력하지 않았어도(0원) 시간 누계는 먼저 기록되며,
      나중에 이 창에서 단가나 배정 금액을 입력하면 기존에 누적된 모든 시간에 대해 자동으로 소급 계산됩니다.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("시간외 수당 예산·배정액 및 개인별 단가 설정")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Dialog)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setStyleSheet(STYLE_SHEET)
        self.setFixedSize(640, 650)

        self.app_settings = settings.load_settings()
        self._removed_staff_names = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 10)

        card = QWidget(self)
        card.setObjectName("MainWidget")
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(20)
        shadow.setColor(QColor(0, 0, 0, 65))
        shadow.setOffset(0, 4)
        card.setGraphicsEffect(shadow)

        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)

        header = QLabel("💰 시간외 수당 예산·1인당 배정액 및 시간당 단가 세팅")
        header.setObjectName("HeaderLabel")
        layout.addWidget(header)

        desc = QLabel(
            "💡 시간당 단가나 연간 수당 배정 금액을 당장 입력하지 않아도(0원 상태) 시간 누계가 먼저 기록됩니다.\n"
            "💡 나중에 언제든 단가나 배정 금액을 입력하시면, 그동안 누적된 시간에 대해 자동으로 수당과 잔여 가능시간이 계산됩니다."
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #1E40AF; font-size: 11px; font-weight: bold;")
        layout.addWidget(desc)

        # 1. 학교 전체 예산 및 기본 단가/기본 1인당 배정액 설정
        budget_box = QWidget()
        budget_box.setStyleSheet(
            "background-color: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; padding: 6px;"
        )
        b_layout = QVBoxLayout(budget_box)
        b_layout.setContentsMargins(12, 8, 12, 8)
        b_layout.setSpacing(6)

        row1 = QHBoxLayout()
        lbl_budget = QLabel("학교 전체 연간 시간외 총액 (선택, 0=미입력):")
        lbl_budget.setStyleSheet("font-weight: bold; font-size: 11px; border: none;")
        row1.addWidget(lbl_budget)

        self.budget_spin = QSpinBox()
        self.budget_spin.setRange(0, 2000000000)
        self.budget_spin.setSingleStep(100000)
        self.budget_spin.setSpecialValueText("미입력 (0원 - 나중에 계산)")
        self.budget_spin.setSuffix(" 원")
        self.budget_spin.setMinimumWidth(210)
        self.budget_spin.setMinimumHeight(30)
        self.budget_spin.setValue(int(self.app_settings.get("annual_budget", 0) or 0))
        self.budget_spin.valueChanged.connect(self.update_threshold_preview)
        row1.addWidget(self.budget_spin)
        b_layout.addLayout(row1)

        row_alloc = QHBoxLayout()
        lbl_def_alloc = QLabel("기본 1인당 연간 수당 배정액 (선택, 0=미입력):")
        lbl_def_alloc.setStyleSheet("font-weight: bold; font-size: 11px; border: none;")
        row_alloc.addWidget(lbl_def_alloc)

        self.default_alloc_spin = QSpinBox()
        self.default_alloc_spin.setRange(0, 500000000)
        self.default_alloc_spin.setSingleStep(50000)
        self.default_alloc_spin.setSpecialValueText("미입력 (0원 - 나중에 계산)")
        self.default_alloc_spin.setSuffix(" 원 / 인")
        self.default_alloc_spin.setMinimumWidth(210)
        self.default_alloc_spin.setMinimumHeight(30)
        self.default_alloc_spin.setValue(int(self.app_settings.get("default_allocated_budget", 0) or 0))
        self.default_alloc_spin.valueChanged.connect(self.update_threshold_preview)
        row_alloc.addWidget(self.default_alloc_spin)
        b_layout.addLayout(row_alloc)

        row2 = QHBoxLayout()
        lbl_def_rate = QLabel("기본 1시간당 수당 단가 (선택, 0=미입력):")
        lbl_def_rate.setStyleSheet("font-weight: bold; font-size: 11px; border: none;")
        row2.addWidget(lbl_def_rate)

        self.default_rate_spin = QSpinBox()
        self.default_rate_spin.setRange(0, 200000)
        self.default_rate_spin.setSingleStep(100)
        self.default_rate_spin.setSpecialValueText("미입력 (0원 - 시간만 먼저 누계)")
        self.default_rate_spin.setSuffix(" 원 / 시간")
        self.default_rate_spin.setMinimumWidth(210)
        self.default_rate_spin.setMinimumHeight(30)
        self.default_rate_spin.setValue(int(self.app_settings.get("default_hourly_rate", 0) or 0))
        row2.addWidget(self.default_rate_spin)
        b_layout.addLayout(row2)

        self.threshold_lbl = QLabel("")
        self.threshold_lbl.setStyleSheet("color: #DC2626; font-size: 11px; font-weight: bold; border: none;")
        b_layout.addWidget(self.threshold_lbl)
        self.update_threshold_preview()

        self.deduct_check = QCheckBox("시간외 근무시간 자동 추출 시 기본 1시간 공제 적용 (해제 시 신청시간 전체 합산)")
        self.deduct_check.setChecked(bool(self.app_settings.get("deduct_one_hour", False)))
        self.deduct_check.setStyleSheet("font-size: 11px; color: #334155; border: none;")
        b_layout.addWidget(self.deduct_check)

        layout.addWidget(budget_box)

        # 2. 교직원 개인별 1시간당 단가 및 1인당 연간 배정 금액 테이블
        staff_header_row = QHBoxLayout()
        lbl_staff = QLabel("👥 개인별 1시간당 단가 및 1인당 연간 배정액 (0원 비워두면 시간만 먼저 누계)")
        lbl_staff.setStyleSheet("font-weight: bold; font-size: 11px; color: #0F172A;")
        staff_header_row.addWidget(lbl_staff)
        staff_header_row.addStretch()

        import_wizet_btn = QPushButton("🔄 누가기록/Wizet 명단 불러오기")
        import_wizet_btn.setStyleSheet("font-size: 10px; padding: 3px 7px;")
        import_wizet_btn.clicked.connect(self.import_from_wizet)
        staff_header_row.addWidget(import_wizet_btn)

        apply_all_btn = QPushButton("일괄 기본값 적용")
        apply_all_btn.setStyleSheet("font-size: 10px; padding: 3px 7px;")
        apply_all_btn.clicked.connect(self.apply_defaults_to_all)
        staff_header_row.addWidget(apply_all_btn)

        layout.addLayout(staff_header_row)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels([
            "기안자명 (성명)",
            "1시간당 단가 (원)",
            "1인당 연간 배정액 (원)",
            "관리"
        ])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Fixed)
        self.table.setColumnWidth(3, 60)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table, stretch=1)

        # 교직원 수동 추가 행
        add_row = QHBoxLayout()
        self.new_name_edit = QLineEdit()
        self.new_name_edit.setPlaceholderText("추가할 기안자명 (예: 홍길동)")
        self.new_name_edit.setMinimumHeight(30)
        add_row.addWidget(self.new_name_edit, stretch=2)

        self.new_rate_spin = QSpinBox()
        self.new_rate_spin.setRange(0, 200000)
        self.new_rate_spin.setSingleStep(100)
        self.new_rate_spin.setSpecialValueText("단가 미입력(0)")
        self.new_rate_spin.setSuffix(" 원/h")
        self.new_rate_spin.setMinimumHeight(30)
        self.new_rate_spin.setValue(int(self.app_settings.get("default_hourly_rate", 0) or 0))
        add_row.addWidget(self.new_rate_spin, stretch=2)

        self.new_alloc_spin = QSpinBox()
        self.new_alloc_spin.setRange(0, 500000000)
        self.new_alloc_spin.setSingleStep(50000)
        self.new_alloc_spin.setSpecialValueText("배정액 미입력(0)")
        self.new_alloc_spin.setSuffix(" 원")
        self.new_alloc_spin.setMinimumHeight(30)
        self.new_alloc_spin.setValue(int(self.app_settings.get("default_allocated_budget", 0) or 0))
        add_row.addWidget(self.new_alloc_spin, stretch=2)

        add_btn = QPushButton("+ 직원 추가")
        add_btn.setObjectName("PrimaryBtn")
        add_btn.setMinimumHeight(30)
        add_btn.clicked.connect(self.on_add_staff)
        add_row.addWidget(add_btn, stretch=1)

        layout.addLayout(add_row)

        # 하단 버튼
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        profile_btn = QPushButton("👤 사용자/직위 변경")
        profile_btn.setMinimumHeight(36)
        profile_btn.clicked.connect(self.on_change_profile)
        btn_row.addWidget(profile_btn)

        btn_row.addStretch()

        cancel_btn = QPushButton("취소")
        cancel_btn.setMinimumHeight(36)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        save_btn = QPushButton("💾 세팅 저장 및 누적시간 재계산")
        save_btn.setObjectName("PrimaryBtn")
        save_btn.setMinimumHeight(36)
        save_btn.clicked.connect(self.on_save)
        btn_row.addWidget(save_btn)

        layout.addLayout(btn_row)
        outer.addWidget(card)

        self.load_staff_into_table()

    def update_threshold_preview(self):
        val = self.budget_spin.value()
        alloc = self.default_alloc_spin.value()
        if val > 0:
            two_thirds = int(round(val * (2.0 / 3.0)))
            self.threshold_lbl.setText(f"🚨 학교 총액 2/3 경보 기준액: {two_thirds:,}원 이상 시 빨간색 가능시간 표시")
        elif alloc > 0:
            two_thirds = int(round(alloc * (2.0 / 3.0)))
            self.threshold_lbl.setText(f"🚨 1인당 배정액 2/3 경보 기준액: {two_thirds:,}원 이상 시 빨간색 가능시간 표시")
        else:
            self.threshold_lbl.setText("⏱ 현재 예산/배정액 미입력 상태: 시간(h) 누계를 먼저 기록하며 나중에 입력 시 자동 계산됩니다.")

    def load_staff_into_table(self):
        self.table.setRowCount(0)
        staff_rates = self.app_settings.get("staff_rates", {})
        default_rate = int(self.app_settings.get("default_hourly_rate", 0) or 0)
        default_alloc = int(self.app_settings.get("default_allocated_budget", 0) or 0)

        # 이미 누가기록에 등장한 모든 직원 이름도 테이블에 표시하여 언제든 단가/배정액을 입력할 수 있게 함
        all_names = settings.get_all_known_staff_names(self.app_settings)
        for name in all_names:
            info = staff_rates.get(name, {})
            if isinstance(info, dict):
                rate = int(info.get("hourly_rate", default_rate) or 0)
                alloc = int(info.get("allocated_budget", default_alloc) or 0)
            else:
                rate = int(info or 0)
                alloc = default_alloc
            self.append_staff_row(name, rate, alloc)

    def append_staff_row(self, name: str, rate: int, alloc: int = 0):
        row = self.table.rowCount()
        self.table.insertRow(row)

        name_item = QTableWidgetItem(name)
        name_item.setTextAlignment(Qt.AlignVCenter | Qt.AlignLeft)
        self.table.setItem(row, 0, name_item)

        rate_spin = QSpinBox()
        rate_spin.setRange(0, 200000)
        rate_spin.setSingleStep(100)
        rate_spin.setSpecialValueText("미입력 (0원)")
        rate_spin.setSuffix(" 원")
        rate_spin.setValue(rate)
        rate_spin.setStyleSheet("border: none; background: transparent; font-weight: bold;")
        self.table.setCellWidget(row, 1, rate_spin)

        alloc_spin = QSpinBox()
        alloc_spin.setRange(0, 500000000)
        alloc_spin.setSingleStep(50000)
        alloc_spin.setSpecialValueText("미입력 (0원)")
        alloc_spin.setSuffix(" 원")
        alloc_spin.setValue(alloc)
        alloc_spin.setStyleSheet("border: none; background: transparent; font-weight: bold;")
        self.table.setCellWidget(row, 2, alloc_spin)

        del_btn = QPushButton("삭제")
        del_btn.setStyleSheet(
            "QPushButton { background: #FEE2E2; color: #DC2626; border: none; border-radius: 4px; font-size: 10px; padding: 2px 6px; }"
            "QPushButton:hover { background: #FECACA; }"
        )
        del_btn.clicked.connect(lambda checked=False, btn=del_btn: self.remove_row_by_button(btn))
        self.table.setCellWidget(row, 3, del_btn)
        self.table.setRowHeight(row, 32)

    def remove_row_by_button(self, btn: QPushButton):
        for r in range(self.table.rowCount()):
            if self.table.cellWidget(r, 3) == btn:
                item = self.table.item(r, 0)
                if item and item.text().strip():
                    self._removed_staff_names.append(item.text().strip())
                self.table.removeRow(r)
                break

    def on_add_staff(self):
        name = self.new_name_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "입력 확인", "추가할 교직원(기안자명) 성명을 입력하세요.")
            return
        rate = self.new_rate_spin.value()
        alloc = self.new_alloc_spin.value()
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 0)
            if item and item.text().strip() == name:
                r_spin = self.table.cellWidget(r, 1)
                a_spin = self.table.cellWidget(r, 2)
                if isinstance(r_spin, QSpinBox):
                    r_spin.setValue(rate)
                if isinstance(a_spin, QSpinBox):
                    a_spin.setValue(alloc)
                self.new_name_edit.clear()
                return

        self.append_staff_row(name, rate, alloc)
        self.new_name_edit.clear()

    def import_from_wizet(self):
        cand_names = settings.get_all_known_staff_names(self.app_settings)
        if not cand_names:
            QMessageBox.information(self, "알림", "저장된 교직원 또는 누가기록 명단이 없습니다.")
            return

        existing = set()
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 0)
            if item:
                existing.add(item.text().strip())

        added = 0
        def_rate = self.default_rate_spin.value()
        def_alloc = self.default_alloc_spin.value()
        for pname in cand_names:
            pname = pname.strip()
            if pname and pname not in existing:
                self.append_staff_row(pname, def_rate, def_alloc)
                existing.add(pname)
                added += 1

        QMessageBox.information(self, "가져오기 완료", f"{added}명의 교직원을 목록에 추가했습니다.")

    def apply_defaults_to_all(self):
        def_rate = self.default_rate_spin.value()
        def_alloc = self.default_alloc_spin.value()
        for r in range(self.table.rowCount()):
            r_spin = self.table.cellWidget(r, 1)
            a_spin = self.table.cellWidget(r, 2)
            if isinstance(r_spin, QSpinBox):
                r_spin.setValue(def_rate)
            if isinstance(a_spin, QSpinBox):
                a_spin.setValue(def_alloc)

    def on_change_profile(self):
        from ui.role_dialog import RoleDialog
        dlg = RoleDialog(self)
        if dlg.exec() == QDialog.Accepted:
            self.on_save(silent=True)
            settings.restart_program()

    def on_save(self, silent: bool = False):
        staff_rates = {}
        active_norms = set()
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 0)
            r_spin = self.table.cellWidget(r, 1)
            a_spin = self.table.cellWidget(r, 2)
            if item and item.text().strip():
                sname = item.text().strip()
                active_norms.add(settings.normalize_person_name(sname))
                srate = r_spin.value() if isinstance(r_spin, QSpinBox) else 0
                salloc = a_spin.value() if isinstance(a_spin, QSpinBox) else 0
                staff_rates[sname] = {
                    "hourly_rate": srate,
                    "allocated_budget": salloc,
                    "role": "teacher"
                }

        # 삭제 버튼으로 제거한 대상자들 영구 삭제 처리
        really_removed = [
            n for n in self._removed_staff_names
            if settings.normalize_person_name(n) not in active_norms
        ]
        if really_removed:
            settings.delete_overtime_staff(really_removed, delete_records=True)

        # 수동 추가/유지된 대상자는 excluded_overtime_staff에서 해제
        cur_settings = settings.load_settings()
        excl = [
            x for x in (cur_settings.get("excluded_overtime_staff") or [])
            if settings.normalize_person_name(x) not in active_norms
        ]

        settings.save_settings_dict({
            "annual_budget": self.budget_spin.value(),
            "default_hourly_rate": self.default_rate_spin.value(),
            "default_allocated_budget": self.default_alloc_spin.value(),
            "deduct_one_hour": self.deduct_check.isChecked(),
            "staff_rates": staff_rates,
            "excluded_overtime_staff": excl
        })
        if not silent:
            self.accept()
