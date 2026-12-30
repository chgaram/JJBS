from datetime import datetime
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QProgressBar, QFrame, QScrollArea, QMessageBox, QDialog,
    QStackedWidget, QButtonGroup
)
from ui.role_dialog import RoleDialog
from ui.history_dialog import HistoryDialog
from ui.manual_overtime_dialog import ManualOvertimeDialog
from ui.duty_panels import DutyTeacherPanel
import settings


class OvertimeTeacherPanel(QWidget):
    """
    교사 / 교직원용 시간외 Wizet 패널:
    - 본인의 시간외 근무 누적 시간 및 수당 액수 확인 (이름 또는 정규화 이름 기준 자동 매칭)
    - 연간 총액의 2/3 이상 도달 시 빨간색으로 남은 시간외 근무 가능시간 표시
    - 관리자가 선택 발송한 시간외 알림 수신 내역 확인
    """
    def __init__(self, network_manager, parent_container=None, tray_notify_callback=None):
        super().__init__()
        self.network = network_manager
        self.parent_container = parent_container
        self.tray_notify_callback = tray_notify_callback

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 8)
        layout.setSpacing(10)

        top_row = QHBoxLayout()
        self.info_lbl = QLabel(f"<b>{self.network.name}</b> <font color='#475569'>교직원 시간외 현황</font>")
        self.info_lbl.setStyleSheet("font-size: 14px;")
        top_row.addWidget(self.info_lbl)
        top_row.addStretch()

        role_btn = QPushButton("⚙ 설정")
        role_btn.setStyleSheet("font-size: 10px; padding: 3px 8px; border-radius: 5px;")
        role_btn.clicked.connect(self.on_change_profile)
        top_row.addWidget(role_btn)

        layout.addLayout(top_row)

        self.my_card = QFrame()
        self.my_card.setObjectName("MyOvertimeCard")
        c_layout = QVBoxLayout(self.my_card)
        c_layout.setContentsMargins(12, 10, 12, 10)
        c_layout.setSpacing(6)

        c_title = QLabel("⏱ 나의 시간외 근무 누가기록 현황")
        c_title.setStyleSheet("font-weight: bold; font-size: 12px; color: #0F172A;")
        c_layout.addWidget(c_title)

        self.my_stats_lbl = QLabel("")
        self.my_stats_lbl.setWordWrap(True)
        self.my_stats_lbl.setStyleSheet("font-size: 12px; color: #1E293B;")
        c_layout.addWidget(self.my_stats_lbl)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setFixedHeight(15)
        c_layout.addWidget(self.progress_bar)

        self.rem_hours_banner = QLabel("")
        self.rem_hours_banner.setAlignment(Qt.AlignCenter)
        self.rem_hours_banner.setWordWrap(True)
        c_layout.addWidget(self.rem_hours_banner)

        action_row = QHBoxLayout()
        action_row.setSpacing(6)

        my_hist_btn = QPushButton("📋 나의 누가기록 상세")
        my_hist_btn.setMinimumHeight(28)
        my_hist_btn.setStyleSheet("font-size: 11px;")
        my_hist_btn.clicked.connect(self.open_my_history)
        action_row.addWidget(my_hist_btn, stretch=1)

        my_manual_btn = QPushButton("✍ 나의 수동기록")
        my_manual_btn.setToolTip("본인의 시간외 근무 내역을 수동으로 직접 누가기록합니다")
        my_manual_btn.setMinimumHeight(28)
        my_manual_btn.setStyleSheet(
            "QPushButton { background-color: #EDE9FE; border: 1px solid #C4B5FD; color: #5B21B6; font-weight: bold; font-size: 11px; border-radius: 6px; padding: 3px 8px; }"
            "QPushButton:hover { background-color: #DDD6FE; }"
        )
        my_manual_btn.clicked.connect(self.open_my_manual_overtime)
        action_row.addWidget(my_manual_btn)

        c_layout.addLayout(action_row)

        layout.addWidget(self.my_card)

        notif_header = QHBoxLayout()
        n_lbl = QLabel("🔔 관리자로부터 수신된 시간외 알림")
        n_lbl.setObjectName("SectionLabel")
        notif_header.addWidget(n_lbl)
        notif_header.addStretch()

        clear_notif_btn = QPushButton("비우기")
        clear_notif_btn.setStyleSheet("font-size: 10px; padding: 2px 6px;")
        clear_notif_btn.clicked.connect(self.clear_notifications)
        notif_header.addWidget(clear_notif_btn)

        layout.addLayout(notif_header)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFixedHeight(140)
        self.scroll.setStyleSheet("QScrollArea { border: 1px solid #E2E8F0; border-radius: 8px; background: #FFFFFF; }")

        self.notif_container = QWidget()
        self.notif_layout = QVBoxLayout(self.notif_container)
        self.notif_layout.setContentsMargins(6, 6, 6, 6)
        self.notif_layout.setSpacing(4)
        self.scroll.setWidget(self.notif_container)

        layout.addWidget(self.scroll)

        self.network.overtime_sync_received.connect(self.on_sync_received)
        self.network.overtime_alert_received.connect(self.on_alert_received)

        self.refresh_ui()

    def on_change_profile(self):
        dlg = RoleDialog(self)
        if dlg.exec() == QDialog.Accepted:
            settings.restart_program()

    def open_my_history(self):
        app_settings = settings.load_settings()
        known = settings.get_all_known_staff_names(app_settings)
        matched_name = settings.resolve_matching_staff_name(self.network.name, known)
        dlg = HistoryDialog(filter_drafter=matched_name, is_admin=False, parent=self)
        dlg.exec()

    def open_my_manual_overtime(self):
        app_settings = settings.load_settings()
        known = settings.get_all_known_staff_names(app_settings)
        matched_name = settings.resolve_matching_staff_name(self.network.name, known) or self.network.name
        dlg = ManualOvertimeDialog(preset_drafter=matched_name, lock_drafter=True, parent=self)
        if dlg.exec() == QDialog.Accepted and dlg.saved_records:
            self.refresh_ui()

    def clear_notifications(self):
        settings.save_settings_dict({"overtime_notifications": []})
        self.refresh_ui()

    def on_sync_received(self, payload: dict):
        if not payload:
            return
        settings.save_settings_dict({
            "annual_budget": payload.get("annual_budget", 0),
            "default_hourly_rate": payload.get("default_hourly_rate", 0),
            "default_allocated_budget": payload.get("default_allocated_budget", 0),
            "staff_rates": payload.get("staff_rates", {}),
            "staff_allocated_budgets": payload.get("staff_allocated_budgets", {}),
            "overtime_records": payload.get("overtime_records", [])
        })
        self.refresh_ui()

    def on_alert_received(self, msg: dict):
        payload = msg.get("payload")
        if payload:
            settings.save_settings_dict({
                "annual_budget": payload.get("annual_budget", 0),
                "default_hourly_rate": payload.get("default_hourly_rate", 0),
                "default_allocated_budget": payload.get("default_allocated_budget", 0),
                "staff_rates": payload.get("staff_rates", {}),
                "staff_allocated_budgets": payload.get("staff_allocated_budgets", {}),
                "overtime_records": payload.get("overtime_records", [])
            })

        app_settings = settings.load_settings()
        notifs = app_settings.get("overtime_notifications", [])
        item = {
            "title": msg.get("title", "시간외 Wizet 알림"),
            "message": msg.get("message", ""),
            "sender": msg.get("sender_name", "관리자"),
            "timestamp": msg.get("timestamp", datetime.now().strftime("%Y-%m-%d %H:%M")),
            "is_warning": bool(msg.get("is_warning", False))
        }
        notifs.insert(0, item)
        settings.save_settings_dict({"overtime_notifications": notifs[:50]})
        self.refresh_ui()

        # 알림 도착 시 자동으로 시간외 탭으로 전환하여 화면에 표시
        if self.parent_container:
            self.parent_container.switch_tab(1)
            if self.parent_container.frame:
                self.parent_container.frame.show()
                self.parent_container.frame.raise_()
                self.parent_container.frame.activateWindow()

        if self.tray_notify_callback:
            self.tray_notify_callback(item["title"], item["message"], item["is_warning"])

        QMessageBox.information(
            self,
            item["title"],
            f"보낸 사람: {item['sender']} ({item['timestamp']})\n\n{item['message']}"
        )

    def refresh_ui(self):
        app_settings = settings.load_settings()
        summary = settings.calculate_summary(app_settings)
        my_name = self.network.name
        matched_name = settings.resolve_matching_staff_name(my_name, list(summary["staff_summary"].keys()))
        my_info = summary["staff_summary"].get(matched_name, {
            "name": my_name,
            "hourly_rate": summary["default_hourly_rate"],
            "total_hours": 0.0,
            "total_amount": 0,
            "record_count": 0,
            "last_date": "-",
            "remaining_possible_hours": summary["default_remaining_hours"],
            "is_staff_warning": False
        })

        is_warn = bool(my_info.get("is_staff_warning", False) or summary["is_warning"])
        pct = summary["usage_percent"]
        rem_hrs = my_info["remaining_possible_hours"]
        rate = int(my_info.get("hourly_rate", 0))

        if rate > 0:
            amt_line = f"• 나의 누적 수당: <b>{my_info['total_amount']:,}원</b> (단가 {rate:,}원/시간)"
        else:
            amt_line = "• 나의 누적 수당: <b>시간 누계 우선 기록 중</b> (단가 입력 시 자동 계산)"

        last_disp = my_info.get("last_work_datetime") or my_info.get("last_date", "-")
        self.my_stats_lbl.setText(
            f"• 나의 누적 시간: <b>{my_info['total_hours']:g}시간</b> ({my_info['record_count']}건)\n"
            f"{amt_line}\n"
            f"• 최근 시간외 근무 일시: {last_disp}"
        )

        self.progress_bar.setValue(min(100, int(round(pct))))
        if summary["annual_budget"] > 0:
            self.progress_bar.setFormat(f"학교 전체 예산 소진율: {pct}%")
        else:
            self.progress_bar.setFormat(f"시간외 누적 기록 중 (나의 누적: {my_info['total_hours']:g}시간)")

        if is_warn and rem_hrs is not None:
            self.my_card.setStyleSheet(
                "QFrame#MyOvertimeCard { background-color: #FEF2F2; border: 2px solid #EF4444; border-radius: 10px; }"
            )
            self.progress_bar.setStyleSheet(
                "QProgressBar { border: 1px solid #FCA5A5; border-radius: 6px; background: #FEE2E2; text-align: center; font-weight: bold; color: #991B1B; }"
                "QProgressBar::chunk { background-color: #EF4444; border-radius: 5px; }"
            )
            self.rem_hours_banner.setStyleSheet(
                "background-color: #DC2626; color: #FFFFFF; font-weight: bold; font-size: 13px; border-radius: 6px; padding: 6px;"
            )
            self.rem_hours_banner.setText(
                f"🚨 [예산 2/3 이상 소진 경보]\n남은 시간외 근무 가능시간: {rem_hrs}시간"
            )
        else:
            self.my_card.setStyleSheet(
                "QFrame#MyOvertimeCard { background-color: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 10px; }"
            )
            self.progress_bar.setStyleSheet(
                "QProgressBar { border: 1px solid #CBD5E1; border-radius: 6px; background: #E2E8F0; text-align: center; font-weight: bold; color: #0F172A; }"
                "QProgressBar::chunk { background-color: #2563EB; border-radius: 5px; }"
            )
            self.rem_hours_banner.setStyleSheet(
                "background-color: #EFF6FF; color: #1D4ED8; font-weight: bold; font-size: 12px; border: 1px solid #BFDBFE; border-radius: 6px; padding: 6px;"
            )
            if rem_hrs is not None:
                self.rem_hours_banner.setText(
                    f"🟢 남은 시간외 근무 가능시간: {rem_hrs}시간"
                )
            else:
                self.rem_hours_banner.setText(
                    "🟢 시간 누계 기록 중 (단가·예산 세팅 시 가능시간 자동 계산)"
                )

        while self.notif_layout.count():
            item = self.notif_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        notifs = app_settings.get("overtime_notifications", [])
        if not notifs:
            empty = QLabel("수신된 시간외 알림이 없습니다.")
            empty.setStyleSheet("color: #64748B; font-size: 11px; padding: 6px;")
            self.notif_layout.addWidget(empty)
        else:
            for n in notifs:
                btn = QPushButton(f"{'🚨' if n.get('is_warning') else '🔔'} [{n.get('timestamp', '')}] {n.get('title', '')}")
                color = "#DC2626" if n.get("is_warning") else "#1E293B"
                btn.setStyleSheet(
                    f"QPushButton {{ text-align: left; font-size: 11px; color: {color}; background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 5px; padding: 4px 6px; }}"
                    "QPushButton:hover { background: #F1F5F9; }"
                )
                btn.clicked.connect(
                    lambda checked=False, item=n: QMessageBox.information(
                        self, item.get("title", "알림"), item.get("message", "")
                    )
                )
                self.notif_layout.addWidget(btn)

        self.notif_layout.addStretch()


class TeacherWidget(QWidget):
    """
    상단 탭 토글 버튼이 있는 통합 교사 위젯:
    [📋 복무·기안 Wizet]  <--->  [⏱ 시간외 Wizet]
    """
    def __init__(self, network_manager, reload_callback=None, tray_notify_callback=None):
        super().__init__()
        self.network = network_manager
        self.reload_callback = reload_callback
        self.tray_notify_callback = tray_notify_callback
        self.frame = None

        self.setFixedWidth(400)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        tab_bar = QFrame()
        tab_bar.setStyleSheet("QFrame { background-color: #F1F5F9; border-bottom: 1px solid #E2E8F0; }")
        t_layout = QHBoxLayout(tab_bar)
        t_layout.setContentsMargins(8, 5, 8, 5)
        t_layout.setSpacing(6)

        self.tab_group = QButtonGroup(self)
        self.tab_group.setExclusive(True)

        tab_style = """
            QPushButton {
                background-color: transparent;
                border: 1px solid transparent;
                border-radius: 7px;
                padding: 5px 8px;
                font-size: 11px;
                font-weight: bold;
                color: #64748B;
            }
            QPushButton:hover {
                background-color: rgba(255, 255, 255, 0.6);
                color: #0F172A;
            }
            QPushButton:checked {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                color: #2563EB;
            }
        """

        self.duty_tab_btn = QPushButton("📋 복무·기안 Wizet")
        self.duty_tab_btn.setCheckable(True)
        self.duty_tab_btn.setStyleSheet(tab_style)
        self.duty_tab_btn.clicked.connect(lambda: self.switch_tab(0))
        self.tab_group.addButton(self.duty_tab_btn, 0)
        t_layout.addWidget(self.duty_tab_btn)

        self.overtime_tab_btn = QPushButton("⏱ 시간외 Wizet")
        self.overtime_tab_btn.setCheckable(True)
        self.overtime_tab_btn.setStyleSheet(tab_style)
        self.overtime_tab_btn.clicked.connect(lambda: self.switch_tab(1))
        self.tab_group.addButton(self.overtime_tab_btn, 1)
        t_layout.addWidget(self.overtime_tab_btn)

        layout.addWidget(tab_bar)

        self.stack = QStackedWidget()
        self.duty_panel = DutyTeacherPanel(self.network, reload_callback=self.reload_callback)
        self.overtime_panel = OvertimeTeacherPanel(
            self.network,
            parent_container=self,
            tray_notify_callback=self.tray_notify_callback
        )

        self.stack.addWidget(self.duty_panel)
        self.stack.addWidget(self.overtime_panel)
        layout.addWidget(self.stack)

        app_settings = settings.load_settings()
        initial_tab = int(app_settings.get("active_tab", 0))
        self.switch_tab(initial_tab, save=False)

    def set_frame(self, frame):
        self.frame = frame
        self.duty_panel.set_frame(frame)

    def switch_tab(self, index: int, save: bool = True):
        index = 1 if index == 1 else 0
        if index == 0:
            self.duty_tab_btn.setChecked(True)
        else:
            self.overtime_tab_btn.setChecked(True)
            self.overtime_panel.refresh_ui()
        self.stack.setCurrentIndex(index)
        if save:
            settings.save_settings_dict({"active_tab": index})
        if self.frame and self.frame.isVisible():
            self.frame.adjustSize()
