from PySide6.QtCore import Qt, QDate, QTime
from PySide6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QComboBox, QDateEdit, QTimeEdit, QDoubleSpinBox, QCheckBox, QLineEdit,
    QMessageBox, QGraphicsDropShadowEffect, QFormLayout, QFrame
)
from PySide6.QtGui import QColor
from ui.style import STYLE_SHEET
import settings
import neis_extractor


class ManualOvertimeDialog(QDialog):
    """
    사용자별 시간외 근무 수동기록 다이얼로그:
    - 관리자: 기존 직원 선택 또는 신규 교직원 성명 직접 입력 후 날짜·시간대·인정시간 수동기록
    - 교사: 본인 성명 고정(lock_drafter=True) 상태로 본인 시간외 근무 수동기록
    - 동일 (사용자 + 날짜 + 시간대) 중복 자동 방지 및 '저장 후 계속 입력' 지원
    """
    def __init__(self, preset_drafter: str = "", lock_drafter: bool = False, parent=None):
        super().__init__(parent)
        self.preset_drafter = (preset_drafter or "").strip()
        self.lock_drafter = bool(lock_drafter)
        self.saved_records = []
        self._updating_hours = False

        self.setWindowTitle("시간외 근무 수동기록")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Dialog)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setStyleSheet(STYLE_SHEET)
        self.setFixedSize(430, 415)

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

        title_txt = "✍ 나의 시간외 근무 수동기록" if self.lock_drafter else "✍ 사용자별 시간외 근무 수동기록"
        header = QLabel(title_txt)
        header.setObjectName("HeaderLabel")
        layout.addWidget(header)

        sub_lbl = QLabel(
            "상신일자가 아닌 실제 [초과근무신청 시간외 근무신청 일자: 년·월·일, 시~시]를 입력해 누가기록합니다."
        )
        sub_lbl.setWordWrap(True)
        sub_lbl.setStyleSheet("font-size: 11px; color: #64748B;")
        layout.addWidget(sub_lbl)

        form_box = QFrame()
        form_box.setObjectName("ManualFormBox")
        form_box.setStyleSheet(
            "QFrame#ManualFormBox { background-color: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; }"
            "QFrame#ManualFormBox QLabel { border: none; background: transparent; font-weight: bold; color: #334155; }"
        )
        form = QFormLayout(form_box)
        form.setContentsMargins(12, 12, 12, 12)
        form.setSpacing(9)
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)

        # 1. 사용자(기안자) 선택 / 직접 입력
        self.drafter_combo = QComboBox()
        self.drafter_combo.setEditable(not self.lock_drafter)
        self.drafter_combo.setMinimumHeight(30)
        app_settings = settings.load_settings()
        known_names = sorted(
            n for n in settings.get_all_known_staff_names(app_settings)
            if not settings.is_invalid_dummy_staff_name(n)
        )
        if self.preset_drafter and self.preset_drafter not in known_names:
            known_names.insert(0, self.preset_drafter)
        for nm in known_names:
            self.drafter_combo.addItem(nm)
        if self.preset_drafter:
            idx = self.drafter_combo.findText(self.preset_drafter)
            if idx >= 0:
                self.drafter_combo.setCurrentIndex(idx)
            else:
                self.drafter_combo.setEditText(self.preset_drafter)
        elif self.drafter_combo.isEditable():
            self.drafter_combo.setEditText("")
            self.drafter_combo.lineEdit().setPlaceholderText("교직원 성명 선택 또는 직접 입력")
        if self.lock_drafter:
            self.drafter_combo.setEnabled(False)
        form.addRow(QLabel("사용자 성명:"), self.drafter_combo)

        # 2. 시간외 신청 일자
        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("yyyy-MM-dd")
        self.date_edit.setDate(QDate.currentDate())
        self.date_edit.setMinimumHeight(30)
        form.addRow(QLabel("시간외 근무 일자:"), self.date_edit)

        # 3. 시작 ~ 종료 시간
        time_row = QHBoxLayout()
        time_row.setSpacing(6)
        self.start_time = QTimeEdit()
        self.start_time.setDisplayFormat("HH:mm")
        self.start_time.setTime(QTime(17, 0))
        self.start_time.setMinimumHeight(30)
        self.start_time.timeChanged.connect(self._recalc_hours)
        time_row.addWidget(self.start_time)

        tilde = QLabel("~")
        tilde.setAlignment(Qt.AlignCenter)
        tilde.setStyleSheet("border: none; font-weight: bold;")
        time_row.addWidget(tilde)

        self.end_time = QTimeEdit()
        self.end_time.setDisplayFormat("HH:mm")
        self.end_time.setTime(QTime(19, 0))
        self.end_time.setMinimumHeight(30)
        self.end_time.timeChanged.connect(self._recalc_hours)
        time_row.addWidget(self.end_time)
        form.addRow(QLabel("근무 시간대 (시~시):"), time_row)

        # 4. 평일 1시간 공제 옵션
        self.deduct_check = QCheckBox("평일 1시간 공제 자동 적용")
        self.deduct_check.setChecked(bool(app_settings.get("deduct_one_hour", False)))
        self.deduct_check.setStyleSheet("font-size: 11px; color: #334155; border: none;")
        self.deduct_check.toggled.connect(self._recalc_hours)
        form.addRow("", self.deduct_check)

        # 5. 인정 근무시간 (자동 계산 + 수동 보정 가능)
        self.hours_spin = QDoubleSpinBox()
        self.hours_spin.setRange(0.25, 24.0)
        self.hours_spin.setSingleStep(0.5)
        self.hours_spin.setDecimals(2)
        self.hours_spin.setSuffix(" 시간")
        self.hours_spin.setMinimumHeight(30)
        form.addRow(QLabel("인정 시간:"), self.hours_spin)

        # 6. 사유/메모 (선택)
        self.memo_edit = QLineEdit()
        self.memo_edit.setPlaceholderText("예: 학부모 상담, 교육과정 협의 (선택 입력)")
        self.memo_edit.setMinimumHeight(30)
        form.addRow(QLabel("사유/메모:"), self.memo_edit)

        layout.addWidget(form_box)

        self.status_lbl = QLabel("")
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setStyleSheet(
            "background-color: #EFF6FF; color: #1D4ED8; font-size: 11px; font-weight: bold; "
            "border: 1px solid #BFDBFE; border-radius: 5px; padding: 5px 8px;"
        )
        self.status_lbl.hide()
        layout.addWidget(self.status_lbl)

        layout.addStretch()

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)

        cancel_btn = QPushButton("닫기")
        cancel_btn.setMinimumHeight(34)
        cancel_btn.clicked.connect(self._on_close)
        btn_row.addWidget(cancel_btn)

        save_next_btn = QPushButton("➕ 저장 후 계속")
        save_next_btn.setMinimumHeight(34)
        save_next_btn.setStyleSheet(
            "QPushButton { background-color: #DCFCE7; border: 1px solid #86EFAC; color: #166534; font-weight: bold; border-radius: 7px; padding: 4px 10px; }"
            "QPushButton:hover { background-color: #BBF7D0; }"
        )
        save_next_btn.clicked.connect(lambda: self._save_entry(close_after=False))
        btn_row.addWidget(save_next_btn)

        save_close_btn = QPushButton("💾 저장 후 닫기")
        save_close_btn.setObjectName("PrimaryBtn")
        save_close_btn.setMinimumHeight(34)
        save_close_btn.clicked.connect(lambda: self._save_entry(close_after=True))
        btn_row.addWidget(save_close_btn)

        layout.addLayout(btn_row)
        outer.addWidget(card)

        self._recalc_hours()

    def _recalc_hours(self):
        if self._updating_hours:
            return
        self._updating_hours = True
        try:
            st = self.start_time.time()
            ed = self.end_time.time()
            hrs = neis_extractor.calculate_hours_from_range(
                st.hour(), st.minute(), ed.hour(), ed.minute(),
                deduct_one_hour=self.deduct_check.isChecked()
            )
            if hrs > 0:
                self.hours_spin.setValue(hrs)
        finally:
            self._updating_hours = False

    def _show_status(self, text: str, bg: str, fg: str, border: str):
        self.status_lbl.setText(text)
        self.status_lbl.setStyleSheet(
            f"background-color: {bg}; color: {fg}; font-size: 11px; font-weight: bold; "
            f"border: 1px solid {border}; border-radius: 5px; padding: 5px 8px;"
        )
        self.status_lbl.show()

    def _save_entry(self, close_after: bool = True) -> bool:
        drafter = self.drafter_combo.currentText().strip()
        if not drafter or settings.is_invalid_dummy_staff_name(drafter):
            QMessageBox.warning(
                self, "입력 확인",
                "올바른 교직원(사용자) 성명을 선택하거나 직접 입력해 주세요."
            )
            return False

        work_date = self.date_edit.date().toString("yyyy-MM-dd")
        st_str = self.start_time.time().toString("HH:mm")
        ed_str = self.end_time.time().toString("HH:mm")
        if ed_str <= st_str:
            QMessageBox.warning(
                self, "시간 입력 오류",
                "종료 시각은 시작 시각보다 이후여야 합니다."
            )
            return False

        hours = round(float(self.hours_spin.value()), 2)
        if hours <= 0:
            QMessageBox.warning(self, "시간 입력 오류", "인정 근무시간은 0시간보다 커야 합니다.")
            return False

        memo = self.memo_edit.text().strip()
        time_range = f"{st_str} ~ {ed_str}"
        raw_text = f"[수동기록] {drafter} {work_date} {time_range}" + (f" ({memo})" if memo else "")

        item = {
            "drafter": drafter,
            "work_date": work_date,
            "time_range": time_range,
            "hours": hours,
            "raw_text": raw_text,
        }

        saved, duplicates = settings.save_overtime_items_to_settings([item], skip_duplicates=True)
        if duplicates and not saved:
            d0 = duplicates[0]
            self._show_status(
                f"🚫 [중복 입력 방지] {d0['drafter']} | {d0['work_date']} ({d0['time_range']}) 기록이 이미 존재합니다.",
                "#FEF3C7", "#B45309", "#FDE68A"
            )
            QMessageBox.warning(
                self,
                "중복 기록 경고",
                f"이미 동일한 날짜와 시간대의 시간외 근무 기록이 저장되어 있습니다.\n\n"
                f"• 사용자: {d0['drafter']}\n"
                f"• 신청일자: {d0['work_date']} ({d0['time_range']})\n\n"
                f"같은 날짜의 다른 시간대를 추가하려면 시간대를 변경해 주세요."
            )
            return False

        if saved:
            self.saved_records.extend(saved)
            rec = saved[0]
            # 신규 직원 입력 시 콤보박스에도 즉시 반영
            if self.drafter_combo.findText(rec["drafter"]) < 0:
                self.drafter_combo.addItem(rec["drafter"])
            self._show_status(
                f"✅ [수동기록 완료] {rec['drafter']} | {rec['work_date']} ({rec['time_range']}, +{rec['hours']:g}시간) 저장됨!",
                "#DCFCE7", "#166534", "#86EFAC"
            )
            if close_after:
                self.accept()
            else:
                self.memo_edit.clear()
            return True

        return False

    def _on_close(self):
        if self.saved_records:
            self.accept()
        else:
            self.reject()
