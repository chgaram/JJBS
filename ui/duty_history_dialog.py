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


class DutyHistoryDialog(QDialog):
    """
    교사 및 관리자 본인의 나이스 출장·연가·조퇴·외출 등 복무 누가기록 대장.
    - 지나간 출장·연가 이력도 삭제되지 않고 연간 누가기록으로 누적 조회/CSV 저장 가능
    - 출장 건수·시간 및 연가·복무 건수·시간 합계를 한눈에 확인
    """
    def __init__(self, user_name: str = "", parent=None):
        super().__init__(parent)
        self.user_name = user_name
        self.changed = False

        self.setWindowTitle("나의 출장·연가 복무 누가기록 대장")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Dialog)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setStyleSheet(STYLE_SHEET)
        self.setFixedSize(650, 520)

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
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        top_row = QHBoxLayout()
        title_txt = f"📑 {user_name}님의 출장·연가 복무 누가기록" if user_name else "📑 나의 출장·연가 복무 누가기록"
        header = QLabel(title_txt)
        header.setObjectName("HeaderLabel")
        top_row.addWidget(header)
        top_row.addStretch()

        top_row.addWidget(QLabel("구분:"))
        self.type_combo = QComboBox()
        self.type_combo.addItems(["전체", "출장", "연가·복무"])
        self.type_combo.setMinimumWidth(90)
        self.type_combo.currentIndexChanged.connect(self.refresh_table)
        top_row.addWidget(self.type_combo)

        export_btn = QPushButton("📥 엑셀(CSV) 저장")
        export_btn.clicked.connect(self.export_csv)
        top_row.addWidget(export_btn)

        layout.addLayout(top_row)

        self.summary_banner = QLabel("")
        self.summary_banner.setWordWrap(True)
        self.summary_banner.setStyleSheet(
            "background-color: #EFF6FF; border: 1px solid #BFDBFE; border-radius: 6px; padding: 8px; font-weight: bold; font-size: 11.5px; color: #1E3A8A;"
        )
        layout.addWidget(self.summary_banner)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels([
            "구분",
            "시작 일시",
            "종료 일시",
            "소요 시간",
            "상태",
            "삭제"
        ])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        self.table.setColumnWidth(0, 96)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Fixed)
        self.table.setColumnWidth(3, 74)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Fixed)
        self.table.setColumnWidth(4, 62)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.Fixed)
        self.table.setColumnWidth(5, 52)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table, stretch=1)

        btn_row = QHBoxLayout()
        clear_btn = QPushButton("🗑 누가기록 전체 비우기")
        clear_btn.setObjectName("DangerBtn")
        clear_btn.setMinimumHeight(34)
        clear_btn.clicked.connect(self.clear_all)
        btn_row.addWidget(clear_btn)

        btn_row.addStretch()

        close_btn = QPushButton("닫기")
        close_btn.setObjectName("PrimaryBtn")
        close_btn.setMinimumWidth(96)
        close_btn.setMinimumHeight(34)
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)

        layout.addLayout(btn_row)
        outer.addWidget(card)

        self.refresh_table()

    def refresh_table(self):
        summary = settings.get_duty_history_summary()
        records = summary["records"]
        filter_idx = self.type_combo.currentIndex()

        if filter_idx == 1:
            filtered = [r for r in records if r.get("type") == "trip"]
        elif filter_idx == 2:
            filtered = [r for r in records if r.get("type") != "trip"]
        else:
            filtered = list(records)

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
        self.table.setRowCount(0)

        for rec in filtered:
            row = self.table.rowCount()
            self.table.insertRow(row)

            dtype = rec.get("type", "leave")
            icon = "💼" if dtype == "trip" else "🌸"
            lbl = rec.get("label") or ("출장" if dtype == "trip" else "연가")
            st = rec.get("start", "")
            ed = rec.get("end", "")
            hrs = float(rec.get("hours", 0.0) or 0.0)
            if hrs <= 0 and st and ed:
                hrs = settings.calculate_duty_hours(st, ed)

            if st <= now_str < ed:
                state_txt = "진행중"
            elif st > now_str:
                state_txt = "예정"
            else:
                state_txt = "완료"

            vals = [
                f"{icon} {lbl}",
                st,
                ed,
                f"{hrs:g} 시간",
                state_txt
            ]
            for c, val in enumerate(vals):
                item = QTableWidgetItem(val)
                item.setTextAlignment(Qt.AlignCenter)
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                if c == 4:
                    if state_txt == "진행중":
                        item.setForeground(QColor("#16A34A"))
                    elif state_txt == "예정":
                        item.setForeground(QColor("#2563EB"))
                    else:
                        item.setForeground(QColor("#64748B"))
                self.table.setItem(row, c, item)

            del_btn = QPushButton("삭제")
            del_btn.setStyleSheet(
                "QPushButton { background: #FEE2E2; color: #DC2626; border: none; border-radius: 4px; font-size: 10px; padding: 2px 4px; }"
                "QPushButton:hover { background: #FECACA; }"
            )
            rid = rec.get("id", "")
            del_btn.clicked.connect(lambda checked=False, rec_id=rid: self.delete_one(rec_id))
            self.table.setCellWidget(row, 5, del_btn)
            self.table.setRowHeight(row, 30)

        self.summary_banner.setText(
            f"💼 출장 누적: {summary['trip_count']}건 ({summary['trip_hours']:g}시간)   |   "
            f"🌸 연가·복무 누적: {summary['leave_count']}건 ({summary['leave_hours']:g}시간)   |   "
            f"전체: {summary['total_count']}건 ({summary['total_hours']:g}시간)"
        )

    def delete_one(self, rec_id: str):
        if settings.remove_duty_history_record(rec_id):
            self.changed = True
            self.refresh_table()

    def clear_all(self):
        ans = QMessageBox.question(
            self,
            "전체 삭제 확인",
            "저장된 나의 출장·연가 복무 누가기록을 모두 삭제하시겠습니까?\n(현재 적용 중인 예정 스케줄은 별도 유지됩니다.)",
            QMessageBox.Yes | QMessageBox.No
        )
        if ans == QMessageBox.Yes:
            settings.clear_duty_history()
            self.changed = True
            self.refresh_table()

    def export_csv(self):
        path, _ = QFileDialog.getSaveFileName(
            self,
            "복무 누가기록 CSV 저장",
            f"복무_출장연가_누가기록_{datetime.now().strftime('%Y%m%d')}.csv",
            "CSV Files (*.csv)"
        )
        if not path:
            return
        try:
            summary = settings.get_duty_history_summary()
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                writer.writerow(["성명", "유형", "구분", "시작일시", "종료일시", "소요시간(h)", "기록일시"])
                for r in summary["records"]:
                    writer.writerow([
                        self.user_name,
                        "출장" if r.get("type") == "trip" else "연가/복무",
                        r.get("label", ""),
                        r.get("start", ""),
                        r.get("end", ""),
                        r.get("hours", 0),
                        r.get("created_at", "")
                    ])
            QMessageBox.information(self, "저장 완료", f"복무 누가기록이 저장되었습니다:\n{path}")
        except Exception as e:
            QMessageBox.warning(self, "저장 오류", f"CSV 저장 중 오류가 발생했습니다:\n{e}")
