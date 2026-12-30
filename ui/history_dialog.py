import os
import csv
from datetime import datetime
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QComboBox,
    QFileDialog, QMessageBox, QGraphicsDropShadowEffect
)
from PySide6.QtGui import QColor
from ui.style import STYLE_SHEET
import settings


class HistoryDialog(QDialog):
    """
    기안자별 시간외 근무 신청일자·시간·수당 누가기록 전체 내역 조회, 삭제, CSV 내보내기 다이얼로그
    """
    def __init__(self, filter_drafter: str = "전체", is_admin: bool = True, parent=None):
        super().__init__(parent)
        self.setWindowTitle("시간외 근무 누가기록 상세 대장")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Dialog)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setStyleSheet(STYLE_SHEET)
        self.setFixedSize(760, 540)
        self.is_admin = is_admin
        self.changed = False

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

        top_row = QHBoxLayout()
        header = QLabel("📋 기안자별 시간외 근무 누가기록 대장")
        header.setObjectName("HeaderLabel")
        top_row.addWidget(header)
        top_row.addStretch()

        top_row.addWidget(QLabel("기안자 필터:"))
        self.filter_combo = QComboBox()
        self.filter_combo.setMinimumWidth(130)
        self.filter_combo.addItem("전체")
        app_settings = settings.load_settings()
        drafters = sorted(set(
            list(app_settings.get("staff_rates", {}).keys()) +
            [r.get("drafter", "") for r in app_settings.get("overtime_records", []) if r.get("drafter")]
        ))
        for d in drafters:
            self.filter_combo.addItem(d)
        idx = self.filter_combo.findText(filter_drafter)
        if idx >= 0:
            self.filter_combo.setCurrentIndex(idx)
        self.filter_combo.currentTextChanged.connect(self.refresh_table)
        top_row.addWidget(self.filter_combo)

        export_btn = QPushButton("📥 엑셀(CSV) 저장")
        export_btn.clicked.connect(self.export_csv)
        top_row.addWidget(export_btn)

        layout.addLayout(top_row)

        self.summary_banner = QLabel("")
        self.summary_banner.setStyleSheet(
            "background-color: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 6px; padding: 8px; font-weight: bold; font-size: 12px;"
        )
        layout.addWidget(self.summary_banner)

        cols = 6 if self.is_admin else 5
        self.table = QTableWidget(0, cols)
        headers = ["기안자명", "초과근무신청 시간외 근무신청 일자 (년·월·일, 시~시)", "근무 시간", "시간당 단가", "수당 액수"]
        if self.is_admin:
            headers.append("삭제")
        self.table.setHorizontalHeaderLabels(headers)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        self.table.setColumnWidth(0, 84)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Fixed)
        self.table.setColumnWidth(2, 80)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Fixed)
        self.table.setColumnWidth(3, 88)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Fixed)
        self.table.setColumnWidth(4, 92)
        if self.is_admin:
            self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.Fixed)
            self.table.setColumnWidth(5, 58)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table, stretch=1)

        btn_row = QHBoxLayout()
        if self.is_admin:
            add_manual_btn = QPushButton("✍ 수동기록 추가")
            add_manual_btn.setMinimumHeight(34)
            add_manual_btn.setStyleSheet(
                "QPushButton { background-color: #EDE9FE; border: 1px solid #C4B5FD; color: #5B21B6; font-weight: bold; padding: 6px 12px; border-radius: 7px; }"
                "QPushButton:hover { background-color: #DDD6FE; }"
            )
            add_manual_btn.clicked.connect(self.open_manual_add)
            btn_row.addWidget(add_manual_btn)

            dedup_btn = QPushButton("🧹 중복된 기록 일괄 제거")
            dedup_btn.setMinimumHeight(34)
            dedup_btn.setStyleSheet(
                "QPushButton { background-color: #FEF3C7; border: 1px solid #FDE68A; color: #B45309; font-weight: bold; padding: 6px 12px; border-radius: 7px; }"
                "QPushButton:hover { background-color: #FDE68A; }"
            )
            dedup_btn.clicked.connect(self.remove_duplicates)
            btn_row.addWidget(dedup_btn)

            clear_btn = QPushButton("🗑 전체 기록 초기화")
            clear_btn.setObjectName("DangerBtn")
            clear_btn.setMinimumHeight(34)
            clear_btn.clicked.connect(self.clear_all_records)
            btn_row.addWidget(clear_btn)

        btn_row.addStretch()
        close_btn = QPushButton("닫기")
        close_btn.setObjectName("PrimaryBtn")
        close_btn.setMinimumWidth(100)
        close_btn.setMinimumHeight(34)
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)

        layout.addLayout(btn_row)
        outer.addWidget(card)

        self.refresh_table()

    def refresh_table(self):
        app_settings = settings.load_settings()
        summary = settings.calculate_summary(app_settings)
        staff_summary = summary.get("staff_summary", {})
        records = app_settings.get("overtime_records", [])
        target = self.filter_combo.currentText()

        filtered = [
            r for r in records
            if target == "전체"
            or r.get("drafter") == target
            or settings.normalize_person_name(r.get("drafter", "")) == settings.normalize_person_name(target)
        ]
        # 최신순 정렬
        filtered.sort(key=lambda x: (x.get("work_date", ""), x.get("created_at", "")), reverse=True)

        self.table.setRowCount(0)
        tot_hours = 0.0
        tot_amount = 0

        for rec in filtered:
            row = self.table.rowCount()
            self.table.insertRow(row)

            drafter = rec.get("drafter", "")
            wdate = rec.get("work_date", "")
            trange = rec.get("time_range", "")
            hrs = float(rec.get("hours", 0.0))

            sinfo = staff_summary.get(drafter) or staff_summary.get(
                settings.resolve_matching_staff_name(drafter, list(staff_summary.keys())), {}
            )
            current_staff_rate = int(sinfo.get("hourly_rate", 0))
            rec_rate = int(rec.get("hourly_rate", 0))
            effective_rate = current_staff_rate if current_staff_rate > 0 else rec_rate
            amt = int(round(hrs * effective_rate)) if effective_rate > 0 else 0

            tot_hours += hrs
            tot_amount += amt

            wdt_disp = settings.format_overtime_work_datetime(wdate, trange, include_prefix=False)
            wdt_full = rec.get("work_datetime_text") or settings.format_overtime_work_datetime(wdate, trange, include_prefix=True)
            vals = [
                drafter,
                wdt_disp,
                f"{hrs:g} 시간",
                f"{effective_rate:,} 원" if effective_rate > 0 else "미입력",
                f"{amt:,} 원" if effective_rate > 0 else "시간 누계 중"
            ]
            for c, val in enumerate(vals):
                item = QTableWidgetItem(val)
                item.setTextAlignment(Qt.AlignCenter)
                if c == 1:
                    item.setToolTip(wdt_full)
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(row, c, item)

            if self.is_admin:
                del_btn = QPushButton("삭제")
                del_btn.setStyleSheet(
                    "QPushButton { background: #FEE2E2; color: #DC2626; border: none; border-radius: 4px; font-size: 10px; padding: 2px 4px; }"
                    "QPushButton:hover { background: #FECACA; }"
                )
                rec_id = rec.get("id", "")
                del_btn.clicked.connect(lambda checked=False, rid=rec_id: self.delete_record(rid))
                self.table.setCellWidget(row, 5, del_btn)

            self.table.setRowHeight(row, 30)

        warn_style = "color: #DC2626;" if summary["is_warning"] else "color: #0F172A;"
        budget_info = (
            f"전체 예산 잔액: {summary['remaining_budget']:,}원 / {summary['usage_percent']}% 소진"
            if summary["annual_budget"] > 0 else
            "단가·예산 추후 세팅 시 수당 자동 합산"
        )
        self.summary_banner.setText(
            f"조회 건수: {len(filtered)}건  |  합산 시간: {tot_hours:g}시간  |  합산 수당: {tot_amount:,}원   "
            f"({budget_info})"
        )
        self.summary_banner.setStyleSheet(
            f"background-color: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 6px; padding: 8px; font-weight: bold; font-size: 12px; {warn_style}"
        )

    def open_manual_add(self):
        from ui.manual_overtime_dialog import ManualOvertimeDialog
        cur_filter = self.filter_combo.currentText()
        preset = "" if cur_filter == "전체" else cur_filter
        dlg = ManualOvertimeDialog(preset_drafter=preset, lock_drafter=False, parent=self)
        if dlg.exec() == QDialog.Accepted and dlg.saved_records:
            self.changed = True
            for rec in dlg.saved_records:
                dname = rec.get("drafter", "")
                if dname and self.filter_combo.findText(dname) < 0:
                    self.filter_combo.addItem(dname)
            self.refresh_table()

    def delete_record(self, rec_id: str):
        app_settings = settings.load_settings()
        records = [r for r in app_settings.get("overtime_records", []) if r.get("id") != rec_id]
        settings.save_settings_dict({"overtime_records": records})
        self.changed = True
        self.refresh_table()

    def remove_duplicates(self):
        removed_count, removed_list = settings.remove_duplicate_overtime_records()
        if removed_count > 0:
            self.changed = True
            self.refresh_table()
            preview = "\n".join(
                f"• {r.get('drafter', '')} | {r.get('work_date', '')} ({r.get('time_range', '')}, {r.get('hours', 0):g}h)"
                for r in removed_list[:8]
            )
            if len(removed_list) > 8:
                preview += f"\n... 외 {len(removed_list) - 8}건"
            QMessageBox.information(
                self, "중복 기록 제거 완료",
                f"중복 입력된 시간외 근무 기록 총 {removed_count}건을 제거했습니다.\n\n{preview}"
            )
        else:
            QMessageBox.information(
                self, "중복 기록 없음",
                "현재 저장된 시간외 근무 누가기록 중 중복된 항목이 없습니다."
            )

    def clear_all_records(self):
        ans = QMessageBox.question(
            self, "전체 삭제 확인",
            "저장된 모든 시간외 근무 누가기록을 초기화하시겠습니까?",
            QMessageBox.Yes | QMessageBox.No
        )
        if ans == QMessageBox.Yes:
            settings.save_settings_dict({"overtime_records": []})
            self.changed = True
            self.refresh_table()

    def export_csv(self):
        path, _ = QFileDialog.getSaveFileName(
            self,
            "시간외 누가기록 CSV 저장",
            f"시간외근무_누가기록_{datetime.now().strftime('%Y%m%d')}.csv",
            "CSV Files (*.csv)"
        )
        if not path:
            return
        try:
            app_settings = settings.load_settings()
            records = app_settings.get("overtime_records", [])
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                writer.writerow([
                    "기안자명",
                    "초과근무신청 시간외 근무신청 일자(년·월·일, 시~시)",
                    "시간외 근무일자",
                    "근무 시간대(시~시)",
                    "근무시간",
                    "1시간단가(원)",
                    "수당액수(원)",
                    "누가기록 내용",
                    "기록일시"
                ])
                for r in records:
                    wdt_disp = settings.format_overtime_work_datetime(
                        r.get("work_date", ""), r.get("time_range", ""), include_prefix=False
                    )
                    wdt_full = r.get("work_datetime_text") or settings.format_overtime_work_datetime(
                        r.get("work_date", ""), r.get("time_range", ""), include_prefix=True
                    )
                    writer.writerow([
                        r.get("drafter", ""),
                        wdt_disp,
                        r.get("work_date", ""),
                        r.get("time_range", ""),
                        r.get("hours", 0),
                        r.get("hourly_rate", 0),
                        r.get("amount", 0),
                        wdt_full,
                        r.get("created_at", "")
                    ])
            QMessageBox.information(self, "저장 완료", f"파일이 저장되었습니다:\n{path}")
        except Exception as e:
            QMessageBox.warning(self, "저장 오류", f"CSV 저장 중 오류가 발생했습니다:\n{e}")
