import os
import re
import sys
import time
import math
import ctypes
from ctypes import wintypes
import threading
import webbrowser
from collections import deque
from datetime import datetime
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QProgressBar, QFrame, QScrollArea, QMessageBox, QCheckBox,
    QApplication, QDialog, QInputDialog, QStackedWidget, QButtonGroup
)
from ui.settings_dialog import SettingsDialog
from ui.extract_dialog import ExtractConfirmDialog
from ui.history_dialog import HistoryDialog
from ui.manual_overtime_dialog import ManualOvertimeDialog
from ui.duty_panels import DutyAdminPanel
from ui.window_frame import ConfirmDialog
import settings
import neis_extractor
import window_layout


class OvertimeAdminPanel(QWidget):
    """
    시간외 Wizet 관리자 패널:
    1) 마우스로 나이스 화면의 행(또는 컬럼)을 클릭하거나 Ctrl+C 복사 시 자동 인식·누가기록 (드래그 캡처 제거)
    2) Wizet 미등록 직원도 이름 기준으로 자동 누가기록 (나중에 Wizet 접속 시 자동 온라인 매칭)
    3) 단가·배정액 미입력 시에도 시간 누계를 먼저 기록하고 추후 세팅 시 자동 계산
    4) 무조건 전송하지 않고 관리자가 체크박스/버튼으로 선택해서 전송
    """
    row_click_extracted = Signal(dict)

    def __init__(self, network_manager, parent_container=None):
        super().__init__()
        self.network = network_manager
        self.parent_container = parent_container
        self.last_clipboard_sig = ""
        self.last_clipboard_time = 0.0
        self._last_saved_sig = ""
        self._last_saved_time = 0.0
        self.selected_staff_checks = {}  # {name: QCheckBox}

        # 마우스 행 클릭 감지 상태 변수
        self._was_lbutton_down = False
        self._press_time = 0.0
        self._press_pos = (0, 0)
        self._last_click_trigger_time = 0.0
        self._last_click_trigger_pos = (-9999, -9999)
        self._press_band_path = ""
        self._click_extract_busy = False
        self._click_queue = deque(maxlen=20)
        self._click_queue_lock = threading.Lock()
        self._pending_dt = None       # 컬럼 개별 클릭 시 1단계로 인식된 날짜/시간 정보
        self._pending_drafter = ""    # 컬럼 개별 클릭 시 1단계로 인식된 기안자명
        self._pending_ts = 0.0

        if sys.platform == "win32":
            try:
                ctypes.windll.user32.GetAsyncKeyState(0x01)
            except Exception:
                pass
            # 상주형 WinRT OCR 워커를 백그라운드에서 미리 예열 (첫 클릭부터 지연 없이 즉시 인식)
            neis_extractor.warmup_ocr_worker()

        self.row_click_extracted.connect(self._on_row_click_extracted)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 8)
        layout.setSpacing(8)

        # 1. 상단 바로가기 & 예산·단가 세팅 바
        top_row = QHBoxLayout()
        role_badge = "교장(관리자)" if self.network.role == "principal" else "교감(관리자)"
        self.profile_lbl = QLabel(f"<b>{self.network.name}</b> <font color='#2563EB'>{role_badge}</font>")
        self.profile_lbl.setStyleSheet("font-size: 13px;")
        top_row.addWidget(self.profile_lbl)
        top_row.addStretch()

        neis_btn = QPushButton("🌐 4세대 나이스")
        neis_btn.setToolTip("보안 4세대 나이스 시스템(https://jbe.neis.go.kr/jsp/main.jsp) 열기")
        neis_btn.setStyleSheet(
            "QPushButton { background-color: #EFF6FF; border: 1px solid #BFDBFE; color: #1D4ED8; font-size: 10px; padding: 3px 7px; border-radius: 5px; }"
            "QPushButton:hover { background-color: #DBEAFE; }"
        )
        neis_btn.clicked.connect(self.open_neis_website)
        top_row.addWidget(neis_btn)

        settings_btn = QPushButton("⚙ 예산·단가 세팅")
        settings_btn.setToolTip("연간 시간외 수당 총액 및 개인별 1시간 단가 초기 세팅")
        settings_btn.setStyleSheet(
            "QPushButton { background-color: #F1F5F9; border: 1px solid #CBD5E1; color: #0F172A; font-size: 10px; padding: 3px 7px; border-radius: 5px; }"
            "QPushButton:hover { background-color: #E2E8F0; }"
        )
        settings_btn.clicked.connect(self.open_settings_dialog)
        top_row.addWidget(settings_btn)

        layout.addLayout(top_row)

        # 2. 연간 시간외 수당 예산 및 2/3 경보 요약 카드
        self.budget_card = QFrame()
        self.budget_card.setObjectName("BudgetCard")
        b_layout = QVBoxLayout(self.budget_card)
        b_layout.setContentsMargins(10, 8, 10, 8)
        b_layout.setSpacing(5)

        self.budget_detail_lbl = QLabel("")
        self.budget_detail_lbl.setWordWrap(True)
        self.budget_detail_lbl.setStyleSheet("font-size: 11px; color: #334155;")
        b_layout.addWidget(self.budget_detail_lbl)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setFixedHeight(15)
        b_layout.addWidget(self.progress_bar)

        self.remaining_hours_lbl = QLabel("")
        self.remaining_hours_lbl.setWordWrap(True)
        self.remaining_hours_lbl.setAlignment(Qt.AlignCenter)
        b_layout.addWidget(self.remaining_hours_lbl)

        layout.addWidget(self.budget_card)

        # 3. 4세대 나이스 마우스 행 클릭 & Ctrl+C 자동입력 컨트롤 박스
        extract_box = QFrame()
        extract_box.setStyleSheet(
            "QFrame { background-color: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; }"
        )
        e_layout = QVBoxLayout(extract_box)
        e_layout.setContentsMargins(8, 6, 8, 6)
        e_layout.setSpacing(5)

        e_lbl = QLabel("🖱 나이스 초과근무 행 클릭 & 복사(Ctrl+C) 자동입력")
        e_lbl.setStyleSheet("font-weight: bold; font-size: 11px; color: #1E293B; border: none;")
        e_layout.addWidget(e_lbl)

        e_btns_row1 = QHBoxLayout()
        e_btns_row1.setSpacing(5)

        self.mouse_click_btn = QPushButton("🟢 🖱 마우스 행 클릭 자동입력: ON")
        self.mouse_click_btn.setCheckable(True)
        self.mouse_click_btn.setChecked(True)
        self.mouse_click_btn.setMinimumHeight(28)
        self.mouse_click_btn.toggled.connect(self.on_toggle_mouse_click_mode)
        self._update_mouse_btn_style(True)
        e_btns_row1.addWidget(self.mouse_click_btn, stretch=1)

        manual_btn = QPushButton("✍ 사용자별 수동기록")
        manual_btn.setToolTip("사용자(교직원)를 선택하거나 직접 입력하여 시간외 근무를 수동으로 누가기록합니다")
        manual_btn.setMinimumHeight(28)
        manual_btn.setStyleSheet(
            "QPushButton { background-color: #EDE9FE; border: 1px solid #C4B5FD; color: #5B21B6; font-weight: bold; font-size: 10px; padding: 3px 8px; border-radius: 6px; }"
            "QPushButton:hover { background-color: #DDD6FE; }"
        )
        manual_btn.clicked.connect(lambda: self.open_manual_overtime_dialog(""))
        e_btns_row1.addWidget(manual_btn)

        e_layout.addLayout(e_btns_row1)

        e_btns_row2 = QHBoxLayout()
        e_btns_row2.setSpacing(5)

        clip_extract_btn = QPushButton("📋 클립보드 인식창")
        clip_extract_btn.setMinimumHeight(26)
        clip_extract_btn.setStyleSheet("font-size: 10px; padding: 2px 6px;")
        clip_extract_btn.clicked.connect(self.open_extract_dialog_from_clipboard)
        e_btns_row2.addWidget(clip_extract_btn)

        history_btn = QPushButton("📑 누가기록 대장")
        history_btn.setMinimumHeight(26)
        history_btn.setStyleSheet("font-size: 10px; padding: 2px 6px;")
        history_btn.clicked.connect(lambda: self.open_history_dialog("전체"))
        e_btns_row2.addWidget(history_btn)

        dedup_btn = QPushButton("🧹 중복제거")
        dedup_btn.setToolTip("이미 저장된 누가기록 중 동일한(기안자+신청일자+신청시간대) 중복 항목을 일괄 제거합니다")
        dedup_btn.setMinimumHeight(26)
        dedup_btn.setStyleSheet(
            "QPushButton { background-color: #FEF3C7; border: 1px solid #FDE68A; color: #B45309; font-weight: bold; font-size: 10px; padding: 2px 6px; border-radius: 5px; }"
            "QPushButton:hover { background-color: #FDE68A; }"
        )
        dedup_btn.clicked.connect(self.remove_duplicate_records)
        e_btns_row2.addWidget(dedup_btn)

        e_layout.addLayout(e_btns_row2)

        self.instant_save_check = QCheckBox("인식 시 확인창 없이 즉시 시간 누가기록 (중복 입력 시 자동 경고)")
        self.instant_save_check.setChecked(True)
        self.instant_save_check.setStyleSheet("font-size: 10px; color: #1E40AF; font-weight: bold; border: none;")
        e_layout.addWidget(self.instant_save_check)

        self.auto_clip_check = QCheckBox("나이스에서 행 드래그 후 Ctrl+C 복사 시에도 자동 인식·입력")
        self.auto_clip_check.setChecked(True)
        self.auto_clip_check.setStyleSheet("font-size: 10px; color: #475569; border: none;")
        e_layout.addWidget(self.auto_clip_check)

        self.click_status_lbl = QLabel(
            "💡 나이스 행의 링크 없는 영역(기안자·기안일자·완결 등) 또는 제목을 클릭하거나 Ctrl+C를 누르면 즉시 누가됩니다."
        )
        self.click_status_lbl.setWordWrap(True)
        self.click_status_lbl.setStyleSheet(
            "background-color: #EFF6FF; color: #1D4ED8; font-size: 10px; border: 1px solid #BFDBFE; border-radius: 5px; padding: 4px 6px;"
        )
        e_layout.addWidget(self.click_status_lbl)

        layout.addWidget(extract_box)

        # 4. 기안자명별 시간외 누적 현황 및 선택 전송/삭제 컨트롤 바
        list_header_row = QHBoxLayout()
        list_header_row.setSpacing(4)

        self.select_all_check = QCheckBox("전체")
        self.select_all_check.setStyleSheet("font-size: 10px; font-weight: bold; color: #334155;")
        self.select_all_check.toggled.connect(self.on_toggle_select_all)
        list_header_row.addWidget(self.select_all_check)

        list_header_row.addStretch()

        del_sel_btn = QPushButton("🗑 대상자 삭제")
        del_sel_btn.setToolTip("체크한 초과근무 대상자와 해당 누가기록을 삭제합니다 (사용자 변경/전보 시 활용)")
        del_sel_btn.setStyleSheet(
            "QPushButton { background-color: #FEE2E2; border: 1px solid #FCA5A5; color: #B91C1C; font-size: 10px; padding: 3px 7px; border-radius: 5px; font-weight: bold; }"
            "QPushButton:hover { background-color: #FECACA; }"
        )
        del_sel_btn.clicked.connect(self.delete_checked_staff)
        list_header_row.addWidget(del_sel_btn)

        send_sel_btn = QPushButton("📨 선택 전송")
        send_sel_btn.setStyleSheet(
            "QPushButton { background-color: #DBEAFE; border: 1px solid #93C5FD; color: #1E40AF; font-size: 10px; padding: 3px 7px; border-radius: 5px; font-weight: bold; }"
            "QPushButton:hover { background-color: #BFDBFE; }"
        )
        send_sel_btn.clicked.connect(self.send_to_checked_staff)
        list_header_row.addWidget(send_sel_btn)

        notify_all_btn = QPushButton("📢 전체 공지")
        notify_all_btn.setStyleSheet(
            "QPushButton { background-color: #FEF3C7; border: 1px solid #FDE68A; color: #B45309; font-size: 10px; padding: 3px 7px; border-radius: 5px; font-weight: bold; }"
            "QPushButton:hover { background-color: #FDE68A; }"
        )
        notify_all_btn.clicked.connect(self.notify_all_staff)
        list_header_row.addWidget(notify_all_btn)

        layout.addLayout(list_header_row)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setMinimumHeight(200)
        self.scroll.setStyleSheet("QScrollArea { border: 1px solid #E2E8F0; border-radius: 8px; background: #FFFFFF; }")

        self.staff_container = QWidget()
        self.staff_layout = QVBoxLayout(self.staff_container)
        self.staff_layout.setContentsMargins(5, 5, 5, 5)
        self.staff_layout.setSpacing(4)
        self.scroll.setWidget(self.staff_container)

        layout.addWidget(self.scroll)

        clipboard = QApplication.clipboard()
        if clipboard:
            try:
                mime = clipboard.mimeData()
                init_html = mime.html() if (mime and mime.hasHtml()) else ""
                init_txt = (clipboard.text() or "").strip()
                self.last_clipboard_sig = f"{len(init_html)}:{init_txt}"
                self.last_clipboard_time = time.time()
            except Exception:
                pass
            clipboard.dataChanged.connect(self.on_clipboard_changed)

        self.network.peers_updated.connect(self.on_peers_updated)
        self.network.overtime_sync_received.connect(self.on_sync_received)

        # 글로벌 마우스 클릭 감지 타이머 (15ms 주기 - 마우스 버튼을 누르는 순간 즉시 행 캡처하여 팝업창 간섭 완벽 차단)
        self.mouse_poll_timer = QTimer(self)
        self.mouse_poll_timer.setInterval(15)
        self.mouse_poll_timer.timeout.connect(self._poll_mouse_click)
        self.mouse_poll_timer.start()

        self.refresh_dashboard()

    def _update_mouse_btn_style(self, active: bool):
        if active:
            self.mouse_click_btn.setText("🟢 🖱 마우스 행 클릭 자동입력: ON")
            self.mouse_click_btn.setStyleSheet(
                "QPushButton { background-color: #DCFCE7; border: 1px solid #86EFAC; color: #166534; font-weight: bold; font-size: 10px; padding: 3px 6px; border-radius: 6px; }"
                "QPushButton:hover { background-color: #BBF7D0; }"
            )
        else:
            self.mouse_click_btn.setText("⚪ 🖱 마우스 행 클릭 자동입력: OFF")
            self.mouse_click_btn.setStyleSheet(
                "QPushButton { background-color: #F1F5F9; border: 1px solid #CBD5E1; color: #64748B; font-weight: bold; font-size: 10px; padding: 3px 6px; border-radius: 6px; }"
                "QPushButton:hover { background-color: #E2E8F0; }"
            )

    def on_toggle_mouse_click_mode(self, checked: bool):
        self._update_mouse_btn_style(checked)
        self._pending_dt = None
        self._pending_drafter = ""
        if checked:
            self.set_click_status(
                "💡 [클릭 자동입력 ON] 나이스 행의 링크 없는 부분(기안자·기안일자·완결 등)이나 제목을 클릭하면 자동 입력됩니다.",
                "#EFF6FF", "#1D4ED8", "#BFDBFE"
            )
        else:
            self.set_click_status(
                "⏸ 마우스 클릭 자동입력이 일시 중지되었습니다. (Ctrl+C 복사 감지 및 수동 입력은 계속 작동)",
                "#F1F5F9", "#64748B", "#CBD5E1"
            )

    def set_click_status(self, text: str, bg: str, fg: str, border: str):
        self.click_status_lbl.setText(text)
        self.click_status_lbl.setStyleSheet(
            f"background-color: {bg}; color: {fg}; font-size: 10px; font-weight: bold; border: 1px solid {border}; border-radius: 5px; padding: 4px 6px;"
        )

    def _is_point_inside_own_windows(self, phys_x: int, phys_y: int) -> bool:
        """클릭한 좌표가 Wizet 위젯 자체 창이나 다이얼로그 내부인지 확인"""
        try:
            from PySide6.QtGui import QCursor
            qpos = QCursor.pos()
            for w in QApplication.topLevelWidgets():
                if w.isVisible() and w.frameGeometry().contains(qpos):
                    return True
        except Exception:
            pass
        return False

    def _cleanup_press_band(self):
        if self._press_band_path and os.path.exists(self._press_band_path):
            try:
                os.remove(self._press_band_path)
            except Exception:
                pass
        self._press_band_path = ""

    def _poll_mouse_click(self):
        if sys.platform != "win32":
            return
        if not self.isVisible() or not self.mouse_click_btn.isChecked():
            self._was_lbutton_down = False
            self._cleanup_press_band()
            return
        if QApplication.activeModalWidget() is not None:
            self._was_lbutton_down = False
            self._cleanup_press_band()
            return

        state = ctypes.windll.user32.GetAsyncKeyState(0x01)
        is_down = (state & 0x8000) != 0

        pt = wintypes.POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))

        clicked = False
        if is_down and not self._was_lbutton_down:
            self._was_lbutton_down = True
            self._press_time = time.time()
            self._press_pos = (pt.x, pt.y)
            self._cleanup_press_band()
            # 동일 지점(10px 이내) 0.45초 이내의 실수 더블클릭만 차단 (바로 아래 인접 행 연속 클릭은 즉시 허용!)
            now_t = time.time()
            if (
                (now_t - self._last_click_trigger_time) < 0.45
                and abs(pt.x - self._last_click_trigger_pos[0]) <= 10
                and abs(pt.y - self._last_click_trigger_pos[1]) <= 10
            ):
                return
            # 마우스 버튼을 누르는 순간(LButtonDown) 즉시 행 캡처 -> 링크를 클릭해 새 팝업창이 뜨기 전에 원본 행을 100% 확보!
            if not self._is_point_inside_own_windows(pt.x, pt.y):
                win_info = neis_extractor.get_window_info_at_point(pt.x, pt.y)
                if neis_extractor.is_neis_browser_window(win_info):
                    self._press_band_path = neis_extractor.capture_row_band_at_cursor(
                        own_widgets=QApplication.topLevelWidgets(),
                        clip_rect=win_info.get("rect"),
                        phys_x=pt.x
                    )
        elif not is_down and self._was_lbutton_down:
            self._was_lbutton_down = False
            elapsed = time.time() - self._press_time
            dist = math.hypot(pt.x - self._press_pos[0], pt.y - self._press_pos[1])
            if elapsed <= 1.2 and dist <= 35:
                clicked = True
            else:
                self._cleanup_press_band()

        if clicked and not self._is_point_inside_own_windows(pt.x, pt.y):
            win_info = neis_extractor.get_window_info_at_point(pt.x, pt.y)
            if not neis_extractor.is_neis_browser_window(win_info):
                self._cleanup_press_band()
                return
            now_t = time.time()
            if (
                (now_t - self._last_click_trigger_time) < 0.45
                and abs(pt.x - self._last_click_trigger_pos[0]) <= 10
                and abs(pt.y - self._last_click_trigger_pos[1]) <= 10
            ):
                self._cleanup_press_band()
                return
            self._last_click_trigger_time = now_t
            self._last_click_trigger_pos = (pt.x, pt.y)

            band_path = self._press_band_path
            self._press_band_path = ""
            if not band_path or not os.path.exists(band_path):
                band_path = neis_extractor.capture_row_band_at_cursor(
                    own_widgets=QApplication.topLevelWidgets(),
                    clip_rect=win_info.get("rect"),
                    phys_x=pt.x
                )
            self._start_row_click_extraction(pt.x, pt.y, band_path)
        elif clicked:
            self._cleanup_press_band()

    def _start_row_click_extraction(self, screen_x: int, screen_y: int, band_path: str = ""):
        # 여러 행을 빠르게 연속 클릭해도 누락되지 않도록 FIFO 대기열에 순서대로 적재
        with self._click_queue_lock:
            if len(self._click_queue) >= self._click_queue.maxlen:
                dropped = self._click_queue.popleft()
                if dropped[2] and os.path.exists(dropped[2]):
                    try:
                        os.remove(dropped[2])
                    except Exception:
                        pass
            self._click_queue.append((screen_x, screen_y, band_path, time.time()))
            pending_count = len(self._click_queue)
            if self._click_extract_busy:
                self.set_click_status(
                    f"⏳ 여러 건 연속 클릭 인식 중... (대기 {pending_count}건 — 누락 없이 순차 입력됩니다)",
                    "#EFF6FF", "#1D4ED8", "#BFDBFE"
                )
                return
            self._click_extract_busy = True

        def worker():
            try:
                while True:
                    with self._click_queue_lock:
                        if not self._click_queue:
                            self._click_extract_busy = False
                            return
                        sx, sy, bpath, click_ts = self._click_queue.popleft()
                        has_more = len(self._click_queue) > 0

                    try:
                        app_settings = settings.load_settings()
                        known_names = settings.get_all_known_staff_names(app_settings)
                        deduct = bool(app_settings.get("deduct_one_hour", False))
                        # 대기열에 다음 클릭이 이미 쌓였거나 0.45초 이상 지난 클릭은 느린 UIA를 생략하고
                        # 클릭 순간 확보한 스냅샷 OCR(~80ms)만 사용하여 지연·오동작을 원천 차단!
                        allow_uia = (not has_more) and ((time.time() - click_ts) <= 0.45)
                        res = neis_extractor.extract_row_at_screen_point(
                            sx, sy,
                            known_names=known_names,
                            deduct_one_hour=deduct,
                            pre_captured_band_path=bpath,
                            allow_uia=allow_uia
                        )
                        self.row_click_extracted.emit(res)
                    except Exception as e:
                        settings.write_debug_log(f"row_click worker error: {e}")
                        if bpath and os.path.exists(bpath):
                            try:
                                os.remove(bpath)
                            except Exception:
                                pass
                        self.row_click_extracted.emit({})
            finally:
                with self._click_queue_lock:
                    self._click_extract_busy = False

        threading.Thread(target=worker, daemon=True).start()

    def _on_row_click_extracted(self, res: dict):
        if not res:
            return

        now = time.time()
        # 20초 이상 지난 부분 클릭 상태는 자동 초기화
        if now - self._pending_ts > 20.0:
            self._pending_dt = None
            self._pending_drafter = ""

        parsed_items = res.get("parsed_items") or []
        partial_dt = res.get("partial_dt")
        partial_drafter = res.get("partial_drafter", "")
        if partial_drafter and settings.is_invalid_dummy_staff_name(partial_drafter):
            partial_drafter = ""
        raw_text = res.get("raw_text", "")
        rows_meta = res.get("rows_meta") or []

        # 1) 행 클릭 한 번으로 기안자명 + 신청일자·시간(또는 초과근무 기결취소)이 인식된 경우
        valid_items = [
            p for p in parsed_items
            if p.get("drafter")
            and not settings.is_invalid_dummy_staff_name(p.get("drafter", ""))
            and p.get("work_date")
            and (p.get("hours", 0) > 0 or p.get("is_cancel"))
        ]
        if valid_items:
            self._pending_dt = None
            self._pending_drafter = ""
            self._handle_extracted_items(raw_text, valid_items, rows_meta, source_label="클릭 자동입력")
            return

        # 2) 컬럼 순차 클릭 조합: 이전에 날짜/시간 컬럼을 클릭했고 이번에 기안자명 컬럼을 클릭한 경우
        if self._pending_dt and partial_drafter:
            combined = dict(self._pending_dt)
            combined["drafter"] = partial_drafter
            self._pending_dt = None
            self._pending_drafter = ""
            self._handle_extracted_items(raw_text, [combined], rows_meta, source_label="컬럼 클릭 조합 입력")
            return

        # 3) 컬럼 순차 클릭 조합: 이전에 기안자명 컬럼을 클릭했고 이번에 날짜/시간 컬럼을 클릭한 경우
        if self._pending_drafter and partial_dt:
            combined = dict(partial_dt)
            combined["drafter"] = self._pending_drafter
            self._pending_dt = None
            self._pending_drafter = ""
            self._handle_extracted_items(raw_text, [combined], rows_meta, source_label="컬럼 클릭 조합 입력")
            return

        # 4) 이번에 날짜/시간 컬럼만 인식된 경우 -> 대기 후 기안자 클릭 유도
        if partial_dt and partial_dt.get("work_date"):
            self._pending_dt = partial_dt
            self._pending_ts = now
            self.set_click_status(
                f"📌 [1/2단계] 신청일시({partial_dt['work_date']} {partial_dt['time_range']}, {partial_dt['hours']:g}h) 인식됨!\n"
                f"👉 이어서 해당 행의 [기안자 성명] 컬럼을 클릭하면 자동 입력됩니다.",
                "#FEF3C7", "#B45309", "#FDE68A"
            )
            return

        # 5) 이번에 기안자명만 인식된 경우 (초과근무 화면에서 이름을 먼저 클릭한 경우)
        if partial_drafter and ("초과" in raw_text or "시간외" in raw_text or self._pending_dt is not None):
            self._pending_drafter = partial_drafter
            self._pending_ts = now
            self.set_click_status(
                f"📌 [1/2단계] 기안자 [{partial_drafter}] 인식됨!\n"
                f"👉 이어서 [초과근무 신청일자·시간] 컬럼을 클릭하면 자동 입력됩니다.",
                "#FEF3C7", "#B45309", "#FDE68A"
            )

    def _handle_extracted_items(self, raw_text: str, items: list, rows_meta: list = None, source_label: str = "자동입력"):
        if not items:
            return

        try:
            if self.instant_save_check.isChecked():
                now = time.time()
                item_sig = "|".join(
                    f"{'C' if d.get('is_cancel') else 'A'}:{settings.normalize_person_name(d.get('drafter', ''))}:{settings.normalize_work_date(d.get('work_date', ''))}:{settings.normalize_time_range(d.get('time_range', ''))[0]}"
                    for d in items
                )
                # 동일 (유형 + 날짜 + 시간) 연속 호출(더블클릭 등) 즉시 차단
                if item_sig == self._last_saved_sig and (now - self._last_saved_time) < 2.0:
                    d0 = items[0]
                    if d0.get("is_cancel"):
                        self.set_click_status(
                            f"ℹ️ [기결취소 처리됨] {d0.get('drafter', '')} | {d0.get('work_date', '')} ({d0.get('time_range', '')}) — 이미 취소 반영되었습니다.",
                            "#F1F5F9", "#475569", "#CBD5E1"
                        )
                    else:
                        self.set_click_status(
                            f"🚫 [중복 입력 방지] {d0.get('drafter', '')} | {d0.get('work_date', '')} ({d0.get('time_range', '')}) — 동일한 날짜와 시간은 중복 입력되지 않습니다.",
                            "#FEF3C7", "#B45309", "#FDE68A"
                        )
                    return
                self._last_saved_sig = item_sig
                self._last_saved_time = now

                cancel_items = [d for d in items if d.get("is_cancel")]
                add_items = [d for d in items if not d.get("is_cancel")]

                status_messages = []

                # 1) '초과근무 기결취소' 처리 -> 기존 누가기록에서 삭제하고 합계 시간에서 차감
                if cancel_items:
                    removed, not_found = settings.cancel_overtime_items_in_settings(cancel_items)
                    if removed:
                        self.refresh_dashboard()
                        summary = settings.calculate_summary()
                        r0 = removed[0]
                        sub_hrs = round(sum(float(r.get("hours", 0.0) or 0.0) for r in removed), 2)
                        sinfo = summary.get("staff_summary", {}).get(r0["drafter"], {})
                        rem_tot = sinfo.get("total_hours", 0.0)
                        extra = f" 외 {len(removed) - 1}건" if len(removed) > 1 else ""
                        status_messages.append((
                            f"🗑️ [초과근무 기결취소 반영] {r0['drafter']} | {r0['work_date']} "
                            f"({r0.get('time_range', '')}, -{sub_hrs:g}시간){extra} 누가기록 삭제 및 합계 차감! (현재 누적: {rem_tot:g}h)",
                            "#FEE2E2", "#B91C1C", "#FCA5A5"
                        ))
                    elif not_found:
                        nf0 = not_found[0]
                        status_messages.append((
                            f"ℹ️ [기결취소 확인] {nf0['drafter']} | {nf0['work_date']} ({nf0.get('time_range', '-')}) — 삭제할 기존 누가기록이 없습니다.",
                            "#FEF3C7", "#B45309", "#FDE68A"
                        ))

                # 2) 일반 초과근무 추가 처리
                if add_items:
                    saved, duplicates = settings.save_overtime_items_to_settings(add_items, skip_duplicates=True)
                    if saved:
                        self.refresh_dashboard()
                        summary = settings.calculate_summary()
                        first = saved[0]
                        sinfo = summary.get("staff_summary", {}).get(first["drafter"], {})
                        tot_hrs = sinfo.get("total_hours", first["hours"])
                        extra = f" 외 {len(saved) - 1}건" if len(saved) > 1 else ""
                        wdt_disp = settings.format_overtime_work_datetime(first["work_date"], first["time_range"], include_prefix=False)
                        if first.get("same_date_added"):
                            status_messages.append((
                                f"✅ [동일 날짜·다른 시간 합산] {first['drafter']} | 초과근무신청 일시: {wdt_disp} "
                                f"(+{first['hours']:g}시간){extra} 합산 완료! (총 누적: {tot_hrs:g}h)",
                                "#DCFCE7", "#166534", "#86EFAC"
                            ))
                        else:
                            status_messages.append((
                                f"✅ [{source_label} 완료] {first['drafter']} | 초과근무신청 일시: {wdt_disp} "
                                f"(+{first['hours']:g}시간){extra} 누가기록 됨! (총 누적: {tot_hrs:g}h)",
                                "#DCFCE7", "#166534", "#86EFAC"
                            ))
                    elif duplicates:
                        d0 = duplicates[0]
                        status_messages.append((
                            f"🚫 [중복 입력 방지] {d0['drafter']} | {d0['work_date']} ({d0['time_range']}) — 동일한 날짜와 시간이 이미 기록되어 입력되지 않았습니다.",
                            "#FEF3C7", "#B45309", "#FDE68A"
                        ))

                if status_messages:
                    msg_txt, bg, fg, bd = status_messages[0]
                    if len(status_messages) > 1:
                        msg_txt = "\n".join(m[0] for m in status_messages)
                    self.set_click_status(msg_txt, bg, fg, bd)
            else:
                self.show_extract_confirm_dialog(raw_text, items, rows_meta)
        except Exception as e:
            settings.write_debug_log(f"_handle_extracted_items error: {e}")
            self.set_click_status(
                f"⚠️ 자동입력 처리 중 오류: {e}",
                "#FEF2F2", "#DC2626", "#FCA5A5"
            )

    def remove_duplicate_records(self):
        removed_count, removed_list = settings.remove_duplicate_overtime_records()
        if removed_count > 0:
            self.refresh_dashboard()
            preview = "\n".join(
                f"• {r.get('drafter', '')} | {r.get('work_date', '')} ({r.get('time_range', '')}, {r.get('hours', 0):g}h)"
                for r in removed_list[:6]
            )
            if len(removed_list) > 6:
                preview += f"\n... 외 {len(removed_list) - 6}건"
            self.set_click_status(
                f"🧹 중복된 시간외 기록 {removed_count}건을 일괄 정리했습니다.",
                "#DCFCE7", "#166534", "#86EFAC"
            )
            dlg = ConfirmDialog(
                "🧹 중복 기록 제거 완료",
                f"중복 입력된 시간외 근무 기록 총 {removed_count}건을 제거했습니다.\n\n{preview}",
                ["확인"],
                self
            )
            dlg.exec()
        else:
            self.set_click_status(
                "ℹ️ 현재 중복으로 입력된 시간외 근무 기록이 없습니다.",
                "#EFF6FF", "#1D4ED8", "#BFDBFE"
            )
            dlg = ConfirmDialog(
                "ℹ️ 중복 기록 없음",
                "현재 저장된 시간외 근무 누가기록 중 중복된 항목이 없습니다.",
                ["확인"],
                self
            )
            dlg.exec()

    def open_neis_website(self):
        app_settings = settings.load_settings()
        url = app_settings.get("neis_url", "https://jbe.neis.go.kr/jsp/main.jsp")
        window_layout.open_url_without_overlap(url, self)

    def open_settings_dialog(self):
        dlg = SettingsDialog(self)
        if dlg.exec() == QDialog.Accepted:
            self.refresh_dashboard()

    def open_history_dialog(self, drafter: str = "전체"):
        dlg = HistoryDialog(filter_drafter=drafter, is_admin=True, parent=self)
        dlg.exec()
        if dlg.changed:
            self.refresh_dashboard()

    def open_manual_overtime_dialog(self, preset_drafter: str = ""):
        dlg = ManualOvertimeDialog(preset_drafter=preset_drafter, lock_drafter=False, parent=self)
        if dlg.exec() == QDialog.Accepted and dlg.saved_records:
            self.refresh_dashboard()
            first = dlg.saved_records[-1]
            summary = settings.calculate_summary()
            sinfo = summary.get("staff_summary", {}).get(first["drafter"], {})
            tot_hrs = sinfo.get("total_hours", first["hours"])
            extra = f" 외 {len(dlg.saved_records) - 1}건" if len(dlg.saved_records) > 1 else ""
            wdt_disp = settings.format_overtime_work_datetime(first["work_date"], first["time_range"], include_prefix=False)
            self.set_click_status(
                f"✅ [수동기록 완료] {first['drafter']} | 초과근무신청 일시: {wdt_disp} "
                f"(+{first['hours']:g}시간){extra} 누가기록 됨! (총 누적: {tot_hrs:g}h)",
                "#DCFCE7", "#166534", "#86EFAC"
            )

    def open_extract_dialog_from_clipboard(self):
        cb = QApplication.clipboard()
        mime = cb.mimeData() if cb else None
        html_str = mime.html() if (mime and mime.hasHtml()) else ""
        clip_txt = (cb.text() or "") if cb else ""

        app_settings = settings.load_settings()
        known_names = settings.get_all_known_staff_names(app_settings)
        deduct = bool(app_settings.get("deduct_one_hour", False))
        fmt_txt, parsed, meta = neis_extractor.parse_clipboard_html_and_text(
            html_str, clip_txt, known_names, deduct
        ) if (clip_txt or html_str) else ("", [], [])
        self.show_extract_confirm_dialog(fmt_txt, parsed, meta)

    def on_clipboard_changed(self):
        if not self.isVisible() or not self.auto_clip_check.isChecked():
            return
        try:
            cb = QApplication.clipboard()
            if not cb:
                return
            mime = cb.mimeData()
            html_str = mime.html() if (mime and mime.hasHtml()) else ""
            clip_txt = (cb.text() or "").strip()
            if not clip_txt and not html_str:
                return

            now = time.time()
            sig = f"{len(html_str)}:{clip_txt}"
            if sig == self.last_clipboard_sig and (now - self.last_clipboard_time) < 1.2:
                return

            has_keyword = (
                any(k in clip_txt for k in ("초과", "시간외", "근무신청", "기결취소"))
                or any(k in html_str for k in ("초과", "시간외", "기결취소"))
            )
            has_dt_range = bool(re.search(
                r"(?:20\d{2}|\d{2})\s*[-./년]\s*\d{1,2}\s*[-./월]\s*\d{1,2}.*?\d{1,2}\s*[:.시]\s*\d{2}\s*분?\s*(?:~|-|∼|〜|부터)\s*\d{1,2}\s*[:.시]\s*\d{2}",
                clip_txt,
                flags=re.DOTALL
            ))

            if has_keyword or has_dt_range:
                self.last_clipboard_sig = sig
                self.last_clipboard_time = now
                app_settings = settings.load_settings()
                known_names = settings.get_all_known_staff_names(app_settings)
                deduct = bool(app_settings.get("deduct_one_hour", False))
                fmt_txt, parsed, meta = neis_extractor.parse_clipboard_html_and_text(
                    html_str, clip_txt, known_names, deduct
                )
                valid_items = [
                    p for p in parsed
                    if p.get("drafter") and p.get("work_date") and (p.get("hours", 0) > 0 or p.get("is_cancel"))
                ]
                if valid_items:
                    self._handle_extracted_items(fmt_txt, valid_items, meta, source_label="Ctrl+C 복사 자동입력")
                elif parsed:
                    self.show_extract_confirm_dialog(fmt_txt, parsed, meta)
        except Exception as e:
            settings.write_debug_log(f"on_clipboard_changed error: {e}")
            self.set_click_status(
                f"⚠️ 클립보드(Ctrl+C) 처리 중 오류: {e}",
                "#FEF2F2", "#DC2626", "#FCA5A5"
            )

    def show_extract_confirm_dialog(self, raw_text: str, parsed_items: list, ocr_rows_meta: list = None):
        dlg = ExtractConfirmDialog(
            initial_text=raw_text,
            parsed_items=parsed_items,
            ocr_rows_meta=ocr_rows_meta,
            parent=self
        )
        if dlg.exec() == QDialog.Accepted and (dlg.saved_records or getattr(dlg, "removed_records", None)):
            self.refresh_dashboard()

            # 관리자가 '저장 후 선택 직원에게 알림 전송' 버튼을 명시적으로 선택한 경우에만 전송!
            if getattr(dlg, "should_notify", False) and dlg.saved_records:
                summary = settings.calculate_summary()
                by_drafter = {}
                for rec in dlg.saved_records:
                    by_drafter.setdefault(rec["drafter"], []).append(rec)

                for drafter, recs in by_drafter.items():
                    sinfo = summary["staff_summary"].get(drafter, {})
                    rem_hours = sinfo.get("remaining_possible_hours", summary["default_remaining_hours"])
                    tot_hours = sinfo.get("total_hours", sum(r["hours"] for r in recs))
                    tot_amt = sinfo.get("total_amount", sum(r["amount"] for r in recs))
                    is_warn = bool(sinfo.get("is_staff_warning") or summary["is_warning"])

                    title = "🚨 시간외 수당 2/3 초과 경보 및 누가기록 알림" if is_warn else "⏱ 시간외 근무 누가기록 알림"
                    rem_str = f"{rem_hours}시간" if rem_hours is not None else "시간 누계 중 (단가·예산 입력 시 자동 계산)"
                    warn_line = (
                        f"\n⚠️ [경보] 시간외 수당 배정액의 2/3 이상 소진되었습니다!\n"
                        f"🔴 남은 시간외 근무 가능시간: {rem_str}"
                        if is_warn else
                        f"\n🟢 남은 시간외 근무 가능시간: {rem_str}"
                    )
                    rec_lines = "\n".join(
                        f"• 신청일자: {r['work_date']} ({r['time_range']}, +{r['hours']:g}시간)"
                        for r in recs
                    )
                    amt_text = f"{tot_amt:,}원" if sinfo.get("hourly_rate", 0) > 0 else "단가 미입력(시간 누계 중)"
                    msg = (
                        f"[{drafter}] 선생님 시간외 근무가 누가기록 되었습니다.\n"
                        f"{rec_lines}\n"
                        f"• 개인 누적: 총 {tot_hours:g}시간 ({amt_text})"
                        f"{warn_line}"
                    )
                    self.network.send_overtime_to_selected_targets(
                        target_names=[drafter],
                        alert_title=title,
                        alert_message=msg,
                        is_warning=is_warn
                    )

    def refresh_dashboard(self):
        app_settings = settings.load_settings()
        summary = settings.calculate_summary(app_settings)

        annual = summary["annual_budget"]
        used = summary["total_used_amount"]
        rem = summary["remaining_budget"]
        pct = summary["usage_percent"]
        is_warn = summary["is_warning"]
        def_rem_hrs = summary["default_remaining_hours"]
        tot_used_hrs = summary["total_used_hours"]

        if annual > 0:
            self.budget_detail_lbl.setText(
                f"• 연간 총액: <b>{annual:,}원</b> | 누적 집행: <b>{used:,}원</b> (총 {tot_used_hrs:g}시간)\n"
                f"• 잔여 예산: <b>{rem:,}원</b> (2/3 경보 기준: {summary['two_thirds_threshold']:,}원)"
            )
            self.progress_bar.setValue(min(100, int(round(pct))))
            self.progress_bar.setFormat(f"예산 소진율: {pct}% ({used:,}원 / {annual:,}원)")
        else:
            def_alloc = summary.get("default_allocated_budget", 0)
            alloc_txt = f"1인당 기본 배정: {def_alloc:,}원" if def_alloc > 0 else "예산 미입력 (시간 누계 우선 기록 중)"
            self.budget_detail_lbl.setText(
                f"• 전체 누적 시간: <b>{tot_used_hrs:g}시간</b> | 누적 산정액: <b>{used:,}원</b>\n"
                f"• 예산 상태: <b>{alloc_txt}</b> (⚙ 세팅 시 수당·잔여시간 자동 계산)"
            )
            self.progress_bar.setValue(min(100, int(round(pct))))
            self.progress_bar.setFormat(f"시간외 누적 기록 중 (총 {tot_used_hrs:g}시간)")

        if is_warn:
            self.budget_card.setStyleSheet(
                "QFrame#BudgetCard { background-color: #FEF2F2; border: 2px solid #EF4444; border-radius: 10px; }"
            )
            self.progress_bar.setStyleSheet(
                "QProgressBar { border: 1px solid #FCA5A5; border-radius: 6px; background: #FEE2E2; text-align: center; font-weight: bold; color: #991B1B; }"
                "QProgressBar::chunk { background-color: #EF4444; border-radius: 5px; }"
            )
            self.remaining_hours_lbl.setStyleSheet(
                "background-color: #DC2626; color: #FFFFFF; font-weight: bold; font-size: 12px; border-radius: 6px; padding: 5px;"
            )
            rem_disp = f"{def_rem_hrs}시간" if def_rem_hrs is not None else "개인별 우측 배지 확인"
            self.remaining_hours_lbl.setText(
                f"🚨 [수당 예산 2/3 이상 소진 경보] 남은 가능시간: {rem_disp}"
            )
        else:
            self.budget_card.setStyleSheet(
                "QFrame#BudgetCard { background-color: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 10px; }"
            )
            self.progress_bar.setStyleSheet(
                "QProgressBar { border: 1px solid #CBD5E1; border-radius: 6px; background: #E2E8F0; text-align: center; font-weight: bold; color: #0F172A; }"
                "QProgressBar::chunk { background-color: #2563EB; border-radius: 5px; }"
            )
            self.remaining_hours_lbl.setStyleSheet(
                "background-color: #EFF6FF; color: #1D4ED8; font-weight: bold; font-size: 11px; border: 1px solid #BFDBFE; border-radius: 6px; padding: 4px;"
            )
            if def_rem_hrs is not None:
                self.remaining_hours_lbl.setText(
                    f"🟢 남은 시간외 근무 가능시간: 약 {def_rem_hrs}시간 (개인별 단가 기준 아래 표시)"
                )
            else:
                self.remaining_hours_lbl.setText(
                    f"💡 단가·배정액 미입력 시에도 시간 누계가 먼저 기록되며 추후 세팅 시 자동 계산됩니다."
                )

        # 이전 체크 상태 보존
        prev_checked = {name for name, cb in self.selected_staff_checks.items() if cb.isChecked()}
        self.selected_staff_checks.clear()

        while self.staff_layout.count():
            item = self.staff_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        # 현재 온라인 접속한 피어 확인 (이름 또는 정규화 이름 일치 시 온라인 표시!)
        online_peers = [p for p in self.network.get_active_peers() if not p.get("offline")]
        online_norm_names = {settings.normalize_person_name(p["name"]) for p in online_peers}
        online_exact_names = {p["name"] for p in online_peers}

        staff_map = summary["staff_summary"]
        if not staff_map:
            empty_lbl = QLabel("등록된 교직원 또는 누가기록이 없습니다.\n나이스 화면을 드래그 캡처하면 미등록 직원도 자동 추가됩니다.")
            empty_lbl.setStyleSheet("color: #64748B; font-size: 11px; padding: 10px;")
            self.staff_layout.addWidget(empty_lbl)
        else:
            sorted_staff = sorted(
                staff_map.values(),
                key=lambda x: (-x["total_hours"], x["name"])
            )
            for sinfo in sorted_staff:
                sname = sinfo["name"]
                is_online = (sname in online_exact_names) or (settings.normalize_person_name(sname) in online_norm_names)
                staff_warn = bool(sinfo.get("is_staff_warning", False) or is_warn)
                row_widget = self.create_staff_row(sinfo, staff_warn, is_online, sname in prev_checked)
                self.staff_layout.addWidget(row_widget)

        self.staff_layout.addStretch()

    def create_staff_row(self, sinfo: dict, is_warning: bool, is_online: bool, checked: bool = False) -> QFrame:
        name = sinfo["name"]
        rate = int(sinfo["hourly_rate"])
        tot_hrs = sinfo["total_hours"]
        tot_amt = sinfo["total_amount"]
        rem_hrs = sinfo["remaining_possible_hours"]

        row = QFrame()
        row.setFixedHeight(42)
        if is_warning and rem_hrs is not None:
            row.setStyleSheet("QFrame { background-color: #FFF5F5; border: 1px solid #FECACA; border-radius: 6px; }")
        else:
            row.setStyleSheet("QFrame { background-color: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 6px; }")

        h = QHBoxLayout(row)
        h.setContentsMargins(4, 3, 4, 3)
        h.setSpacing(3)

        cb = QCheckBox()
        cb.setChecked(checked)
        cb.setToolTip(f"'{name}' 선택 전송·삭제 대상에 포함")
        self.selected_staff_checks[name] = cb
        h.addWidget(cb)

        dot = "🟢" if is_online else "⚪"
        recs = sinfo.get("records", [])
        rec_tip_lines = [
            f"• {settings.format_overtime_work_datetime(r.get('work_date', ''), r.get('time_range', ''), include_prefix=False)} ({r.get('hours', 0):g}시간)"
            for r in recs[-10:]
        ]
        rec_tip_str = "\n".join(rec_tip_lines) if rec_tip_lines else "저장된 시간외 내역 없음"
        status_tip = (
            f"{'온라인 (Wizet 접속 중)' if is_online else '오프라인/미접속'}\n"
            f"[초과근무신청 시간외 근무신청 일자 누가기록 ({len(recs)}건)]\n{rec_tip_str}"
        )
        rate_disp = f"단가 {rate:,}원" if rate > 0 else "단가 미입력"
        name_lbl = QLabel(f"{dot} <b>{name}</b><br><font color='#64748B' size='2'>{rate_disp}</font>")
        name_lbl.setToolTip(status_tip)
        name_lbl.setFixedWidth(74)
        name_lbl.setStyleSheet("font-size: 11px; border: none; background: transparent;")
        h.addWidget(name_lbl)

        amt_disp = f"{tot_amt:,}원" if rate > 0 else f"{len(recs)}건 기록됨"
        acc_lbl = QLabel(f"누적 <b>{tot_hrs:g}h</b><br><font color='#334155' size='2'>{amt_disp}</font>")
        acc_lbl.setToolTip(status_tip)
        acc_lbl.setFixedWidth(66)
        acc_lbl.setStyleSheet("font-size: 11px; border: none; background: transparent;")
        h.addWidget(acc_lbl)

        rem_lbl = QLabel()
        rem_lbl.setAlignment(Qt.AlignCenter)
        rem_lbl.setFixedWidth(74)
        if rem_hrs is None:
            rem_lbl.setText("시간 누계 중\n(단가/예산 미입력)")
            rem_lbl.setStyleSheet(
                "background-color: #F1F5F9; color: #475569; font-weight: bold; font-size: 9px; border-radius: 5px; padding: 2px; border: 1px solid #CBD5E1;"
            )
        elif is_warning:
            rem_lbl.setText(f"남은 가능시간\n🚨 {rem_hrs}h")
            rem_lbl.setStyleSheet(
                "background-color: #EF4444; color: #FFFFFF; font-weight: bold; font-size: 10px; border-radius: 5px; padding: 2px; border: none;"
            )
        else:
            rem_lbl.setText(f"남은 가능시간\n{rem_hrs}h")
            rem_lbl.setStyleSheet(
                "background-color: #E0F2FE; color: #0369A1; font-weight: bold; font-size: 10px; border-radius: 5px; padding: 2px; border: none;"
            )
        h.addWidget(rem_lbl)

        add_btn = QPushButton("✍")
        add_btn.setToolTip(f"'{name}' 시간외 근무 수동기록 추가")
        add_btn.setFixedSize(24, 24)
        add_btn.setStyleSheet(
            "QPushButton { font-size: 11px; padding: 1px; background: #EDE9FE; color: #5B21B6; border: 1px solid #C4B5FD; border-radius: 4px; font-weight: bold; }"
            "QPushButton:hover { background: #DDD6FE; }"
        )
        add_btn.clicked.connect(lambda checked_b=False, n=name: self.open_manual_overtime_dialog(n))
        h.addWidget(add_btn)

        hist_btn = QPushButton("내역")
        hist_btn.setFixedSize(30, 24)
        hist_btn.setStyleSheet(
            "QPushButton { font-size: 10px; padding: 1px; background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 4px; }"
            "QPushButton:hover { background: #F1F5F9; }"
        )
        hist_btn.clicked.connect(lambda checked_b=False, n=name: self.open_history_dialog(n))
        h.addWidget(hist_btn)

        send_btn = QPushButton("🔔전송")
        send_btn.setFixedSize(38, 24)
        send_btn.setStyleSheet(
            "QPushButton { font-size: 9px; padding: 1px; background: #DBEAFE; color: #1E40AF; border: 1px solid #93C5FD; border-radius: 4px; font-weight: bold; }"
            "QPushButton:hover { background: #BFDBFE; }"
        )
        send_btn.clicked.connect(lambda checked_b=False, info=sinfo: self.send_individual_alert(info))
        h.addWidget(send_btn)

        del_btn = QPushButton("🗑")
        del_btn.setToolTip(f"'{name}' 초과근무 대상자 및 누가기록 삭제 (사용자 변경/전보 시)")
        del_btn.setFixedSize(22, 24)
        del_btn.setStyleSheet(
            "QPushButton { font-size: 10px; padding: 1px; background: #FEE2E2; color: #DC2626; border: 1px solid #FCA5A5; border-radius: 4px; }"
            "QPushButton:hover { background: #FECACA; }"
        )
        del_btn.clicked.connect(lambda checked_b=False, info=sinfo: self.delete_individual_staff(info))
        h.addWidget(del_btn)

        return row

    def delete_individual_staff(self, sinfo: dict):
        name = sinfo.get("name", "")
        if not name:
            return
        tot_hrs = sinfo.get("total_hours", 0.0)
        rec_cnt = sinfo.get("record_count", 0)
        dlg = ConfirmDialog(
            "🗑 초과근무 대상자 삭제",
            f"'{name}' 직원을 초과근무 대상자 목록에서 삭제하시겠습니까?\n\n"
            f"• 함께 삭제되는 누가기록: {rec_cnt}건 (총 {tot_hrs:g}시간)\n"
            f"• 사용자 변경/전보 등으로 삭제된 대상자는 목록에서 제거되며,\n"
            f"  추후 신규 초과근무가 기록되면 다시 자동 등록됩니다.",
            ["대상자 삭제", "취소"],
            self
        )
        dlg.exec()
        if dlg.clicked_button_index == 0:
            res = settings.delete_overtime_staff([name], delete_records=True)
            self.refresh_dashboard()
            self.set_click_status(
                f"🗑 [대상자 삭제 완료] '{name}' (누가기록 {res['deleted_records_count']}건, {res['deleted_hours']:g}시간)이 삭제되었습니다.",
                "#FEE2E2", "#B91C1C", "#FCA5A5"
            )

    def delete_checked_staff(self):
        selected = [name for name, cb in self.selected_staff_checks.items() if cb.isChecked()]
        if not selected:
            QMessageBox.information(
                self, "선택 확인",
                "삭제할 초과근무 대상자를 왼쪽 체크박스에서 먼저 선택해 주세요.\n(각 직원 우측의 [🗑] 버튼으로 1명씩 바로 삭제할 수도 있습니다.)"
            )
            return
        summary = settings.calculate_summary()
        tot_recs = sum(summary["staff_summary"].get(n, {}).get("record_count", 0) for n in selected)
        tot_hrs = round(sum(summary["staff_summary"].get(n, {}).get("total_hours", 0.0) for n in selected), 2)
        preview = ", ".join(selected[:8]) + (f" 외 {len(selected) - 8}명" if len(selected) > 8 else "")
        dlg = ConfirmDialog(
            "🗑 선택한 초과근무 대상자 삭제",
            f"선택한 {len(selected)}명의 초과근무 대상자를 목록에서 삭제하시겠습니까?\n\n"
            f"• 삭제 대상: {preview}\n"
            f"• 함께 삭제되는 누가기록: 총 {tot_recs}건 ({tot_hrs:g}시간)\n"
            f"• 삭제 후에도 추후 신규 초과근무가 기록되면 자동 복원됩니다.",
            ["선택 대상자 삭제", "취소"],
            self
        )
        dlg.exec()
        if dlg.clicked_button_index == 0:
            res = settings.delete_overtime_staff(selected, delete_records=True)
            self.select_all_check.setChecked(False)
            self.refresh_dashboard()
            self.set_click_status(
                f"🗑 [대상자 {len(selected)}명 삭제 완료] 누가기록 {res['deleted_records_count']}건({res['deleted_hours']:g}시간)을 정리했습니다.",
                "#FEE2E2", "#B91C1C", "#FCA5A5"
            )

    def on_toggle_select_all(self, checked: bool):
        for cb in self.selected_staff_checks.values():
            cb.setChecked(checked)

    def send_to_checked_staff(self):
        selected = [name for name, cb in self.selected_staff_checks.items() if cb.isChecked()]
        if not selected:
            QMessageBox.information(
                self, "선택 확인",
                "전송할 직원을 왼쪽 체크박스에서 먼저 선택해 주세요.\n(개별 직원 우측의 [🔔전송] 버튼을 눌러 1명씩 보낼 수도 있습니다.)"
            )
            return

        summary = settings.calculate_summary()
        is_warn = summary["is_warning"]
        pct = summary["usage_percent"]

        for name in selected:
            sinfo = summary["staff_summary"].get(name, {})
            rem_hrs = sinfo.get("remaining_possible_hours", summary["default_remaining_hours"])
            tot_hrs = sinfo.get("total_hours", 0.0)
            tot_amt = sinfo.get("total_amount", 0)
            rate = int(sinfo.get("hourly_rate", 0))
            staff_warn = bool(sinfo.get("is_staff_warning", False) or is_warn)
            title = "🚨 시간외 근무 가능시간 경보 알림" if staff_warn else "⏱ 시간외 근무 누적 현황 알림"
            amt_txt = f"{tot_amt:,}원" if rate > 0 else "단가 미입력(시간 누계 중)"
            rem_txt = f"{rem_hrs}시간" if rem_hrs is not None else "추후 계산(단가/예산 입력 시 산출)"
            msg = (
                f"[{name}] 선생님 현재 시간외 누적: {tot_hrs:g}시간 ({amt_txt})\n"
                f"• {'🔴 [2/3 초과 경보] ' if staff_warn else '🟢 '}남은 시간외 근무 가능시간: {rem_txt}"
            )
            self.network.send_overtime_to_selected_targets(
                target_names=[name],
                alert_title=title,
                alert_message=msg,
                is_warning=staff_warn
            )

        QMessageBox.information(
            self, "선택 전송 완료",
            f"선택한 {len(selected)}명의 교직원({', '.join(selected)})에게 시간외 현황 및 알림을 전송했습니다."
        )

    def send_individual_alert(self, sinfo: dict):
        name = sinfo["name"]
        summary = settings.calculate_summary()
        is_warn = bool(sinfo.get("is_staff_warning", False) or summary["is_warning"])
        rem_hrs = sinfo["remaining_possible_hours"]
        tot_hrs = sinfo["total_hours"]
        tot_amt = sinfo["total_amount"]
        rate = int(sinfo.get("hourly_rate", 0))

        amt_txt = f"{tot_amt:,}원" if rate > 0 else "단가 미입력"
        rem_txt = f"{rem_hrs}시간" if rem_hrs is not None else "시간 누계 중(단가/예산 입력 시 산출)"
        default_msg = (
            f"[{name}] 선생님 현재 시간외 누적: {tot_hrs:g}시간 ({amt_txt}) / "
            f"남은 시간외 근무 가능시간: {rem_txt} "
            f"({'🚨 예산 2/3 초과 경보' if is_warn else '정상'})"
        )
        txt, ok = QInputDialog.getText(
            self,
            f"'{name}' 교직원에게 시간외 알림 선택 전송",
            f"'{name}' 선생님 위젯으로 보낼 알림 내용을 확인/수정하세요:",
            text=default_msg
        )
        if ok and txt.strip():
            title = "🚨 시간외 근무 가능시간 경보 알림" if is_warn else "⏱ 시간외 근무 현황 알림"
            self.network.send_overtime_to_selected_targets(
                target_names=[name],
                alert_title=title,
                alert_message=txt.strip(),
                is_warning=is_warn
            )
            QMessageBox.information(self, "전송 완료", f"'{name}' 교직원에게 시간외 알림을 전송했습니다.")

    def notify_all_staff(self):
        summary = settings.calculate_summary()
        is_warn = summary["is_warning"]
        pct = summary["usage_percent"]
        rem_budget = summary["remaining_budget"]
        def_rem = summary["default_remaining_hours"]
        rem_str = f"약 {def_rem}시간" if def_rem is not None else "개인별 시간 누계 기록 중"

        default_msg = (
            f"학교 연간 시간외 수당 예산 소진율: {pct}% (잔여 예산: {rem_budget:,}원 / "
            f"기본 남은 가능시간: {rem_str})"
        )
        txt, ok = QInputDialog.getText(
            self,
            "전체 교직원에게 시간외 현황 알림 전송",
            "모든 교직원 위젯으로 보낼 전체 공지 메시지:",
            text=default_msg
        )
        if ok and txt.strip():
            title = "🚨 [전체 공지] 연간 시간외 수당 2/3 초과 경보" if is_warn else "📢 [전체 공지] 시간외 수당 집행 현황 안내"
            self.network.send_overtime_to_selected_targets(
                target_names=["ALL"],
                alert_title=title,
                alert_message=txt.strip(),
                is_warning=is_warn
            )
            QMessageBox.information(self, "전체 공지 발송 완료", "접속 중인 전체 교직원에게 시간외 현황 알림을 전송했습니다.")

    def on_peers_updated(self, peers: list):
        self.refresh_dashboard()

    def on_sync_received(self, payload: dict):
        if payload:
            settings.save_settings_dict({
                "annual_budget": payload.get("annual_budget", 0),
                "default_hourly_rate": payload.get("default_hourly_rate", 0),
                "default_allocated_budget": payload.get("default_allocated_budget", 0),
                "staff_rates": payload.get("staff_rates", {}),
                "staff_allocated_budgets": payload.get("staff_allocated_budgets", {}),
                "overtime_records": payload.get("overtime_records", [])
            })
            self.refresh_dashboard()


class AdminWidget(QWidget):
    """
    상단 탭 토글 버튼이 있는 통합 관리자 위젯:
    [📋 복무·기안 관리]  <--->  [⏱ 시간외 근무 관리]
    """
    def __init__(self, network_manager, reload_callback=None):
        super().__init__()
        self.network = network_manager
        self.reload_callback = reload_callback
        self.frame = None

        self.setFixedWidth(442)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # 상단 탭 토글 바 (요구사항 3: 프로그램 위에 탭이 있어서 토글 가능하도록 구성)
        tab_bar = QFrame()
        tab_bar.setStyleSheet(
            "QFrame { background-color: #F1F5F9; border-bottom: 1px solid #E2E8F0; }"
        )
        t_layout = QHBoxLayout(tab_bar)
        t_layout.setContentsMargins(10, 6, 10, 6)
        t_layout.setSpacing(6)

        self.tab_group = QButtonGroup(self)
        self.tab_group.setExclusive(True)

        tab_style = """
            QPushButton {
                background-color: transparent;
                border: 1px solid transparent;
                border-radius: 7px;
                padding: 6px 10px;
                font-size: 12px;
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

        self.overtime_tab_btn = QPushButton("⏱ 시간외 관리 Wizet")
        self.overtime_tab_btn.setCheckable(True)
        self.overtime_tab_btn.setStyleSheet(tab_style)
        self.overtime_tab_btn.clicked.connect(lambda: self.switch_tab(1))
        self.tab_group.addButton(self.overtime_tab_btn, 1)
        t_layout.addWidget(self.overtime_tab_btn)

        layout.addWidget(tab_bar)

        self.stack = QStackedWidget()
        self.duty_panel = DutyAdminPanel(self.network, reload_callback=self.reload_callback)
        self.overtime_panel = OvertimeAdminPanel(self.network, parent_container=self)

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
            self.overtime_panel.refresh_dashboard()
        self.stack.setCurrentIndex(index)
        if save:
            settings.save_settings_dict({"active_tab": index})
        if self.frame and self.frame.isVisible():
            self.frame.adjustSize()

    def toggle_mouse_click_mode(self):
        if self.stack.currentIndex() == 0:
            cur = self.duty_panel.neis_duty_box.duty_click_btn.isChecked()
            self.duty_panel.neis_duty_box.duty_click_btn.setChecked(not cur)
        else:
            cur = self.overtime_panel.mouse_click_btn.isChecked()
            self.overtime_panel.mouse_click_btn.setChecked(not cur)
