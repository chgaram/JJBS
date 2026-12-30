import os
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
    QScrollArea, QFrame, QMessageBox, QButtonGroup, QInputDialog, QDialog,
    QCheckBox, QApplication
)
from ui.style import STATUS_COLORS, STATUS_LABELS, DRAFT_LABELS, get_active_schedule_text
from ui.schedule_dialog import ScheduleDialog
from ui.schedule_manager_dialog import ScheduleManagerDialog
from ui.duty_history_dialog import DutyHistoryDialog
from ui.window_frame import ConfirmDialog
from ui.role_dialog import RoleDialog
import settings
import neis_extractor


class NeisDutyCaptureBox(QFrame):
    """
    4세대 나이스(NEIS)에서 출장·연가·조퇴·외출·병가·공가·특별휴가 행을
    마우스 클릭 또는 Ctrl+C 복사로 자동 인식해 복무 일정을 즉시 등록하는 위젯 박스.
    """
    duty_click_extracted = Signal(dict)

    def __init__(self, network_manager, on_schedule_changed=None, parent=None):
        super().__init__(parent)
        self.network = network_manager
        self.on_schedule_changed = on_schedule_changed

        self._was_lbutton_down = False
        self._press_time = 0.0
        self._press_pos = (0, 0)
        self._last_click_trigger_time = 0.0
        self._last_click_trigger_pos = (-9999, -9999)
        self._press_band_path = ""
        self._click_extract_busy = False
        self._click_queue = deque(maxlen=15)
        self._click_queue_lock = threading.Lock()
        self._last_saved_sig = ""
        self._last_saved_time = 0.0
        self._last_clip_sig = ""
        self._last_clip_time = 0.0
        self._pending_partial = None

        if sys.platform == "win32":
            try:
                ctypes.windll.user32.GetAsyncKeyState(0x01)
            except Exception:
                pass
            neis_extractor.warmup_ocr_worker()

        self.duty_click_extracted.connect(self._on_duty_click_extracted)

        self.setStyleSheet(
            "QFrame { background-color: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; }"
        )
        box_layout = QVBoxLayout(self)
        box_layout.setContentsMargins(8, 6, 8, 6)
        box_layout.setSpacing(5)

        header_row = QHBoxLayout()
        header_row.setSpacing(5)

        self.duty_click_btn = QPushButton("🟢 🖱 나이스 출장·연가 클릭 입력: ON")
        self.duty_click_btn.setCheckable(True)
        self.duty_click_btn.setChecked(True)
        self.duty_click_btn.setMinimumHeight(26)
        self.duty_click_btn.toggled.connect(self._on_toggle_click_mode)
        self._update_btn_style(True)
        header_row.addWidget(self.duty_click_btn, stretch=1)

        neis_btn = QPushButton("🌐 나이스")
        neis_btn.setToolTip("4세대 나이스(NEIS) 열기")
        neis_btn.setMinimumHeight(26)
        neis_btn.setStyleSheet(
            "QPushButton { background-color: #EFF6FF; border: 1px solid #BFDBFE; color: #1D4ED8; font-size: 10px; font-weight: bold; padding: 2px 7px; border-radius: 5px; }"
            "QPushButton:hover { background-color: #DBEAFE; }"
        )
        neis_btn.clicked.connect(self._open_neis)
        header_row.addWidget(neis_btn)

        box_layout.addLayout(header_row)

        self.instant_register_check = QCheckBox("인식 시 확인창 없이 즉시 누가기록·자동 일정 적용")
        self.instant_register_check.setChecked(True)
        self.instant_register_check.setStyleSheet("font-size: 10px; color: #1E40AF; font-weight: bold; border: none;")
        box_layout.addWidget(self.instant_register_check)

        # 본인 복무(출장·연가) 누가기록 요약 및 대장 버튼 바
        summary_row = QHBoxLayout()
        summary_row.setSpacing(4)
        self.duty_summary_lbl = QLabel("")
        self.duty_summary_lbl.setStyleSheet(
            "font-size: 10px; color: #334155; font-weight: bold; border: none; background: transparent;"
        )
        summary_row.addWidget(self.duty_summary_lbl, stretch=1)

        hist_btn = QPushButton("📑 복무 누가기록")
        hist_btn.setToolTip("나의 나이스 출장·연가 누가기록 대장 보기 (과거·예정 전체 합계 및 엑셀 저장)")
        hist_btn.setFixedHeight(22)
        hist_btn.setStyleSheet(
            "QPushButton { background-color: #FFFFFF; border: 1px solid #CBD5E1; color: #0F172A; font-size: 9.5px; font-weight: bold; padding: 1px 6px; border-radius: 4px; }"
            "QPushButton:hover { background-color: #F1F5F9; }"
        )
        hist_btn.clicked.connect(self.open_duty_history_dialog)
        summary_row.addWidget(hist_btn)
        box_layout.addLayout(summary_row)

        tip_msg = (
            "💡 나이스(개인출장·근무상황 등)에서 본인 출장·연가 행을 클릭하거나 Ctrl+C를 누르면 누가기록 및 출장·연가 상태가 자동 표시됩니다."
            if self.network.role == "teacher" else
            "💡 나이스에서 본인 성명과 일치하는 출장·연가 행을 클릭하거나 Ctrl+C를 누르면 누가기록 및 일정이 자동 적용됩니다."
        )
        self.status_lbl = QLabel(tip_msg)
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setStyleSheet(
            "background-color: #EFF6FF; color: #1D4ED8; font-size: 10px; border: 1px solid #BFDBFE; border-radius: 5px; padding: 4px 6px;"
        )
        box_layout.addWidget(self.status_lbl)

        self.refresh_duty_summary()

        # 기간은 인식되었지만 출장/연가 구분 키워드가 생략된 경우 원클릭 선택 바
        self.quick_bar = QFrame()
        self.quick_bar.setStyleSheet(
            "QFrame { background-color: #FEFCE8; border: 1px solid #FDE047; border-radius: 5px; }"
        )
        qb_layout = QHBoxLayout(self.quick_bar)
        qb_layout.setContentsMargins(6, 4, 6, 4)
        qb_layout.setSpacing(4)

        self.quick_lbl = QLabel("")
        self.quick_lbl.setStyleSheet("font-size: 10px; color: #854D0E; font-weight: bold; border: none;")
        qb_layout.addWidget(self.quick_lbl, stretch=1)

        btn_trip = QPushButton("💼 출장")
        btn_trip.setFixedHeight(22)
        btn_trip.setStyleSheet(
            "QPushButton { background-color: #DBEAFE; border: 1px solid #93C5FD; color: #1D4ED8; font-size: 10px; font-weight: bold; padding: 1px 6px; border-radius: 4px; }"
            "QPushButton:hover { background-color: #BFDBFE; }"
        )
        btn_trip.clicked.connect(lambda: self._apply_partial_period("trip", "출장"))
        qb_layout.addWidget(btn_trip)

        btn_leave = QPushButton("🌸 연가")
        btn_leave.setFixedHeight(22)
        btn_leave.setStyleSheet(
            "QPushButton { background-color: #FAE8FF; border: 1px solid #F0ABFC; color: #A21CAF; font-size: 10px; font-weight: bold; padding: 1px 6px; border-radius: 4px; }"
            "QPushButton:hover { background-color: #F5D0FE; }"
        )
        btn_leave.clicked.connect(lambda: self._apply_partial_period("leave", "연가"))
        qb_layout.addWidget(btn_leave)

        btn_dismiss = QPushButton("✕")
        btn_dismiss.setFixedSize(20, 20)
        btn_dismiss.setStyleSheet(
            "QPushButton { background: transparent; border: none; color: #92400E; font-size: 11px; font-weight: bold; }"
            "QPushButton:hover { background: rgba(0,0,0,0.06); border-radius: 4px; }"
        )
        btn_dismiss.clicked.connect(self._hide_quick_bar)
        qb_layout.addWidget(btn_dismiss)

        self.quick_bar.hide()
        box_layout.addWidget(self.quick_bar)

        # 클립보드(Ctrl+C) 감지
        clipboard = QApplication.clipboard()
        if clipboard:
            try:
                mime = clipboard.mimeData()
                init_html = mime.html() if (mime and mime.hasHtml()) else ""
                init_txt = (clipboard.text() or "").strip()
                self._last_clip_sig = f"{len(init_html)}:{init_txt}"
                self._last_clip_time = time.time()
            except Exception:
                pass
            clipboard.dataChanged.connect(self._on_clipboard_changed)

        # 글로벌 마우스 클릭 감지 타이머 (15ms 주기, 현재 탭이 보일 때만 작동)
        self.mouse_poll_timer = QTimer(self)
        self.mouse_poll_timer.setInterval(15)
        self.mouse_poll_timer.timeout.connect(self._poll_mouse_click)
        self.mouse_poll_timer.start()

    def _open_neis(self):
        app_settings = settings.load_settings()
        url = app_settings.get("neis_url", "https://jbe.neis.go.kr/jsp/main.jsp")
        import window_layout
        window_layout.open_url_without_overlap(url, self)

    def refresh_duty_summary(self):
        try:
            s = settings.get_duty_history_summary()
            self.duty_summary_lbl.setText(
                f"📊 누계: 💼출장 {s['trip_count']}건({s['trip_hours']:g}h) | 🌸연가 {s['leave_count']}건({s['leave_hours']:g}h)"
            )
        except Exception:
            pass

    def open_duty_history_dialog(self):
        dlg = DutyHistoryDialog(user_name=self.network.name, parent=self)
        dlg.exec()
        if dlg.changed:
            self.refresh_duty_summary()

    def _update_btn_style(self, active: bool):
        if active:
            self.duty_click_btn.setText("🟢 🖱 나이스 출장·연가 클릭 입력: ON")
            self.duty_click_btn.setStyleSheet(
                "QPushButton { background-color: #DCFCE7; border: 1px solid #86EFAC; color: #166534; font-weight: bold; font-size: 10px; padding: 3px 6px; border-radius: 6px; }"
                "QPushButton:hover { background-color: #BBF7D0; }"
            )
        else:
            self.duty_click_btn.setText("⚪ 🖱 나이스 출장·연가 클릭 입력: OFF")
            self.duty_click_btn.setStyleSheet(
                "QPushButton { background-color: #F1F5F9; border: 1px solid #CBD5E1; color: #64748B; font-weight: bold; font-size: 10px; padding: 3px 6px; border-radius: 6px; }"
                "QPushButton:hover { background-color: #E2E8F0; }"
            )

    def _on_toggle_click_mode(self, checked: bool):
        self._update_btn_style(checked)
        self._hide_quick_bar()
        if checked:
            self._set_status(
                "💡 [클릭 자동입력 ON] 나이스에서 출장·연가·조퇴·외출 행을 클릭하면 일정이 자동 입력됩니다.",
                "#EFF6FF", "#1D4ED8", "#BFDBFE"
            )
        else:
            self._set_status(
                "⏸ 나이스 복무 클릭 자동입력이 일시 중지되었습니다. (수동 버튼 및 Ctrl+C 복사는 계속 작동)",
                "#F1F5F9", "#64748B", "#CBD5E1"
            )

    def _set_status(self, text: str, bg: str, fg: str, border: str):
        self.status_lbl.setText(text)
        self.status_lbl.setStyleSheet(
            f"background-color: {bg}; color: {fg}; font-size: 10px; font-weight: bold; border: 1px solid {border}; border-radius: 5px; padding: 4px 6px;"
        )

    def _hide_quick_bar(self):
        self._pending_partial = None
        self.quick_bar.hide()

    def _apply_partial_period(self, dtype: str, label: str):
        if not self._pending_partial:
            return
        item = {
            "type": dtype,
            "raw_label": label,
            "start": self._pending_partial["start"],
            "end": self._pending_partial["end"],
            "has_explicit_time": bool(self._pending_partial.get("has_explicit_time", False)),
            "has_explicit_range": bool(self._pending_partial.get("has_explicit_range", True)),
            "is_full_day_explicit": False,
            "raw_line": self._pending_partial.get("raw_line", "")
        }
        self._hide_quick_bar()
        self._register_duty_items([item], source_label="기간 선택 입력")

    def _is_point_inside_own_windows(self) -> bool:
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
        if not self.isVisible() or not self.duty_click_btn.isChecked():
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
            now_t = time.time()
            if (
                (now_t - self._last_click_trigger_time) < 0.45
                and abs(pt.x - self._last_click_trigger_pos[0]) <= 10
                and abs(pt.y - self._last_click_trigger_pos[1]) <= 10
            ):
                return
            if not self._is_point_inside_own_windows():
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

        if clicked and not self._is_point_inside_own_windows():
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
            self._start_duty_extraction(pt.x, pt.y, band_path)
        elif clicked:
            self._cleanup_press_band()

    def _start_duty_extraction(self, screen_x: int, screen_y: int, band_path: str = ""):
        with self._click_queue_lock:
            if len(self._click_queue) >= self._click_queue.maxlen:
                dropped = self._click_queue.popleft()
                if dropped[2] and os.path.exists(dropped[2]):
                    try:
                        os.remove(dropped[2])
                    except Exception:
                        pass
            self._click_queue.append((screen_x, screen_y, band_path))
            if self._click_extract_busy:
                return
            self._click_extract_busy = True

        def worker():
            try:
                while True:
                    with self._click_queue_lock:
                        if not self._click_queue:
                            self._click_extract_busy = False
                            return
                        sx, sy, bpath = self._click_queue.popleft()

                    try:
                        res = neis_extractor.extract_duty_at_screen_point(
                            sx, sy, pre_captured_band_path=bpath
                        )
                        self.duty_click_extracted.emit(res)
                    except Exception as e:
                        settings.write_debug_log(f"duty_click worker error: {e}")
                        if bpath and os.path.exists(bpath):
                            try:
                                os.remove(bpath)
                            except Exception:
                                pass
                        self.duty_click_extracted.emit({})
            finally:
                with self._click_queue_lock:
                    self._click_extract_busy = False

        threading.Thread(target=worker, daemon=True).start()

    def _verify_item_owner(
        self,
        check_txt: str,
        uia_text: str = "",
        uia_meta: list = None,
        header_cols: dict = None,
        band_text: str = "",
    ) -> tuple:
        """
        UIA DOM(+테이블 헤더 컬럼 좌표)과 OCR 텍스트를 교차 검증하여
        클릭한 행의 신청자(기안자)가 현재 프로그램 사용자 본인인지 엄격히 판별합니다.
        """
        my_name = self.network.name
        user_role = self.network.role
        allow_unnamed = (user_role == "teacher")
        known_names = settings.get_all_known_staff_names()

        has_header_app = bool(isinstance(header_cols, dict) and header_cols.get("applicant_cols"))

        if uia_text or (uia_meta and header_cols):
            u_ok, u_det, u_reason = neis_extractor.verify_duty_owner(
                uia_text,
                my_name,
                known_names=known_names,
                allow_unnamed=allow_unnamed,
                user_role=user_role,
                row_meta=uia_meta,
                header_cols=header_cols,
            )
            # UIA DOM에서 타인 신청자 또는 본인 결재자 전용으로 명확히 판별되면 OCR 결과와 무관하게 즉시 차단
            if not u_ok and u_reason in ("other_applicant", "approver_only"):
                return False, u_det, u_reason

            if u_ok:
                # 헤더의 '신청자/기안자/성명' 컬럼으로 확정 일치한 경우 즉시 승인
                if has_header_app and u_reason == "matched":
                    return True, u_det, u_reason
                # 그 외(헤더 없음 또는 personal_unnamed)에는 전체 행 OCR(band_text/check_txt)과 교차 검증
                cross_txt = band_text or check_txt
                if cross_txt and cross_txt.strip() and cross_txt.strip() != (uia_text or "").strip():
                    c_ok, c_det, c_reason = neis_extractor.verify_duty_owner(
                        cross_txt,
                        my_name,
                        known_names=known_names,
                        allow_unnamed=allow_unnamed,
                        user_role=user_role,
                    )
                    if not c_ok and c_reason in ("other_applicant", "approver_only"):
                        return False, c_det, c_reason
                return True, u_det, u_reason

            # UIA에서 성명 컬럼이 빠져 name_not_found인 경우에만 전체 행 OCR로 보완 판별
            if u_reason == "name_not_found" and check_txt and check_txt.strip() != (uia_text or "").strip():
                return neis_extractor.verify_duty_owner(
                    check_txt,
                    my_name,
                    known_names=known_names,
                    allow_unnamed=allow_unnamed,
                    user_role=user_role,
                )
            return False, u_det, u_reason

        return neis_extractor.verify_duty_owner(
            check_txt,
            my_name,
            known_names=known_names,
            allow_unnamed=allow_unnamed,
            user_role=user_role,
        )

    def _on_duty_click_extracted(self, res: dict):
        if not res:
            return
        parsed_items = res.get("parsed_items") or []
        partial_period = res.get("partial_period")
        raw_text = res.get("raw_text", "")
        uia_text = res.get("uia_text", "")
        uia_meta = res.get("uia_meta")
        header_cols = res.get("header_cols")
        band_text = res.get("band_text", "")

        if parsed_items:
            self._hide_quick_bar()
            self._register_duty_items(
                parsed_items,
                source_label="클릭 자동입력",
                fallback_raw_text=raw_text,
                uia_text=uia_text,
                uia_meta=uia_meta,
                header_cols=header_cols,
                band_text=band_text,
            )
            return

        # 복무 키워드가 없는 행은 명시적 시간(HH:MM)까지 포함되고 본인 소유가 확인될 때만 간편 선택바 표시
        if (
            partial_period
            and partial_period.get("start")
            and partial_period.get("end")
            and partial_period.get("has_explicit_time")
        ):
            check_txt = partial_period.get("raw_line") or raw_text
            if neis_extractor._is_non_duty_excluded_text(check_txt):
                return
            is_owner, _, _ = self._verify_item_owner(
                check_txt,
                uia_text=uia_text,
                uia_meta=uia_meta,
                header_cols=header_cols,
                band_text=band_text,
            )
            if not is_owner:
                return
            self._pending_partial = partial_period
            st_short = partial_period["start"][5:]
            ed_short = partial_period["end"][5:]
            self.quick_lbl.setText(f"📌 기간 인식: {st_short} ~ {ed_short}")
            self.quick_bar.show()

    def _on_clipboard_changed(self):
        if not self.isVisible():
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
            if sig == self._last_clip_sig and (now - self._last_clip_time) < 1.2:
                return

            fmt_txt, parsed, partial_period = neis_extractor.parse_clipboard_duty_html_and_text(html_str, clip_txt)
            if parsed:
                self._last_clip_sig = sig
                self._last_clip_time = now
                self._hide_quick_bar()
                self._register_duty_items(parsed, source_label="Ctrl+C 복사 입력", fallback_raw_text=fmt_txt or clip_txt)
            elif partial_period and partial_period.get("has_explicit_time"):
                check_txt = partial_period.get("raw_line") or fmt_txt or clip_txt
                is_owner, _, _ = self._verify_item_owner(check_txt)
                if not is_owner:
                    return
                self._last_clip_sig = sig
                self._last_clip_time = now
                self._pending_partial = partial_period
                st_short = partial_period["start"][5:]
                ed_short = partial_period["end"][5:]
                self.quick_lbl.setText(f"📌 기간 복사됨: {st_short} ~ {ed_short}")
                self.quick_bar.show()
        except Exception as e:
            settings.write_debug_log(f"duty clipboard error: {e}")

    def _register_duty_items(
        self,
        items: list,
        source_label: str = "클릭 자동입력",
        fallback_raw_text: str = "",
        uia_text: str = "",
        uia_meta: list = None,
        header_cols: dict = None,
        band_text: str = "",
    ):
        if not items:
            return

        # 1) 본인 성명 매칭 엄격 검증 (타인 출장/연가 또는 본인이 결재권자인 항목 원천 차단)
        my_norm = settings.normalize_person_name(self.network.name or "") or (self.network.name or "")
        owner_valid_items = []
        rejected_owner = []
        for it in items:
            check_txt = it.get("owner_check_text") or it.get("raw_line") or fallback_raw_text or ""
            is_owner, detected_name, reason = self._verify_item_owner(
                check_txt,
                uia_text=uia_text,
                uia_meta=uia_meta,
                header_cols=header_cols,
                band_text=band_text,
            )
            if is_owner:
                owner_valid_items.append(it)
            else:
                rejected_owner.append((it, detected_name, reason))

        if not owner_valid_items:
            if rejected_owner:
                _, det_name, reason = rejected_owner[0]
                if det_name and reason == "approver_only":
                    msg = f"🚫 [타인 일정 제외] '{det_name}'님의 복무(본인은 결재권자)이므로 등록하지 않았습니다."
                elif reason == "approver_only":
                    msg = f"🚫 [결재권자 항목 제외] 본인({my_norm})이 신청자가 아닌 결재권자로 확인되어 등록하지 않았습니다."
                elif det_name:
                    msg = f"🚫 [타인 일정 제외] '{det_name}'님의 복무입니다. 본인({my_norm}) 일정만 등록됩니다."
                else:
                    msg = f"🚫 [신청자 미확인] 클릭한 행에서 신청자({my_norm})가 확인되지 않아 등록하지 않았습니다."
                self._set_status(msg, "#FEF3C7", "#B45309", "#FDE68A")
            return

        items = owner_valid_items

        now = time.time()
        sig = "|".join(f"{it['type']}:{it['start']}~{it['end']}" for it in items)
        if sig == self._last_saved_sig and (now - self._last_saved_time) < 2.0:
            return
        self._last_saved_sig = sig
        self._last_saved_time = now

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

        # 단일 일자만 읽혔고 시간·기간 범위·종일 표기가 전혀 없는 경우 (예: 일반 문서함 기안일자만 있는 목록 행)
        needs_time_confirm = (
            len(items) == 1
            and not items[0].get("has_explicit_time", False)
            and not items[0].get("has_explicit_range", False)
            and not items[0].get("is_full_day_explicit", False)
            and items[0]["start"][:10] == items[0]["end"][:10]
        )

        # 마우스 클릭 시 단일 날짜만 있고 시간·기간(~)·종일/반일 표기가 전혀 없는 행은
        # 비복무 문서함 오인식 방지를 위해 자동입력 및 팝업을 차단합니다.
        if source_label == "클릭 자동입력" and needs_time_confirm:
            self._set_status(
                "ℹ️ [시간·기간 미표기 제외] 날짜만 있는 행은 오인식 방지를 위해 자동입력하지 않습니다. 기간·시간이 보이는 행을 클릭해 주세요.",
                "#F1F5F9", "#475569", "#CBD5E1"
            )
            return

        if self.instant_register_check.isChecked() and not needs_time_confirm:
            added_schedules = []
            logged_past_only = []
            already_logged_past = []
            conflicts = []

            for it in items:
                dtype = it["type"]
                raw_label = it.get("raw_label") or ("연가" if dtype == "leave" else "출장")
                raw_line = it.get("raw_line", "")

                # (A) 이미 종료된 과거 일정 -> 복무 누가기록(duty_history)에만 안전하게 누적 저장
                if not it.get("end") or it["end"] <= now_str:
                    saved_rec, is_dup = settings.add_duty_history_record(
                        dtype, it["start"], it["end"], label=raw_label, raw_text=raw_line
                    )
                    if saved_rec:
                        logged_past_only.append(it)
                    elif is_dup:
                        already_logged_past.append(it)
                    continue

                # (B) 현재 진행 중이거나 예정된 일정 -> 활성 스케줄 등록(자동 상태 전환·전파) + 복무 누가기록 자동 저장
                ok, conflict = self.network.add_schedule(dtype, it["start"], it["end"], label=raw_label)
                if ok:
                    added_schedules.append(it)
                elif not (isinstance(conflict, dict) and conflict.get("expired")):
                    # 스케줄은 겹치더라도 누가기록에 아직 없다면 누가기록은 보전하지 않고 중복 안내
                    conflicts.append((it, conflict))

            self.refresh_duty_summary()

            if added_schedules:
                if self.on_schedule_changed:
                    self.on_schedule_changed()
                first = added_schedules[0]
                icon = "💼" if first["type"] == "trip" else "🌸"
                lbl = first.get("raw_label") or ("출장" if first["type"] == "trip" else "연가")
                extra = f" 외 {len(added_schedules) - 1}건" if len(added_schedules) > 1 else ""
                time_note = ""
                if (
                    not first.get("has_explicit_time", True)
                    and first["start"][:10] == first["end"][:10]
                    and not first.get("is_full_day_explicit", False)
                ):
                    time_note = " (시간 미표기→종일 적용, 클릭해 수정 가능)"
                self._set_status(
                    f"✅ [{source_label} 완료] {icon} {lbl} ({first['start'][5:]} ~ {first['end'][5:]}){extra} 누가기록 및 자동 상태표시 등록!{time_note}",
                    "#DCFCE7", "#166534", "#86EFAC"
                )
            elif logged_past_only:
                first = logged_past_only[0]
                icon = "💼" if first["type"] == "trip" else "🌸"
                lbl = first.get("raw_label") or ("출장" if first["type"] == "trip" else "연가")
                hrs = settings.calculate_duty_hours(first["start"], first["end"])
                extra = f" 외 {len(logged_past_only) - 1}건" if len(logged_past_only) > 1 else ""
                self._set_status(
                    f"✅ [복무 누가기록 저장] {icon} {lbl} ({first['start'][5:]} ~ {first['end'][5:]}, {hrs:g}h){extra} 누가기록에 추가됨! (지난 일정)",
                    "#DCFCE7", "#166534", "#86EFAC"
                )
            elif already_logged_past and not conflicts:
                first = already_logged_past[0]
                icon = "💼" if first["type"] == "trip" else "🌸"
                lbl = first.get("raw_label") or ("출장" if first["type"] == "trip" else "연가")
                self._set_status(
                    f"ℹ️ [이미 누가기록됨] {icon} {lbl} ({first['start'][5:]} ~ {first['end'][5:]}) — 이미 복무 누가기록에 저장되어 있습니다.",
                    "#F1F5F9", "#475569", "#CBD5E1"
                )

            if conflicts and not added_schedules and not logged_past_only:
                it, conflict = conflicts[0]
                icon = "💼" if it["type"] == "trip" else "🌸"
                lbl = it.get("raw_label") or ("출장" if it["type"] == "trip" else "연가")
                c_lbl = conflict.get("label") or ("출장" if conflict.get("type") == "trip" else "연가")
                self._set_status(
                    f"🚫 [중복 일정 방지] {icon} {lbl} ({it['start'][5:]} ~ {it['end'][5:]}) — 이미 겹치는 일정이 등록되어 있습니다.",
                    "#FEF3C7", "#B45309", "#FDE68A"
                )
                dlg = ConfirmDialog(
                    "⚠️ 중복 일정 경고",
                    f"선택한 나이스 복무 일정이 기존 일정과 중복(겹침)됩니다.\n\n"
                    f"• 클릭한 일정: {lbl} ({it['start']} ~ {it['end']})\n"
                    f"• 기존 등록 일정: {c_lbl} ({conflict.get('start')} ~ {conflict.get('end')})",
                    ["유지 (등록 취소)", "일정 수정하여 등록 ✏️"],
                    parent=self
                )
                dlg.exec()
                if dlg.clicked_button_index == 1:
                    sdlg = ScheduleDialog(
                        it["type"],
                        network_manager=self.network,
                        start_dt=it["start"],
                        end_dt=it["end"],
                        parent=self
                    )
                    if sdlg.exec() == QDialog.Accepted:
                        self.network.add_schedule(it["type"], sdlg.start_dt, sdlg.end_dt, label=lbl)
                        self.refresh_duty_summary()
                        if self.on_schedule_changed:
                            self.on_schedule_changed()
                        self._set_status(
                            f"✅ [수정 등록 완료] {icon} {lbl} ({sdlg.start_dt[5:]} ~ {sdlg.end_dt[5:]}) 일정이 등록되었습니다!",
                            "#DCFCE7", "#166534", "#86EFAC"
                        )
        else:
            it = items[0]
            dtype = it["type"]
            raw_label = it.get("raw_label") or ("연가" if dtype == "leave" else "출장")
            icon = "💼" if dtype == "trip" else "🌸"
            if needs_time_confirm:
                self._set_status(
                    f"⏰ [{raw_label}] 행에 시간 정보가 없어 확인 창을 열었습니다. 정확한 시간을 확인해 주세요.",
                    "#FEF3C7", "#B45309", "#FDE68A"
                )
            sdlg = ScheduleDialog(
                dtype,
                network_manager=self.network,
                start_dt=it["start"],
                end_dt=it["end"],
                parent=self
            )
            if sdlg.exec() == QDialog.Accepted:
                if sdlg.end_dt > now_str:
                    self.network.add_schedule(dtype, sdlg.start_dt, sdlg.end_dt, label=raw_label)
                else:
                    settings.add_duty_history_record(dtype, sdlg.start_dt, sdlg.end_dt, label=raw_label)
                self.refresh_duty_summary()
                if self.on_schedule_changed:
                    self.on_schedule_changed()
                self._set_status(
                    f"✅ [{source_label} 완료] {icon} {raw_label} ({sdlg.start_dt[5:]} ~ {sdlg.end_dt[5:]}) 누가기록 및 일정이 등록되었습니다!",
                    "#DCFCE7", "#166534", "#86EFAC"
                )


class DutyAdminPanel(QWidget):
    """
    기존 Wizet.exe의 관리자(교장/교감) 복무·기안 관리 화면을 그대로 구현한 패널
    """
    def __init__(self, network_manager, reload_callback=None):
        super().__init__()
        self.network = network_manager
        self.reload_callback = reload_callback
        self.frame = None
        self.status = "present"
        self.previous_status = "present"
        self.teacher_rows = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 8)
        layout.setSpacing(10)

        # 1. 상단 프로필 및 일정/동기화 버튼
        top_row = QHBoxLayout()
        role_title = "교장" if self.network.role == "principal" else "교감"
        self.info_label = QLabel(f"<b>{self.network.name}</b> <font color='#475569'>{role_title}</font>")
        self.info_label.setStyleSheet("font-size: 15px;")
        top_row.addWidget(self.info_label)

        reset_profile_btn = QPushButton("⚙")
        reset_profile_btn.setToolTip("설정 변경")
        reset_profile_btn.setFlat(True)
        reset_profile_btn.setStyleSheet(
            "QPushButton { border: none; background: transparent; font-size: 14px; padding: 2px; color: #475569; }"
            "QPushButton:hover { background: rgba(0,0,0,0.05); border-radius: 4px; }"
        )
        reset_profile_btn.clicked.connect(self.on_reset_profile)
        top_row.addWidget(reset_profile_btn)

        top_row.addStretch()

        sched_mgr_btn = QPushButton("📅 일정 관리")
        sched_mgr_btn.setStyleSheet("QPushButton { font-size: 10px; padding: 2px 6px; height: 22px; border-radius: 4px; }")
        sched_mgr_btn.clicked.connect(self.on_manage_schedules)
        top_row.addWidget(sched_mgr_btn)

        self.sync_btn = QPushButton("🔄 직원상태")
        self.sync_btn.setStyleSheet("QPushButton { font-size: 10px; padding: 2px 6px; height: 22px; border-radius: 4px; }")
        self.sync_btn.clicked.connect(self.on_sync_clicked)
        top_row.addWidget(self.sync_btn)

        layout.addLayout(top_row)

        # 2. 나의 복무 상태 버튼 그룹
        layout.addWidget(QLabel("나의 복무 상태"))
        status_row = QHBoxLayout()
        status_row.setSpacing(6)
        self.status_group = QButtonGroup(self)
        self.status_group.setExclusive(True)
        self.status_buttons = {}

        btn_styles = {
            "present": """
                QPushButton { background-color: rgba(34, 197, 94, 0.1); border: 1px solid rgba(34, 197, 94, 0.25); color: #15803D; border-radius: 6px; font-weight: bold; }
                QPushButton:hover { background-color: rgba(34, 197, 94, 0.18); }
                QPushButton:checked { background-color: #22C55E; border: 1px solid #16A34A; color: #FFFFFF; }
            """,
            "trip": """
                QPushButton { background-color: rgba(59, 130, 246, 0.1); border: 1px solid rgba(59, 130, 246, 0.25); color: #1D4ED8; border-radius: 6px; font-weight: bold; }
                QPushButton:hover { background-color: rgba(59, 130, 246, 0.18); }
                QPushButton:checked { background-color: #3B82F6; border: 1px solid #2563EB; color: #FFFFFF; }
            """,
            "leave": """
                QPushButton { background-color: rgba(217, 70, 239, 0.1); border: 1px solid rgba(217, 70, 239, 0.25); color: #A21CAF; border-radius: 6px; font-weight: bold; }
                QPushButton:hover { background-color: rgba(217, 70, 239, 0.18); }
                QPushButton:checked { background-color: #D946EF; border: 1px solid #C084FC; color: #FFFFFF; }
            """
        }

        for st_key in ("present", "trip", "leave"):
            btn = QPushButton(STATUS_LABELS[st_key])
            btn.setCheckable(True)
            btn.setObjectName(st_key)
            btn.setFixedHeight(30)
            btn.setStyleSheet(btn_styles[st_key])
            btn.clicked.connect(self.on_status_clicked)
            self.status_group.addButton(btn)
            self.status_buttons[st_key] = btn
            status_row.addWidget(btn)

        self.status_buttons["present"].setChecked(True)
        layout.addLayout(status_row)

        # 2-1. 4세대 나이스 출장·연가 마우스 클릭 & Ctrl+C 자동입력 박스
        self.neis_duty_box = NeisDutyCaptureBox(
            self.network,
            on_schedule_changed=self._on_neis_schedule_changed,
            parent=self
        )
        layout.addWidget(self.neis_duty_box)

        self.sched_info_lbl = QLabel("")
        self.sched_info_lbl.setWordWrap(True)
        self.sched_info_lbl.setStyleSheet("color: #A21CAF; font-size: 11px; font-weight: bold;")
        self.sched_info_lbl.hide()
        layout.addWidget(self.sched_info_lbl)

        self.sched_list_title = QLabel("예정된 일정 목록")
        self.sched_list_title.setObjectName("SectionLabel")
        self.sched_list_title.hide()
        layout.addWidget(self.sched_list_title)

        self.sched_list_container = QWidget()
        self.sched_list_layout = QVBoxLayout(self.sched_list_container)
        self.sched_list_layout.setContentsMargins(0, 0, 0, 0)
        self.sched_list_layout.setSpacing(2)
        self.sched_list_container.hide()
        layout.addWidget(self.sched_list_container)

        # 3. 다른 관리자 현황 (교장 <-> 교감)
        other_admin_title = "교감 현황" if self.network.role == "principal" else "교장 현황"
        self.admin_status_title = QLabel(other_admin_title)
        self.admin_status_title.setObjectName("SectionLabel")
        layout.addWidget(self.admin_status_title)

        self.admin_list_layout = QVBoxLayout()
        self.admin_list_layout.setContentsMargins(0, 0, 0, 0)
        self.admin_list_layout.setSpacing(4)
        layout.addLayout(self.admin_list_layout)

        # 4. 접속 직원 현황
        self.list_header = QLabel("접속 직원 현황 (0명)")
        self.list_header.setObjectName("SectionLabel")
        layout.addWidget(self.list_header)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")
        self.scroll.setMinimumHeight(180)

        self.scroll_content = QWidget()
        self.scroll_content.setStyleSheet("background: transparent;")
        self.scroll_layout = QVBoxLayout(self.scroll_content)
        self.scroll_layout.setContentsMargins(0, 0, 0, 0)
        self.scroll_layout.setSpacing(4)
        self.scroll_layout.addStretch()
        self.scroll.setWidget(self.scroll_content)
        layout.addWidget(self.scroll)

        self.network.peers_updated.connect(self.on_peers_updated)
        self.network.draft_status_received.connect(self.on_draft_status_received)
        self.network.status_changed.connect(self.on_local_status_changed)
        self.network.schedules_updated.connect(self._on_schedules_auto_updated)
        self.network.draft_resolve_received.connect(self.on_draft_resolve_received)

        # 30초마다 지나간 날짜·시간의 출장/연가 일정을 자동 정리하고 UI를 최신화
        self._schedule_prune_timer = QTimer(self)
        self._schedule_prune_timer.setInterval(30000)
        self._schedule_prune_timer.timeout.connect(self._prune_and_refresh_schedules)
        self._schedule_prune_timer.start()

        self.network.prune_expired_schedules(emit_signal=False)
        self.check_active_schedule_label()
        self.update_schedule_list_ui()
        self.on_peers_updated(self.network.get_active_peers())

    def set_frame(self, frame):
        self.frame = frame

    def _prune_and_refresh_schedules(self):
        self.network.prune_expired_schedules(emit_signal=False)
        self.check_active_schedule_label()
        self.update_schedule_list_ui()

    def _on_schedules_auto_updated(self):
        self.check_active_schedule_label()
        self.update_schedule_list_ui()
        if self.frame and self.frame.isVisible():
            self.frame.adjustSize()

    def _on_neis_schedule_changed(self):
        active_type = self.network.check_active_schedule()
        if active_type and active_type in self.status_buttons:
            self.status = active_type
            self.previous_status = active_type
            self.status_buttons[active_type].setChecked(True)
        if hasattr(self, "my_status_pill"):
            self._update_my_status_pill(self.network.status)
        self.neis_duty_box.refresh_duty_summary()
        self.check_active_schedule_label()
        self.update_schedule_list_ui()
        if self.frame and self.frame.isVisible():
            self.frame.adjustSize()

    def check_active_schedule_label(self):
        active_type = self.network.check_active_schedule()
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
        if active_type:
            for s in list(self.network.schedules):
                if s.get("start", "") <= now_str < s.get("end", ""):
                    tname = s.get("label") or ("연가" if s.get("type") == "leave" else "출장")
                    self.sched_info_lbl.setText(f"⏰ {tname} 스케줄 자동 적용 중:\n{s.get('start')} ~ {s.get('end')}")
                    self.sched_info_lbl.show()
                    return
        self.sched_info_lbl.hide()

    def update_schedule_list_ui(self):
        self.network.prune_expired_schedules(emit_signal=False)
        while self.sched_list_layout.count():
            item = self.sched_list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        if not self.network.schedules:
            self.sched_list_title.hide()
            self.sched_list_container.hide()
            return

        self.sched_list_title.show()
        self.sched_list_container.show()
        for idx, s in enumerate(self.network.schedules):
            stype = s.get("type", "leave")
            tname = s.get("label") or ("연가" if stype == "leave" else "출장")
            icon = "🌸" if stype == "leave" else "💼"
            st = s.get("start", "")[5:]
            ed = s.get("end", "")[5:]
            btn = QPushButton(f"{icon} {tname}: {st} ~ {ed}")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setStyleSheet("""
                QPushButton {
                    border: none;
                    background: transparent;
                    text-align: left;
                    padding: 3px 6px;
                    border-radius: 4px;
                    font-size: 11px;
                    color: #475569;
                }
                QPushButton:hover {
                    background-color: rgba(0, 0, 0, 0.05);
                    color: #0F172A;
                }
            """)
            btn.clicked.connect(lambda checked=False, i=idx: self.on_schedule_item_clicked(i))
            self.sched_list_layout.addWidget(btn)

    def on_schedule_item_clicked(self, idx: int):
        if idx < 0 or idx >= len(self.network.schedules):
            return
        s = self.network.schedules[idx]
        tname = s.get("label") or ("연가" if s.get("type") == "leave" else "출장")
        dlg = ConfirmDialog(
            "일정 편집/삭제",
            f"선택한 {tname} 일정을 어떻게 처리하시겠습니까?\n기간: {s.get('start')} ~ {s.get('end')}",
            ["일정 수정 ✏️", "일정 삭제 🗑️", "취소"],
            parent=self
        )
        dlg.exec()
        if dlg.clicked_button_index == 0:
            sdlg = ScheduleDialog(
                s.get("type", "leave"),
                network_manager=self.network,
                ignore_idx=idx,
                start_dt=s.get("start"),
                end_dt=s.get("end"),
                parent=self
            )
            if sdlg.exec() == QDialog.Accepted:
                updated = {
                    "type": s.get("type", "leave"),
                    "start": sdlg.start_dt,
                    "end": sdlg.end_dt
                }
                if s.get("label"):
                    updated["label"] = s.get("label")
                with self.network.lock:
                    if 0 <= idx < len(self.network.schedules):
                        self.network.schedules[idx] = updated
                    kept, _ = settings.prune_expired_schedules(self.network.schedules)
                    self.network.schedules = kept
                    sched_snapshot = list(self.network.schedules)
                settings.save_settings_dict({"schedules": sched_snapshot})
                self.network.check_status_and_update()
                self.check_active_schedule_label()
                self.update_schedule_list_ui()
        elif dlg.clicked_button_index == 1:
            self.network.remove_schedule(idx)
            self.check_active_schedule_label()
            self.update_schedule_list_ui()

    def on_status_clicked(self):
        checked = self.status_group.checkedButton()
        if not checked:
            return
        st_key = checked.objectName()
        if st_key in ("leave", "trip"):
            sdlg = ScheduleDialog(st_key, network_manager=self.network, parent=self)
            if sdlg.exec() == QDialog.Accepted:
                self.network.add_schedule(st_key, sdlg.start_dt, sdlg.end_dt)
            else:
                if self.previous_status in self.status_buttons:
                    self.status_buttons[self.previous_status].setChecked(True)
                return
        self.status = st_key
        self.previous_status = st_key
        if hasattr(self, "my_status_pill"):
            self._update_my_status_pill(st_key)
        self.neis_duty_box.refresh_duty_summary()
        self.check_active_schedule_label()
        self.update_schedule_list_ui()
        self.network.update_status(st_key)

    def on_manage_schedules(self):
        dlg = ScheduleManagerDialog(self.network, parent=self)
        dlg.exec()
        self.neis_duty_box.refresh_duty_summary()
        self.check_active_schedule_label()
        self.update_schedule_list_ui()

    def on_sync_clicked(self):
        self.network.send_query_broadcast()
        self.sync_btn.setEnabled(False)
        self.sync_btn.setText("🔄 조회중...")
        QTimer.singleShot(2000, lambda: (self.sync_btn.setEnabled(True), self.sync_btn.setText("🔄 직원상태")))

    def on_local_status_changed(self, new_status: str):
        self.status = new_status
        self.previous_status = new_status
        if new_status in self.status_buttons:
            self.status_buttons[new_status].setChecked(True)
        if hasattr(self, "my_status_pill"):
            self._update_my_status_pill(new_status)
        self.check_active_schedule_label()
        self.update_schedule_list_ui()

    def on_peers_updated(self, peers: list):
        # 1) 관리자 현황 업데이트
        while self.admin_list_layout.count():
            item = self.admin_list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        target_admin_role = "vice_principal" if self.network.role == "principal" else "principal"
        admins = [p for p in peers if p.get("role") == target_admin_role]
        if not admins:
            empty = QLabel("접속된 관리자가 없습니다.")
            empty.setStyleSheet("color: #64748B; font-style: italic;")
            self.admin_list_layout.addWidget(empty)
        else:
            for adm in admins:
                row = QFrame()
                row.setObjectName("PeerRow")
                row.setFixedHeight(28)
                h = QHBoxLayout(row)
                h.setContentsMargins(10, 2, 10, 2)
                rlabel = "교장" if adm.get("role") == "principal" else "교감"
                off_tag = " (스케줄)" if adm.get("offline") else ""
                sched_txt = get_active_schedule_text(adm.get("schedules", []))
                sched_html = f" <font color='#A21CAF' size='2'><b>{sched_txt}</b></font>" if sched_txt else ""
                lbl = QLabel(f"<b>{adm['name']}</b> <font color='#475569'>{rlabel}{off_tag}</font>{sched_html}")
                lbl.setStyleSheet("font-size: 11px;")
                h.addWidget(lbl)
                h.addStretch()

                st_key = adm.get("status", "present")
                pill = QLabel(STATUS_LABELS.get(st_key, "재석"))
                pill.setAlignment(Qt.AlignCenter)
                pill.setFixedSize(46, 18)
                col = STATUS_COLORS.get(st_key, "#22C55E")
                pill.setStyleSheet(f"background-color: {col}22; border: 1px solid {col}55; color: {col}; font-weight: bold; border-radius: 9px; font-size: 10px;")
                h.addWidget(pill)
                self.admin_list_layout.addWidget(row)

        # 2) 교직원 현황 업데이트
        teachers = [p for p in peers if p.get("role") == "teacher"]
        self.list_header.setText(f"접속 직원 현황 ({len(teachers)}명)")

        while self.scroll_layout.count() > 1:
            item = self.scroll_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        for idx, t in enumerate(teachers):
            row = self.create_teacher_row(t)
            self.scroll_layout.insertWidget(idx, row)

    def create_teacher_row(self, peer_info: dict) -> QFrame:
        tname = peer_info.get("name", "")
        row = QFrame()
        row.setObjectName("PeerRow")
        row.setFixedHeight(30)
        h = QHBoxLayout(row)
        h.setContentsMargins(8, 0, 8, 0)
        h.setSpacing(6)

        off_tag = " (스케줄)" if peer_info.get("offline") else ""
        sched_txt = get_active_schedule_text(peer_info.get("schedules", []))
        sched_html = f" <font color='#A21CAF' size='2'><b>{sched_txt}</b></font>" if sched_txt else ""
        name_lbl = QLabel(f"<b>{tname}{off_tag}</b>{sched_html}")
        name_lbl.setStyleSheet("font-size: 11px; min-width: 65px;")
        if peer_info.get("schedule_text"):
            name_lbl.setToolTip(f"스케줄 기간: {peer_info['schedule_text']}")
        elif sched_txt:
            name_lbl.setToolTip(f"적용 중인 복무 일정: {sched_txt}")
        h.addWidget(name_lbl)
        h.addStretch()

        st_key = peer_info.get("status", "present")
        pill = QLabel(STATUS_LABELS.get(st_key, "재석"))
        pill.setAlignment(Qt.AlignCenter)
        pill.setFixedSize(44, 18)
        col = STATUS_COLORS.get(st_key, "#22C55E")
        pill.setStyleSheet(f"background-color: {col}22; border: 1px solid {col}55; color: {col}; font-weight: bold; border-radius: 9px; font-size: 9px;")
        h.addWidget(pill)

        draft_btn = QPushButton()
        draft_btn.setFixedSize(68, 20)
        self.update_draft_button(draft_btn, peer_info.get("draft_status", "none"))
        draft_btn.clicked.connect(lambda checked=False, n=tname: self.on_draft_btn_clicked(n))
        h.addWidget(draft_btn)

        req_btn = QPushButton("기안 요청")
        req_btn.setFixedSize(58, 20)
        req_btn.setStyleSheet("""
            QPushButton {
                background-color: #E0F2FE;
                border: 1px solid #BAE6FD;
                color: #0369A1;
                border-radius: 4px;
                font-size: 9px;
                font-weight: bold;
                padding: 0px 2px;
            }
            QPushButton:hover {
                background-color: #BAE6FD;
            }
        """)
        req_btn.clicked.connect(lambda checked=False, n=tname: self.on_request_btn_clicked(n))
        h.addWidget(req_btn)

        return row

    def update_draft_button(self, btn: QPushButton, draft_status: str):
        btn.setText(DRAFT_LABELS.get(draft_status, "기안 없음"))
        if draft_status == "none":
            btn.setEnabled(False)
            btn.setStyleSheet("background-color: rgba(0,0,0,0.03); border: 1px solid rgba(0,0,0,0.08); color: #64748B; border-radius: 4px; font-size: 9px; padding: 0px 2px;")
        elif draft_status == "submitted":
            btn.setEnabled(True)
            btn.setStyleSheet("background-color: #EF4444; border: 1px solid #DC2626; color: #FFFFFF; font-weight: bold; border-radius: 4px; font-size: 9px; padding: 0px 2px;")
        elif draft_status == "reviewed":
            if self.network.role == "principal":
                btn.setEnabled(True)
                btn.setStyleSheet("background-color: #EAB308; border: 1px solid #CA8A04; color: #FFFFFF; font-weight: bold; border-radius: 4px; font-size: 9px; padding: 0px 2px;")
            else:
                btn.setEnabled(False)
                btn.setStyleSheet("background-color: rgba(234,179,8,0.1); border: 1px solid rgba(234,179,8,0.25); color: #A16207; font-weight: bold; border-radius: 4px; font-size: 9px; padding: 0px 2px;")
        elif draft_status == "approved":
            btn.setEnabled(False)
            btn.setStyleSheet("background-color: rgba(34,197,94,0.1); border: 1px solid rgba(34,197,94,0.25); color: #15803D; font-weight: bold; border-radius: 4px; font-size: 9px; padding: 0px 2px;")

    def on_draft_btn_clicked(self, teacher_name: str):
        for p in self.network.peers.values():
            if p.get("name") == teacher_name:
                dstatus = p.get("draft_status", "none")
                if dstatus == "submitted":
                    action = "review" if self.network.role == "vice_principal" else "approve"
                    self.network.send_action_to_all(teacher_name, action)
                elif dstatus == "reviewed" and self.network.role == "principal":
                    self.network.send_action_to_all(teacher_name, "approve")
                break

    def on_draft_status_received(self, target_teacher: str, action: str):
        self.on_peers_updated(self.network.get_active_peers())

    def on_reset_profile(self):
        dlg = RoleDialog(self)
        if dlg.exec() == QDialog.Accepted:
            if self.frame:
                self.frame.bypass_confirm = True
            settings.restart_program()

    def on_request_btn_clicked(self, teacher_name: str):
        txt, ok = QInputDialog.getText(self, "기안 요청", f"'{teacher_name}' 교사에게 보낼 기안 요청 메시지를 입력하세요:")
        if ok and txt.strip():
            self.network.send_draft_request(teacher_name, txt.strip())
            QMessageBox.information(self, "기안 요청 완료", f"'{teacher_name}' 교사에게 기안 요청을 전송했습니다.")

    def on_draft_resolve_received(self, teacher_name: str, resolved_msg: str):
        QMessageBox.information(
            self,
            "기안 해결 알림",
            f"[{teacher_name}] 교사가 아래의 기안 요청을 해결하고 기안을 상신했습니다.\n\n요청 내용:\n{resolved_msg}"
        )


class DutyTeacherPanel(QWidget):
    """
    기존 Wizet.exe의 교사(직원) 복무·기안 화면을 그대로 구현한 패널
    """
    def __init__(self, network_manager, reload_callback=None):
        super().__init__()
        self.network = network_manager
        self.reload_callback = reload_callback
        self.frame = None
        self.status = "present"
        self.previous_status = "present"

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 8)
        layout.setSpacing(10)

        top_row = QHBoxLayout()
        self.info_label = QLabel(f"<b>{self.network.name}</b> <font color='#475569'>교사</font>")
        self.info_label.setStyleSheet("font-size: 15px;")
        top_row.addWidget(self.info_label)

        self.my_status_pill = QLabel("재석")
        self.my_status_pill.setAlignment(Qt.AlignCenter)
        self.my_status_pill.setFixedSize(40, 18)
        top_row.addWidget(self.my_status_pill)

        reset_profile_btn = QPushButton("⚙")
        reset_profile_btn.setToolTip("설정 변경")
        reset_profile_btn.setFlat(True)
        reset_profile_btn.setStyleSheet(
            "QPushButton { border: none; background: transparent; font-size: 14px; padding: 2px; color: #475569; }"
            "QPushButton:hover { background: rgba(0,0,0,0.05); border-radius: 4px; }"
        )
        reset_profile_btn.clicked.connect(self.on_reset_profile)
        top_row.addWidget(reset_profile_btn)

        top_row.addStretch()

        sched_mgr_btn = QPushButton("📅 일정 관리")
        sched_mgr_btn.setStyleSheet("QPushButton { font-size: 10px; padding: 2px 6px; height: 22px; border-radius: 4px; }")
        sched_mgr_btn.clicked.connect(self.on_manage_schedules)
        top_row.addWidget(sched_mgr_btn)

        self.sync_btn = QPushButton("🔄 직원상태")
        self.sync_btn.setStyleSheet("QPushButton { font-size: 10px; padding: 2px 6px; height: 22px; border-radius: 4px; }")
        self.sync_btn.clicked.connect(self.on_sync_clicked)
        top_row.addWidget(self.sync_btn)

        layout.addLayout(top_row)

        layout.addWidget(QLabel("나의 복무 상태"))
        status_row = QHBoxLayout()
        status_row.setSpacing(4)
        self.status_group = QButtonGroup(self)
        self.status_group.setExclusive(True)
        self.status_buttons = {}

        btn_styles = {
            "present": "QPushButton { background-color: rgba(34, 197, 94, 0.1); border: 1px solid rgba(34, 197, 94, 0.25); color: #15803D; border-radius: 6px; font-weight: bold; padding: 4px; } QPushButton:checked { background-color: #22C55E; border: 1px solid #16A34A; color: #FFFFFF; }",
            "busy": "QPushButton { background-color: rgba(234, 179, 8, 0.1); border: 1px solid rgba(234, 179, 8, 0.25); color: #A16207; border-radius: 6px; font-weight: bold; padding: 4px; } QPushButton:checked { background-color: #EAB308; border: 1px solid #CA8A04; color: #FFFFFF; }",
            "absent": "QPushButton { background-color: rgba(239, 68, 68, 0.1); border: 1px solid rgba(239, 68, 68, 0.25); color: #B91C1C; border-radius: 6px; font-weight: bold; padding: 4px; } QPushButton:checked { background-color: #EF4444; border: 1px solid #DC2626; color: #FFFFFF; }",
            "trip": "QPushButton { background-color: rgba(59, 130, 246, 0.1); border: 1px solid rgba(59, 130, 246, 0.25); color: #1D4ED8; border-radius: 6px; font-weight: bold; padding: 4px; } QPushButton:checked { background-color: #3B82F6; border: 1px solid #2563EB; color: #FFFFFF; }",
            "leave": "QPushButton { background-color: rgba(217, 70, 239, 0.1); border: 1px solid rgba(217, 70, 239, 0.25); color: #A21CAF; border-radius: 6px; font-weight: bold; padding: 4px; } QPushButton:checked { background-color: #D946EF; border: 1px solid #C084FC; color: #FFFFFF; }"
        }

        for st_key in ("present", "busy", "absent", "trip", "leave"):
            btn = QPushButton(STATUS_LABELS[st_key])
            btn.setCheckable(True)
            btn.setObjectName(st_key)
            btn.setFixedHeight(30)
            btn.setStyleSheet(btn_styles[st_key])
            btn.clicked.connect(self.on_status_clicked)
            self.status_group.addButton(btn)
            self.status_buttons[st_key] = btn
            status_row.addWidget(btn)

        self.status_buttons["present"].setChecked(True)
        layout.addLayout(status_row)

        # 2-1. 4세대 나이스 출장·연가 마우스 클릭 & Ctrl+C 자동입력 박스
        self.neis_duty_box = NeisDutyCaptureBox(
            self.network,
            on_schedule_changed=self._on_neis_schedule_changed,
            parent=self
        )
        layout.addWidget(self.neis_duty_box)

        self.sched_info_lbl = QLabel("")
        self.sched_info_lbl.setWordWrap(True)
        self.sched_info_lbl.setStyleSheet("color: #A21CAF; font-size: 11px; font-weight: bold;")
        self.sched_info_lbl.hide()
        layout.addWidget(self.sched_info_lbl)

        self.sched_list_title = QLabel("예정된 일정 목록")
        self.sched_list_title.setObjectName("SectionLabel")
        self.sched_list_title.hide()
        layout.addWidget(self.sched_list_title)

        self.sched_list_container = QWidget()
        self.sched_list_layout = QVBoxLayout(self.sched_list_container)
        self.sched_list_layout.setContentsMargins(0, 0, 0, 0)
        self.sched_list_layout.setSpacing(2)
        self.sched_list_container.hide()
        layout.addWidget(self.sched_list_container)

        # 기안 결재 정보
        layout.addWidget(QLabel("기안 결재 정보"))
        self.submit_btn = QPushButton("기안 상신")
        self.submit_btn.setFixedHeight(32)
        self.submit_btn.clicked.connect(self.on_submit_draft)
        layout.addWidget(self.submit_btn)

        # 기안 요청 현황
        req_header = QHBoxLayout()
        req_lbl = QLabel("기안 요청 현황")
        req_lbl.setStyleSheet("font-weight: bold;")
        req_header.addWidget(req_lbl)
        self.led_indicator = QLabel()
        self.led_indicator.setFixedSize(10, 10)
        self.led_indicator.setStyleSheet("background-color: #22C55E; border-radius: 5px;")
        req_header.addWidget(self.led_indicator)
        req_header.addStretch()
        layout.addLayout(req_header)

        self.request_list_layout = QVBoxLayout()
        self.request_list_layout.setContentsMargins(0, 0, 0, 0)
        self.request_list_layout.setSpacing(2)
        layout.addLayout(self.request_list_layout)

        # 관리자 현황
        layout.addWidget(QLabel("관리자 현황"))
        self.admin_list_layout = QVBoxLayout()
        self.admin_list_layout.setContentsMargins(0, 0, 0, 0)
        self.admin_list_layout.setSpacing(4)
        layout.addLayout(self.admin_list_layout)

        # 동료 교직원 출장·연가 현황 (출장/연가 중인 동료가 있을 때만 자동 표시)
        self.colleague_duty_title = QLabel("동료 출장·연가 현황")
        self.colleague_duty_title.setObjectName("SectionLabel")
        self.colleague_duty_title.hide()
        layout.addWidget(self.colleague_duty_title)

        self.colleague_duty_container = QWidget()
        self.colleague_duty_layout = QVBoxLayout(self.colleague_duty_container)
        self.colleague_duty_layout.setContentsMargins(0, 0, 0, 0)
        self.colleague_duty_layout.setSpacing(4)
        self.colleague_duty_container.hide()
        layout.addWidget(self.colleague_duty_container)

        self.network.draft_status_received.connect(self.on_network_draft_action)
        self.network.peers_updated.connect(self.on_peers_updated)
        self.network.status_changed.connect(self.on_local_status_changed)
        self.network.schedules_updated.connect(self._on_schedules_auto_updated)
        self.network.draft_request_received.connect(self.on_draft_request_received)

        # 30초마다 지나간 날짜·시간의 출장/연가 일정을 자동 정리하고 UI를 최신화
        self._schedule_prune_timer = QTimer(self)
        self._schedule_prune_timer.setInterval(30000)
        self._schedule_prune_timer.timeout.connect(self._prune_and_refresh_schedules)
        self._schedule_prune_timer.start()

        self.network.prune_expired_schedules(emit_signal=False)
        self._update_my_status_pill(self.network.status)
        if self.network.status in self.status_buttons:
            self.status = self.network.status
            self.previous_status = self.network.status
            self.status_buttons[self.network.status].setChecked(True)
        self.update_draft_ui()
        self.update_draft_requests_ui()
        self.check_active_schedule_label()
        self.update_schedule_list_ui()
        self.on_peers_updated(self.network.get_active_peers())

    def _update_my_status_pill(self, st_key: str):
        col = STATUS_COLORS.get(st_key, "#22C55E")
        self.my_status_pill.setText(STATUS_LABELS.get(st_key, "재석"))
        self.my_status_pill.setStyleSheet(
            f"background-color: {col}22; border: 1px solid {col}55; color: {col}; font-weight: bold; border-radius: 9px; font-size: 9.5px;"
        )

    def set_frame(self, frame):
        self.frame = frame

    def _prune_and_refresh_schedules(self):
        self.network.prune_expired_schedules(emit_signal=False)
        self.check_active_schedule_label()
        self.update_schedule_list_ui()

    def _on_schedules_auto_updated(self):
        self.check_active_schedule_label()
        self.update_schedule_list_ui()
        if self.frame and self.frame.isVisible():
            self.frame.adjustSize()

    def _on_neis_schedule_changed(self):
        active_type = self.network.check_active_schedule()
        if active_type and active_type in self.status_buttons:
            self.status = active_type
            self.previous_status = active_type
            self.status_buttons[active_type].setChecked(True)
        if hasattr(self, "my_status_pill"):
            self._update_my_status_pill(self.network.status)
        self.neis_duty_box.refresh_duty_summary()
        self.check_active_schedule_label()
        self.update_schedule_list_ui()
        if self.frame and self.frame.isVisible():
            self.frame.adjustSize()

    def check_active_schedule_label(self):
        active_type = self.network.check_active_schedule()
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
        if active_type:
            for s in list(self.network.schedules):
                if s.get("start", "") <= now_str < s.get("end", ""):
                    tname = s.get("label") or ("연가" if s.get("type") == "leave" else "출장")
                    self.sched_info_lbl.setText(f"⏰ {tname} 스케줄 자동 적용 중:\n{s.get('start')} ~ {s.get('end')}")
                    self.sched_info_lbl.show()
                    return
        self.sched_info_lbl.hide()

    def update_schedule_list_ui(self):
        self.network.prune_expired_schedules(emit_signal=False)
        while self.sched_list_layout.count():
            item = self.sched_list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        if not self.network.schedules:
            self.sched_list_title.hide()
            self.sched_list_container.hide()
            return

        self.sched_list_title.show()
        self.sched_list_container.show()
        for idx, s in enumerate(self.network.schedules):
            stype = s.get("type", "leave")
            tname = s.get("label") or ("연가" if stype == "leave" else "출장")
            icon = "🌸" if stype == "leave" else "💼"
            st = s.get("start", "")[5:]
            ed = s.get("end", "")[5:]
            btn = QPushButton(f"{icon} {tname}: {st} ~ {ed}")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setStyleSheet("""
                QPushButton { border: none; background: transparent; text-align: left; padding: 3px 6px; border-radius: 4px; font-size: 11px; color: #475569; }
                QPushButton:hover { background-color: rgba(0, 0, 0, 0.05); color: #0F172A; }
            """)
            btn.clicked.connect(lambda checked=False, i=idx: self.on_schedule_item_clicked(i))
            self.sched_list_layout.addWidget(btn)

    def on_schedule_item_clicked(self, idx: int):
        if idx < 0 or idx >= len(self.network.schedules):
            return
        s = self.network.schedules[idx]
        tname = s.get("label") or ("연가" if s.get("type") == "leave" else "출장")
        dlg = ConfirmDialog(
            "일정 편집/삭제",
            f"선택한 {tname} 일정을 어떻게 처리하시겠습니까?\n기간: {s.get('start')} ~ {s.get('end')}",
            ["일정 수정 ✏️", "일정 삭제 🗑️", "취소"],
            parent=self
        )
        dlg.exec()
        if dlg.clicked_button_index == 0:
            sdlg = ScheduleDialog(s.get("type", "leave"), network_manager=self.network, ignore_idx=idx, start_dt=s.get("start"), end_dt=s.get("end"), parent=self)
            if sdlg.exec() == QDialog.Accepted:
                updated = {"type": s.get("type", "leave"), "start": sdlg.start_dt, "end": sdlg.end_dt}
                if s.get("label"):
                    updated["label"] = s.get("label")
                with self.network.lock:
                    if 0 <= idx < len(self.network.schedules):
                        self.network.schedules[idx] = updated
                    kept, _ = settings.prune_expired_schedules(self.network.schedules)
                    self.network.schedules = kept
                    sched_snapshot = list(self.network.schedules)
                settings.save_settings_dict({"schedules": sched_snapshot})
                self.network.check_status_and_update()
                self.check_active_schedule_label()
                self.update_schedule_list_ui()
        elif dlg.clicked_button_index == 1:
            self.network.remove_schedule(idx)
            self.check_active_schedule_label()
            self.update_schedule_list_ui()

    def on_status_clicked(self):
        checked = self.status_group.checkedButton()
        if not checked:
            return
        st_key = checked.objectName()
        if st_key in ("leave", "trip"):
            sdlg = ScheduleDialog(st_key, network_manager=self.network, parent=self)
            if sdlg.exec() == QDialog.Accepted:
                self.network.add_schedule(st_key, sdlg.start_dt, sdlg.end_dt)
            else:
                if self.previous_status in self.status_buttons:
                    self.status_buttons[self.previous_status].setChecked(True)
                return
        self.status = st_key
        self.previous_status = st_key
        if hasattr(self, "my_status_pill"):
            self._update_my_status_pill(st_key)
        self.neis_duty_box.refresh_duty_summary()
        self.check_active_schedule_label()
        self.update_schedule_list_ui()
        self.network.update_status(st_key)

    def on_manage_schedules(self):
        dlg = ScheduleManagerDialog(self.network, parent=self)
        dlg.exec()
        self.neis_duty_box.refresh_duty_summary()
        self.check_active_schedule_label()
        self.update_schedule_list_ui()

    def on_sync_clicked(self):
        self.network.send_query_broadcast()
        self.sync_btn.setEnabled(False)
        self.sync_btn.setText("🔄 조회중...")
        QTimer.singleShot(2000, lambda: (self.sync_btn.setEnabled(True), self.sync_btn.setText("🔄 직원상태")))

    def on_local_status_changed(self, new_status: str):
        self.status = new_status
        self.previous_status = new_status
        if new_status in self.status_buttons:
            self.status_buttons[new_status].setChecked(True)
        if hasattr(self, "my_status_pill"):
            self._update_my_status_pill(new_status)
        self.check_active_schedule_label()
        self.update_schedule_list_ui()

    def on_submit_draft(self):
        if self.network.draft_status == "none":
            self.network.send_action_to_all(self.network.name, "submit")
        else:
            self.network.send_action_to_all(self.network.name, "none")
        self.update_draft_ui()

    def on_network_draft_action(self, target_teacher: str, action: str):
        if target_teacher == self.network.name:
            self.update_draft_ui()

    def update_draft_ui(self):
        ds = self.network.draft_status
        if ds == "none":
            self.submit_btn.setText("기안 상신")
            self.submit_btn.setStyleSheet("")
            self.submit_btn.setToolTip("클릭하여 결재 기안을 상신합니다.")
        elif ds == "submitted":
            self.submit_btn.setText("상신 취소 (결재 대기)")
            self.submit_btn.setStyleSheet("QPushButton { background-color: #EF4444; border: 1px solid #DC2626; color: #FFFFFF; font-weight: bold; }")
            self.submit_btn.setToolTip("관리자의 결재를 대기 중입니다. 클릭하면 상신을 취소하고 회수합니다.")
        elif ds == "reviewed":
            self.submit_btn.setText("상신 취소 (검토 완료)")
            self.submit_btn.setStyleSheet("QPushButton { background-color: #EAB308; border: 1px solid #CA8A04; color: #FFFFFF; font-weight: bold; }")
            self.submit_btn.setToolTip("교감의 검토가 완료되었습니다. 클릭하면 상신을 취소하고 회수합니다.")
        elif ds == "approved":
            self.submit_btn.setText("결재 완료 ✓ (회수)")
            self.submit_btn.setStyleSheet("QPushButton { background-color: #22C55E; border: 1px solid #16A34A; color: #FFFFFF; font-weight: bold; }")
            self.submit_btn.setToolTip("결재 완료되었습니다. 클릭하면 상태를 초기화하고 기안 상신 상태로 돌아갑니다.")

    def on_peers_updated(self, peers: list):
        while self.admin_list_layout.count():
            item = self.admin_list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        admins = [p for p in peers if p.get("role") in ("principal", "vice_principal")]
        if not admins:
            empty = QLabel("접속된 관리자가 없습니다.")
            empty.setStyleSheet("color: #64748B; font-style: italic;")
            self.admin_list_layout.addWidget(empty)
        else:
            for adm in admins:
                row = QFrame()
                row.setObjectName("PeerRow")
                row.setFixedHeight(28)
                h = QHBoxLayout(row)
                h.setContentsMargins(10, 2, 10, 2)
                rlabel = "교장" if adm.get("role") == "principal" else "교감"
                off_tag = " (스케줄)" if adm.get("offline") else ""
                sched_txt = get_active_schedule_text(adm.get("schedules", []))
                sched_html = f" <font color='#A21CAF' size='2'><b>{sched_txt}</b></font>" if sched_txt else ""
                lbl = QLabel(f"<b>{adm['name']}</b> <font color='#475569'>{rlabel}{off_tag}</font>{sched_html}")
                lbl.setStyleSheet("font-size: 11px;")
                h.addWidget(lbl)
                h.addStretch()

                st_key = adm.get("status", "present")
                pill = QLabel(STATUS_LABELS.get(st_key, "재석"))
                pill.setAlignment(Qt.AlignCenter)
                pill.setFixedSize(46, 18)
                col = STATUS_COLORS.get(st_key, "#22C55E")
                pill.setStyleSheet(f"background-color: {col}22; border: 1px solid {col}55; color: {col}; font-weight: bold; border-radius: 9px; font-size: 10px;")
                h.addWidget(pill)
                self.admin_list_layout.addWidget(row)

        # 동료 교직원 중 출장·연가 중인 인원 자동 표시
        while self.colleague_duty_layout.count():
            item = self.colleague_duty_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        away_colleagues = [
            p for p in peers
            if p.get("role") == "teacher"
            and p.get("name") != self.network.name
            and p.get("status") in ("trip", "leave")
        ]
        if not away_colleagues:
            self.colleague_duty_title.hide()
            self.colleague_duty_container.hide()
        else:
            self.colleague_duty_title.setText(f"동료 출장·연가 현황 ({len(away_colleagues)}명)")
            self.colleague_duty_title.show()
            self.colleague_duty_container.show()
            for col_p in away_colleagues:
                row = QFrame()
                row.setObjectName("PeerRow")
                row.setFixedHeight(26)
                h = QHBoxLayout(row)
                h.setContentsMargins(8, 2, 8, 2)
                off_tag = " (스케줄)" if col_p.get("offline") else ""
                sched_txt = get_active_schedule_text(col_p.get("schedules", []))
                sched_html = f" <font color='#A21CAF' size='2'><b>{sched_txt}</b></font>" if sched_txt else ""
                lbl = QLabel(f"<b>{col_p['name']}</b><font color='#64748B'>{off_tag}</font>{sched_html}")
                lbl.setStyleSheet("font-size: 11px;")
                h.addWidget(lbl)
                h.addStretch()

                st_key = col_p.get("status", "trip")
                pill = QLabel(STATUS_LABELS.get(st_key, "출장"))
                pill.setAlignment(Qt.AlignCenter)
                pill.setFixedSize(42, 18)
                col = STATUS_COLORS.get(st_key, "#3B82F6")
                pill.setStyleSheet(f"background-color: {col}22; border: 1px solid {col}55; color: {col}; font-weight: bold; border-radius: 9px; font-size: 9.5px;")
                h.addWidget(pill)
                self.colleague_duty_layout.addWidget(row)

    def on_reset_profile(self):
        dlg = RoleDialog(self)
        if dlg.exec() == QDialog.Accepted:
            if self.frame:
                self.frame.bypass_confirm = True
            settings.restart_program()

    def update_draft_requests_ui(self):
        while self.request_list_layout.count():
            item = self.request_list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        app_settings = settings.load_settings()
        reqs = app_settings.get("draft_requests", [])
        has_unresolved = any(not r.get("resolved", False) for r in reqs)
        self.led_indicator.setStyleSheet(
            "background-color: #EF4444; border-radius: 5px;" if has_unresolved else "background-color: #22C55E; border-radius: 5px;"
        )

        for idx, r in reversed(list(enumerate(reqs))):
            resolved = r.get("resolved", False)
            sender = r.get("sender", "관리자")
            msg = r.get("message", "")
            short_msg = (msg[:15] + "...") if len(msg) > 15 else msg
            icon = "🟢" if resolved else "🔴"
            btn = QPushButton(f"{icon} [{sender}] {short_msg} ({r.get('timestamp', '')})")
            btn.setCursor(Qt.PointingHandCursor)
            if resolved:
                btn.setStyleSheet("QPushButton { border: none; background: transparent; text-align: left; padding: 3px 6px; font-size: 11px; color: #94A3B8; text-decoration: line-through; }")
            else:
                btn.setStyleSheet("QPushButton { border: none; background: transparent; text-align: left; padding: 3px 6px; font-size: 11px; color: #EF4444; font-weight: bold; }")
            btn.clicked.connect(lambda checked=False, i=idx: self.on_request_item_clicked(i))
            self.request_list_layout.addWidget(btn)

    def on_draft_request_received(self, sender_name: str, message: str, timestamp: str):
        self.update_draft_requests_ui()
        QMessageBox.information(self, "기안 요청 수신", f"관리자 {sender_name}님으로부터 기안 요청이 도착했습니다:\n\n{message}")

    def on_request_item_clicked(self, idx: int):
        app_settings = settings.load_settings()
        reqs = app_settings.get("draft_requests", [])
        if idx < 0 or idx >= len(reqs):
            return
        r = reqs[idx]
        if not r.get("resolved", False):
            dlg = ConfirmDialog(
                "기안 요청 상세",
                f"보낸 사람: {r.get('sender', '관리자')}\n시간: {r.get('timestamp', '')}\n\n요청 내용:\n{r.get('message', '')}",
                ["해결 및 기안 상신 📑", "닫기"],
                parent=self
            )
            dlg.exec()
            if dlg.clicked_button_index == 0:
                reqs[idx]["resolved"] = True
                settings.save_settings_dict({"draft_requests": reqs})
                self.network.update_draft_status("submitted")
                self.network.send_action_to_all(self.network.name, "submit")
                self.network.send_resolve_feedback(r.get("message", ""))
                self.update_draft_requests_ui()
                self.update_draft_ui()
                QMessageBox.information(self, "해결 완료", "기안이 상신되었으며 해결 피드백을 전송했습니다.")
        else:
            QMessageBox.information(
                self,
                "기안 요청 상세 (해결됨)",
                f"보낸 사람: {r.get('sender', '관리자')}\n시간: {r.get('timestamp', '')}\n상태: 해결 완료 ✓\n\n요청 내용:\n{r.get('message', '')}"
            )
