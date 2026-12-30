import re
import uuid
from datetime import datetime
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QDoubleSpinBox, QComboBox, QPushButton, QTextEdit, QMessageBox,
    QApplication, QGraphicsDropShadowEffect, QCheckBox, QTableWidget,
    QTableWidgetItem, QHeaderView
)
from PySide6.QtGui import QColor
from ui.style import STYLE_SHEET
import settings
import neis_extractor


class ExtractConfirmDialog(QDialog):
    """
    4세대 나이스에서 클릭/복사된 1건 또는 여러 건(다중 행 테이블)의 초과근무신청 내역을
    컬럼별로 분리된 표에서 한눈에 확인·수정하고 일괄 누가기록하는 창.
    - '완결', '전결', 결재자(교장/교감) 이름은 자동으로 제외되고 각 행의 실제 기안자명만 추출됩니다.
    - 단가나 연간 배정액이 입력되지 않은(0원) 상태에서도 시간 누계를 먼저 저장합니다.
    """
    def __init__(self, initial_text: str = "", parsed_items: list = None, ocr_rows_meta: list = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("4세대 나이스 초과근무신청 인식 및 누가기록")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Dialog)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setStyleSheet(STYLE_SHEET)
        self.setFixedSize(640, 600)

        self.app_settings = settings.load_settings()
        self.ocr_rows_meta = ocr_rows_meta or []
        self.saved_records = []
        self.should_notify = False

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
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(8)

        title = QLabel("🔍 4세대 나이스 시간외 근무신청 확인·수동입력 (다중 행 지원)")
        title.setObjectName("HeaderLabel")
        layout.addWidget(title)

        tool_row = QHBoxLayout()
        tool_row.setSpacing(6)

        clip_btn = QPushButton("📋 클립보드(Ctrl+C)에서 불러오기")
        clip_btn.setObjectName("PrimaryBtn")
        clip_btn.setMinimumHeight(30)
        clip_btn.clicked.connect(self.load_from_clipboard)
        tool_row.addWidget(clip_btn)

        add_row_btn = QPushButton("+ 빈 행 추가")
        add_row_btn.setMinimumHeight(30)
        add_row_btn.clicked.connect(lambda: self.append_record_row({
            "drafter": "",
            "work_date": datetime.now().strftime("%Y-%m-%d"),
            "time_range": "16:30 ~ 20:30",
            "hours": 4.0
        }))
        tool_row.addWidget(add_row_btn)
        tool_row.addStretch()

        layout.addLayout(tool_row)

        lbl_raw = QLabel("인식된 나이스 화면 텍스트 (컬럼 구분자 '|' 적용 — 직접 수정 시 아래 표가 자동 갱신됨):")
        lbl_raw.setObjectName("SectionLabel")
        layout.addWidget(lbl_raw)

        self.raw_edit = QTextEdit()
        self.raw_edit.setPlaceholderText(
            "여러 줄의 초과근무신청 표를 캡처하거나 붙여넣으면 행별로 자동 분리됩니다.\n"
            "예시:\n초과근무신청 시간외 근무신청 일자: 2026-11-12 16:30~20:30  |  홍길동  |  최상진  |  완결"
        )
        self.raw_edit.setFixedHeight(85)
        if initial_text:
            self.raw_edit.setPlainText(initial_text)
        self.raw_edit.textChanged.connect(self.on_raw_text_changed)
        layout.addWidget(self.raw_edit)

        # 추출된 다중 건 편집 테이블
        tbl_header = QHBoxLayout()
        self.tbl_count_lbl = QLabel("📋 추출된 시간외 근무 목록 (0건)")
        self.tbl_count_lbl.setStyleSheet("font-weight: bold; font-size: 12px; color: #0F172A;")
        tbl_header.addWidget(self.tbl_count_lbl)
        tbl_header.addStretch()
        layout.addLayout(tbl_header)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels([
            "선택",
            "구분",
            "기안자명 (성명)",
            "시간외 근무 일자",
            "근무 시간대 (시~시)",
            "근무 시간(h)",
            "삭제"
        ])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        self.table.setColumnWidth(0, 38)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Fixed)
        self.table.setColumnWidth(1, 74)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.Fixed)
        self.table.setColumnWidth(5, 84)
        self.table.horizontalHeader().setSectionResizeMode(6, QHeaderView.Fixed)
        self.table.setColumnWidth(6, 48)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table, stretch=1)

        # 합계 및 단가/배정액 미입력 안내 배너
        self.preview_lbl = QLabel("")
        self.preview_lbl.setWordWrap(True)
        self.preview_lbl.setStyleSheet(
            "background-color: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 6px; padding: 8px; font-size: 11px; color: #1E40AF; font-weight: bold;"
        )
        layout.addWidget(self.preview_lbl)

        info_note = QLabel(
            "💡 결재자(교장·교감) 성명이나 '완결·대기' 등의 결재상태는 기안자에서 자동 제외됩니다.\n"
            "💡 시간당 단가나 연간 배정 금액을 아직 입력하지 않았어도, 시간(h) 누계가 먼저 기록되며 추후 단가 입력 시 자동 계산됩니다."
        )
        info_note.setWordWrap(True)
        info_note.setStyleSheet("color: #475569; font-size: 10.5px;")
        layout.addWidget(info_note)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        cancel_btn = QPushButton("취소")
        cancel_btn.setMinimumHeight(38)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        save_only_btn = QPushButton("💾 선택 항목 누가기록만 저장 (전송 안 함)")
        save_only_btn.setObjectName("PrimaryBtn")
        save_only_btn.setMinimumHeight(38)
        save_only_btn.clicked.connect(lambda: self.on_confirm_save(send_notify=False))
        btn_row.addWidget(save_only_btn)

        save_and_send_btn = QPushButton("🔔 저장 후 해당 직원에게 알림 전송")
        save_and_send_btn.setObjectName("SuccessBtn")
        save_and_send_btn.setMinimumHeight(38)
        save_and_send_btn.clicked.connect(lambda: self.on_confirm_save(send_notify=True))
        btn_row.addWidget(save_and_send_btn)

        layout.addLayout(btn_row)
        outer.addWidget(card)

        if parsed_items:
            self.populate_table(parsed_items)
        elif initial_text:
            self.on_raw_text_changed()
        else:
            self.append_record_row({
                "drafter": "",
                "work_date": datetime.now().strftime("%Y-%m-%d"),
                "time_range": "16:30 ~ 20:30",
                "hours": 4.0
            })

    def populate_table(self, items: list):
        self.table.setRowCount(0)
        for item in items:
            self.append_record_row(item)
        self.update_amount_preview()

    def append_record_row(self, item: dict):
        row = self.table.rowCount()
        self.table.insertRow(row)

        # 0. 체크박스
        cb_widget = QWidget()
        cb_layout = QHBoxLayout(cb_widget)
        cb_layout.setContentsMargins(0, 0, 0, 0)
        cb_layout.setAlignment(Qt.AlignCenter)
        cb = QCheckBox()
        cb.setChecked(True)
        cb.toggled.connect(self.update_amount_preview)
        cb_layout.addWidget(cb)
        self.table.setCellWidget(row, 0, cb_widget)

        # 1. 구분 (추가 / 기결취소)
        action_combo = QComboBox()
        action_combo.addItems(["추가(+)", "기결취소(-)"])
        if item.get("is_cancel"):
            action_combo.setCurrentIndex(1)
            action_combo.setStyleSheet("color: #DC2626; font-weight: bold;")
        else:
            action_combo.setCurrentIndex(0)
            action_combo.setStyleSheet("color: #1D4ED8; font-weight: bold;")
        action_combo.currentIndexChanged.connect(
            lambda idx, cmb=action_combo: (
                cmb.setStyleSheet("color: #DC2626; font-weight: bold;" if idx == 1 else "color: #1D4ED8; font-weight: bold;"),
                self.update_amount_preview()
            )
        )
        self.table.setCellWidget(row, 1, action_combo)

        # 2. 기안자명 콤보박스 (수정 가능 + 미등록 직원도 자유 입력)
        drafter_combo = QComboBox()
        drafter_combo.setEditable(True)
        drafter_combo.lineEdit().setPlaceholderText("기안자명 입력")
        known_names = settings.get_all_known_staff_names(self.app_settings)
        admin_names = neis_extractor.get_admin_approver_names()
        for sname in known_names:
            if sname not in admin_names:
                drafter_combo.addItem(sname)
        drafter_combo.setCurrentText(item.get("drafter", ""))
        drafter_combo.currentTextChanged.connect(self.update_amount_preview)
        self.table.setCellWidget(row, 2, drafter_combo)

        # 3. 신청 일자
        date_edit = QLineEdit(item.get("work_date", datetime.now().strftime("%Y-%m-%d")))
        date_edit.setAlignment(Qt.AlignCenter)
        self.table.setCellWidget(row, 3, date_edit)

        # 4. 신청 시간대
        trange_edit = QLineEdit(item.get("time_range", "" if item.get("is_cancel") else "16:30 ~ 20:30"))
        trange_edit.setAlignment(Qt.AlignCenter)
        self.table.setCellWidget(row, 4, trange_edit)

        # 5. 근무 시간 SpinBox
        hours_spin = QDoubleSpinBox()
        hours_spin.setRange(0.0, 24.0)
        hours_spin.setSingleStep(0.5)
        hours_spin.setDecimals(2)
        hours_spin.setSuffix(" h")
        default_hrs = 0.0 if item.get("is_cancel") and not item.get("hours") else float(item.get("hours", 4.0) or 0.0)
        hours_spin.setValue(default_hrs)
        hours_spin.valueChanged.connect(self.update_amount_preview)
        self.table.setCellWidget(row, 5, hours_spin)

        # 시간대 수정 시 자동으로 근무시간 재계산
        def on_trange_changed(txt: str, spin=hours_spin):
            m = re.search(r"(\d{1,2})\s*[:.시]\s*(\d{2})\s*분?\s*(?:~|-|∼|〜)\s*(\d{1,2})\s*[:.시]\s*(\d{2})", txt)
            if m:
                sh, sm, eh, em = map(int, m.groups())
                deduct = bool(self.app_settings.get("deduct_one_hour", False))
                hrs = neis_extractor.calculate_hours_from_range(sh, sm, eh, em, deduct)
                spin.setValue(hrs)

        trange_edit.textChanged.connect(on_trange_changed)

        # 6. 삭제 버튼
        del_btn = QPushButton("삭제")
        del_btn.setStyleSheet(
            "QPushButton { background: #FEE2E2; color: #DC2626; border: none; border-radius: 4px; font-size: 10px; padding: 2px 4px; }"
            "QPushButton:hover { background: #FECACA; }"
        )
        del_btn.clicked.connect(lambda checked=False, btn=del_btn: self.remove_row_by_button(btn))
        self.table.setCellWidget(row, 6, del_btn)

        self.table.setRowHeight(row, 34)
        self.update_amount_preview()

    def remove_row_by_button(self, btn: QPushButton):
        for r in range(self.table.rowCount()):
            if self.table.cellWidget(r, 6) == btn:
                self.table.removeRow(r)
                break
        self.update_amount_preview()

    def on_raw_text_changed(self):
        txt = self.raw_edit.toPlainText().strip()
        if not txt:
            return
        known_names = settings.get_all_known_staff_names(self.app_settings)
        deduct = bool(self.app_settings.get("deduct_one_hour", False))
        # 사용자가 텍스트를 직접 수정한 경우에는 줄 단위 파서(ocr_rows_meta=None)로 재파싱
        items = neis_extractor.parse_neis_overtime_text(txt, known_names, deduct, ocr_rows_meta=None)
        if items:
            self.populate_table(items)

    def _get_row_data(self, row: int) -> dict:
        cb_w = self.table.cellWidget(row, 0)
        cb = cb_w.findChild(QCheckBox) if cb_w else None
        checked = cb.isChecked() if cb else True

        action_cmb = self.table.cellWidget(row, 1)
        is_cancel = (action_cmb.currentIndex() == 1) if isinstance(action_cmb, QComboBox) else False

        combo = self.table.cellWidget(row, 2)
        drafter = combo.currentText().strip() if isinstance(combo, QComboBox) else ""

        date_e = self.table.cellWidget(row, 3)
        wdate = date_e.text().strip() if isinstance(date_e, QLineEdit) else ""

        trange_e = self.table.cellWidget(row, 4)
        trange = trange_e.text().strip() if isinstance(trange_e, QLineEdit) else ""

        h_spin = self.table.cellWidget(row, 5)
        hours = round(h_spin.value(), 2) if isinstance(h_spin, QDoubleSpinBox) else 0.0

        return {
            "checked": checked,
            "is_cancel": is_cancel,
            "drafter": drafter,
            "work_date": wdate,
            "time_range": trange,
            "hours": hours
        }

    def update_amount_preview(self):
        row_count = self.table.rowCount()
        checked_rows = []
        for r in range(row_count):
            d = self._get_row_data(r)
            if d["checked"]:
                checked_rows.append(d)

        self.tbl_count_lbl.setText(f"📋 추출된 시간외 근무 목록 (전체 {row_count}건 중 {len(checked_rows)}건 선택됨)")

        add_rows = [d for d in checked_rows if not d["is_cancel"]]
        cancel_rows = [d for d in checked_rows if d["is_cancel"]]

        add_hours = round(sum(d["hours"] for d in add_rows), 2)
        cancel_hours = round(sum(d["hours"] for d in cancel_rows), 2)

        if cancel_rows and not add_rows:
            self.preview_lbl.setStyleSheet(
                "background-color: #FEF2F2; border: 1px solid #FCA5A5; border-radius: 6px; padding: 8px; font-size: 11px; color: #B91C1C; font-weight: bold;"
            )
            self.preview_lbl.setText(
                f"🗑️ 초과근무 기결취소 선택: {len(cancel_rows)}건 (기존 누가기록에서 삭제 및 합계에서 -{cancel_hours:g}시간 차감)"
            )
            return

        self.preview_lbl.setStyleSheet(
            "background-color: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 6px; padding: 8px; font-size: 11px; color: #1E40AF; font-weight: bold;"
        )
        staff_rates = self.app_settings.get("staff_rates", {})
        def_rate = int(self.app_settings.get("default_hourly_rate", 0) or 0)
        known_names = settings.get_all_known_staff_names(self.app_settings)

        total_amt = 0
        any_unrated = False
        for d in add_rows:
            matched = settings.resolve_matching_staff_name(d["drafter"], known_names) if d["drafter"] else ""
            if matched in staff_rates:
                info = staff_rates[matched]
                rate = int(info.get("hourly_rate", def_rate) if isinstance(info, dict) else info)
            else:
                rate = def_rate
            if rate > 0:
                total_amt += int(round(d["hours"] * rate))
            else:
                any_unrated = True

        cancel_suffix = f"  |  기결취소 삭제: {len(cancel_rows)}건 (-{cancel_hours:g}h)" if cancel_rows else ""
        if any_unrated and total_amt == 0:
            self.preview_lbl.setText(
                f"• 선택된 추가 건수: {len(add_rows)}건 (+{add_hours:g}시간){cancel_suffix}\n"
                f"• 현재 시간당 단가가 미입력(0원) 상태이므로 시간(h) 누계를 먼저 저장합니다. (추후 단가 입력 시 자동 수당 환산)"
            )
        else:
            rate_note = " (단가 미설정 인원 제외)" if any_unrated else ""
            self.preview_lbl.setText(
                f"• 추가 건수: {len(add_rows)}건 (+{add_hours:g}시간 / 예상 수당 +{total_amt:,}원{rate_note}){cancel_suffix}"
            )

    def load_from_clipboard(self):
        cb = QApplication.clipboard()
        if not cb:
            return
        mime = cb.mimeData()
        html_str = mime.html() if (mime and mime.hasHtml()) else ""
        plain_str = cb.text() or ""
        if plain_str.strip() or html_str.strip():
            known_names = settings.get_all_known_staff_names(self.app_settings)
            deduct = bool(self.app_settings.get("deduct_one_hour", False))
            fmt_txt, items, meta = neis_extractor.parse_clipboard_html_and_text(
                html_str, plain_str, known_names, deduct
            )
            self.ocr_rows_meta = meta
            self.raw_edit.blockSignals(True)
            self.raw_edit.setPlainText(fmt_txt)
            self.raw_edit.blockSignals(False)
            if items:
                self.populate_table(items)
        else:
            QMessageBox.information(self, "클립보드 비어있음", "클립보드에 복사된 텍스트가 없습니다.")

    def on_confirm_save(self, send_notify: bool = False):
        checked_rows = []
        for r in range(self.table.rowCount()):
            d = self._get_row_data(r)
            if d["checked"]:
                checked_rows.append((r + 1, d))

        if not checked_rows:
            QMessageBox.warning(self, "선택 확인", "저장할 시간외 근무 항목을 1개 이상 선택해 주세요.")
            return

        for row_num, d in checked_rows:
            if not d["drafter"]:
                QMessageBox.warning(
                    self, "기안자명 확인",
                    f"{row_num}번째 행의 기안자명이 비어 있습니다.\n기안자 성명을 입력하거나 선택해 주세요."
                )
                return
            if not d.get("is_cancel") and d["hours"] <= 0:
                QMessageBox.warning(
                    self, "근무시간 확인",
                    f"{row_num}번째 행({d['drafter']})의 근무 시간이 0시간입니다."
                )
                return

        cancel_items = [d for _, d in checked_rows if d.get("is_cancel")]
        add_items = [d for _, d in checked_rows if not d.get("is_cancel")]

        removed = []
        not_found = []
        if cancel_items:
            removed, not_found = settings.cancel_overtime_items_in_settings(cancel_items)
            if removed:
                rem_hrs = round(sum(float(r.get("hours", 0.0) or 0.0) for r in removed), 2)
                QMessageBox.information(
                    self,
                    "🗑️ 초과근무 기결취소 반영 완료",
                    f"기결취소된 초과근무 누가기록 {len(removed)}건(-{rem_hrs:g}시간)을 삭제하고 합계에서 차감했습니다."
                )
            elif not_found and not add_items:
                QMessageBox.information(
                    self,
                    "ℹ️ 기결취소 대상 없음",
                    "선택한 기결취소 항목과 일치하는 기존 누가기록이 없어 삭제된 내역이 없습니다."
                )
                return

        saved = []
        duplicates = []
        if add_items:
            saved, duplicates = settings.save_overtime_items_to_settings(add_items, skip_duplicates=True)

        if duplicates:
            dup_lines = "\n".join(
                f"• {d['drafter']} | {d['work_date']} ({d['time_range']}, {d['hours']:g}시간)"
                for d in duplicates[:6]
            )
            if len(duplicates) > 6:
                dup_lines += f"\n... 외 {len(duplicates) - 6}건"
            QMessageBox.information(
                self,
                "🚫 중복(동일 날짜·시간) 자동 제외 안내",
                f"이미 동일한 날짜와 시간의 시간외 근무 내역이 존재하여 중복 입력되지 않았습니다.\n"
                f"(날짜가 같더라도 시간대가 다른 항목은 정상 저장 및 합산됩니다.)\n\n"
                f"[중복 제외된 항목]\n{dup_lines}"
            )
            if not saved and not removed:
                return

        self.saved_records = saved
        self.removed_records = removed
        self.should_notify = send_notify and bool(saved)
        self.accept()
