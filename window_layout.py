import sys
import time
import ctypes
from ctypes import wintypes
import webbrowser
from typing import Optional, Tuple, List, Set

from PySide6.QtCore import QObject, QTimer

# 지원 브라우저 실행 파일 목록 (소문자 비교)
BROWSER_PROCESS_NAMES: Set[str] = {
    "msedge.exe",
    "chrome.exe",
    "whale.exe",
    "firefox.exe",
    "brave.exe",
    "opera.exe",
    "vivaldi.exe",
    "arc.exe",
    "iexplore.exe",
}

# Win32 상수
GW_OWNER = 4
GWL_STYLE = -16
GWL_EXSTYLE = -20

WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000

SW_RESTORE = 9
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020

MONITOR_DEFAULTTONEAREST = 2
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
VK_LBUTTON = 0x01

DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14

EVENT_SYSTEM_FOREGROUND = 0x0003
EVENT_SYSTEM_MOVESIZEEND = 0x000B
EVENT_OBJECT_SHOW = 0x8002
EVENT_OBJECT_LOCATIONCHANGE = 0x800B
OBJID_WINDOW = 0
CHILDID_SELF = 0
WINEVENT_OUTOFCONTEXT = 0x0000
WINEVENT_SKIPOWNPROCESS = 0x0002

RectTuple = Tuple[int, int, int, int]  # (left, top, right, bottom)


def rects_overlap(a: RectTuple, b: RectTuple) -> bool:
    """두 사각형(left, top, right, bottom)이 실제로 겹치는지 확인합니다."""
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def compute_non_overlapping_rect(
    browser_rect: RectTuple,
    widget_rect: RectTuple,
    work_area: RectTuple,
    is_maximized: bool = False,
    gap: int = 8,
    min_browser_width: int = 480,
) -> Optional[RectTuple]:
    """
    위젯(widget_rect)과 브라우저(browser_rect)의 상대 위치 관계를 파악하여
    같은 모니터 작업 영역(work_area) 내에서 겹치지 않는 브라우저의 목표 보이는 영역을 계산합니다.

    반환값:
    - 겹치지 않으면 None (조정 불필요)
    - 겹치면 (left, top, right, bottom) 목표 visible rect 반환
    """
    b_l, b_t, b_r, b_b = browser_rect
    w_l, w_t, w_r, w_b = widget_rect
    m_l, m_t, m_r, m_b = work_area

    if m_r <= m_l or m_b <= m_t:
        return None

    # 실제로 겹치지 않으면 브라우저를 건드리지 않음
    if not rects_overlap(browser_rect, widget_rect):
        return None

    space_left = max(0, (w_l - gap) - m_l)
    space_right = max(0, m_r - (w_r + gap))
    space_top = max(0, (w_t - gap) - m_t)
    space_bottom = max(0, m_b - (w_b + gap))

    mon_w = m_r - m_l
    mon_h = m_b - m_t
    cur_w = max(1, b_r - b_l)
    cur_h = max(1, b_b - b_t)

    # 1) 수평 관계 우선 판단 (위젯이 오른쪽에 있으면 브라우저는 왼쪽, 왼쪽에 있으면 오른쪽)
    zone: Optional[RectTuple] = None
    side = ""
    if space_left >= space_right and space_left >= min_browser_width:
        zone = (m_l, m_t, w_l - gap, m_b)
        side = "left"
    elif space_right >= min_browser_width:
        zone = (w_r + gap, m_t, m_r, m_b)
        side = "right"
    elif max(space_left, space_right) >= 360:
        if space_left >= space_right:
            zone = (m_l, m_t, w_l - gap, m_b)
            side = "left"
        else:
            zone = (w_r + gap, m_t, m_r, m_b)
            side = "right"
    elif max(space_top, space_bottom) >= 320:
        # 예외적으로 화면이 매우 좁고 위젯이 중앙에 있는 경우 상/하 회피
        if space_top >= space_bottom:
            zone = (m_l, m_t, m_r, w_t - gap)
            side = "top"
        else:
            zone = (m_l, w_b + gap, m_r, m_b)
            side = "bottom"
    else:
        return None

    z_l, z_t, z_r, z_b = zone
    z_w = z_r - z_l
    z_h = z_b - z_t
    if z_w < 300 or z_h < 220:
        return None

    # 최대화 상태이거나 화면의 대부분을 쓰는 큰 창이라면, 겹치지 않는 전체 안전 영역에 깔끔하게 맞춤
    near_full = (cur_w >= int(mon_w * 0.72) and cur_h >= int(mon_h * 0.72))
    if is_maximized or cur_w >= z_w or near_full:
        return (z_l, z_t, z_r, z_b)

    # 작은 일반 창이라면 가능한 기존 크기를 유지하면서 겹치지 않는 영역으로 이동
    new_w = min(cur_w, z_w)
    new_h = min(cur_h, z_h)

    if side == "left":
        new_r = z_r
        new_l = max(z_l, new_r - new_w)
        new_t = max(z_t, min(b_t, z_b - new_h))
        new_b = new_t + new_h
        return (new_l, new_t, new_r, new_b)

    if side == "right":
        new_l = z_l
        new_r = min(z_r, new_l + new_w)
        new_t = max(z_t, min(b_t, z_b - new_h))
        new_b = new_t + new_h
        return (new_l, new_t, new_r, new_b)

    if side == "top":
        new_b = z_b
        new_t = max(z_t, new_b - new_h)
        new_l = max(z_l, min(b_l, z_r - new_w))
        new_r = new_l + new_w
        return (new_l, new_t, new_r, new_b)

    # bottom
    new_t = z_t
    new_b = min(z_b, new_t + new_h)
    new_l = max(z_l, min(b_l, z_r - new_w))
    new_r = new_l + new_w
    return (new_l, new_t, new_r, new_b)


if sys.platform == "win32":
    _user32 = ctypes.windll.user32
    _kernel32 = ctypes.windll.kernel32
    try:
        _dwmapi = ctypes.windll.dwmapi
    except Exception:
        _dwmapi = None

    class MONITORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
        ]

    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    WINEVENTPROC = ctypes.WINFUNCTYPE(
        None,
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.HWND,
        wintypes.LONG,
        wintypes.LONG,
        wintypes.DWORD,
        wintypes.DWORD,
    )

    _user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
    _user32.EnumWindows.restype = wintypes.BOOL
    _user32.IsWindow.argtypes = [wintypes.HWND]
    _user32.IsWindow.restype = wintypes.BOOL
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.IsWindowVisible.restype = wintypes.BOOL
    _user32.IsIconic.argtypes = [wintypes.HWND]
    _user32.IsIconic.restype = wintypes.BOOL
    _user32.IsZoomed.argtypes = [wintypes.HWND]
    _user32.IsZoomed.restype = wintypes.BOOL
    _user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    _user32.GetWindow.restype = wintypes.HWND
    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.GetWindowRect.restype = wintypes.BOOL
    _user32.GetForegroundWindow.argtypes = []
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    _user32.MonitorFromWindow.restype = wintypes.HMONITOR
    _user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
    _user32.GetMonitorInfoW.restype = wintypes.BOOL
    _user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.ShowWindow.restype = wintypes.BOOL
    _user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.UINT,
    ]
    _user32.SetWindowPos.restype = wintypes.BOOL
    _user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    _user32.GetAsyncKeyState.restype = ctypes.c_short
    _user32.SetWinEventHook.argtypes = [
        wintypes.DWORD, wintypes.DWORD, wintypes.HMODULE,
        WINEVENTPROC, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
    ]
    _user32.SetWinEventHook.restype = wintypes.HANDLE
    _user32.UnhookWinEvent.argtypes = [wintypes.HANDLE]
    _user32.UnhookWinEvent.restype = wintypes.BOOL

    if hasattr(_user32, "GetWindowLongPtrW"):
        _get_window_long = _user32.GetWindowLongPtrW
        _get_window_long.argtypes = [wintypes.HWND, ctypes.c_int]
        _get_window_long.restype = ctypes.c_ssize_t
    else:
        _get_window_long = _user32.GetWindowLongW
        _get_window_long.argtypes = [wintypes.HWND, ctypes.c_int]
        _get_window_long.restype = ctypes.c_long

    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
    ]
    _kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL

    if _dwmapi is not None:
        _dwmapi.DwmGetWindowAttribute.argtypes = [
            wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
        ]
        _dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long


def _rect_to_tuple(r: wintypes.RECT) -> RectTuple:
    return (int(r.left), int(r.top), int(r.right), int(r.bottom))


def get_window_rect(hwnd: int) -> Optional[RectTuple]:
    if sys.platform != "win32" or not hwnd:
        return None
    r = wintypes.RECT()
    if _user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return _rect_to_tuple(r)
    return None


def get_visible_window_rect(hwnd: int) -> Optional[RectTuple]:
    """DWM 그림자/투명 테두리를 제외한 실제 화면상 보이는 창 영역을 반환합니다."""
    if sys.platform != "win32" or not hwnd:
        return None
    if _dwmapi is not None:
        r = wintypes.RECT()
        hr = _dwmapi.DwmGetWindowAttribute(
            hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(r), ctypes.sizeof(r)
        )
        if hr == 0 and (r.right > r.left) and (r.bottom > r.top):
            return _rect_to_tuple(r)
    return get_window_rect(hwnd)


def get_dwm_frame_insets(hwnd: int) -> Tuple[int, int, int, int]:
    """GetWindowRect 대비 실제 보이는 프레임(DWMWA_EXTENDED_FRAME_BOUNDS)의 투명 여백을 구합니다."""
    raw = get_window_rect(hwnd)
    vis = get_visible_window_rect(hwnd)
    if not raw or not vis:
        return (0, 0, 0, 0)
    ins_l = max(0, vis[0] - raw[0])
    ins_t = max(0, vis[1] - raw[1])
    ins_r = max(0, raw[2] - vis[2])
    ins_b = max(0, raw[3] - vis[3])
    # 비정상적으로 큰 값 방어
    if max(ins_l, ins_t, ins_r, ins_b) > 40:
        return (0, 0, 0, 0)
    return (ins_l, ins_t, ins_r, ins_b)


def is_window_cloaked(hwnd: int) -> bool:
    if sys.platform != "win32" or not hwnd or _dwmapi is None:
        return False
    cloaked = wintypes.DWORD(0)
    hr = _dwmapi.DwmGetWindowAttribute(
        hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
    )
    return hr == 0 and cloaked.value != 0


def get_process_name_for_hwnd(hwnd: int) -> str:
    if sys.platform != "win32" or not hwnd:
        return ""
    pid = wintypes.DWORD(0)
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return ""
    h_proc = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not h_proc:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(512)
        size = wintypes.DWORD(512)
        if _kernel32.QueryFullProcessImageNameW(h_proc, 0, buf, ctypes.byref(size)):
            path = buf.value
            return path.rsplit("\\", 1)[-1].lower()
    finally:
        _kernel32.CloseHandle(h_proc)
    return ""


def get_monitor_rects(hwnd: int) -> Optional[Tuple[int, RectTuple, RectTuple]]:
    """창이 속한 모니터의 (hmonitor, full_monitor_rect, work_area_rect)를 반환합니다."""
    if sys.platform != "win32" or not hwnd:
        return None
    hmon = _user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
    if not hmon:
        return None
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    if not _user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
        return None
    return (int(hmon), _rect_to_tuple(mi.rcMonitor), _rect_to_tuple(mi.rcWork))


def is_managed_browser_window(hwnd: int, own_hwnd: int = 0) -> bool:
    """실제 최상위 브라우저 창인지 판별합니다 (최소화/팝업/툴팁/전체화면 제외)."""
    if sys.platform != "win32" or not hwnd or hwnd == own_hwnd:
        return False
    if not _user32.IsWindow(hwnd) or not _user32.IsWindowVisible(hwnd):
        return False
    if _user32.IsIconic(hwnd):
        return False
    if is_window_cloaked(hwnd):
        return False
    if _user32.GetWindow(hwnd, GW_OWNER):
        return False

    ex_style = _get_window_long(hwnd, GWL_EXSTYLE)
    if ex_style & (WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE):
        return False

    style = _get_window_long(hwnd, GWL_STYLE)
    if not (style & (WS_CAPTION | WS_THICKFRAME)):
        return False

    proc_name = get_process_name_for_hwnd(hwnd)
    if proc_name not in BROWSER_PROCESS_NAMES:
        return False

    vis = get_visible_window_rect(hwnd)
    if not vis:
        return False
    w = vis[2] - vis[0]
    h = vis[3] - vis[1]
    if w < 320 or h < 220:
        return False

    # F11 / 전체화면 동영상 재생 중인 브라우저는 강제 축소하지 않음
    mon_info = get_monitor_rects(hwnd)
    if mon_info:
        _, mon_full, _ = mon_info
        is_full_cover = (
            vis[0] <= mon_full[0]
            and vis[1] <= mon_full[1]
            and vis[2] >= mon_full[2]
            and vis[3] >= mon_full[3]
        )
        if is_full_cover and not _user32.IsZoomed(hwnd):
            return False

    return True


def list_managed_browser_windows(own_hwnd: int = 0) -> List[int]:
    if sys.platform != "win32":
        return []
    found: List[int] = []

    def _cb(hwnd, _lparam):
        try:
            if is_managed_browser_window(int(hwnd), own_hwnd=own_hwnd):
                found.append(int(hwnd))
        except Exception:
            pass
        return True

    _user32.EnumWindows(WNDENUMPROC(_cb), 0)
    return found


def apply_visible_window_rect(hwnd: int, target_vis_rect: RectTuple) -> bool:
    """
    브라우저 창의 실제 보이는 영역이 target_vis_rect에 정확히 맞도록
    (최대화 해제 + DWM 투명 테두리 보정 포함) 이동/크기 조정합니다.
    """
    if sys.platform != "win32" or not hwnd or not _user32.IsWindow(hwnd):
        return False

    was_zoomed = bool(_user32.IsZoomed(hwnd))
    if was_zoomed:
        _user32.ShowWindow(hwnd, SW_RESTORE)

    cur_vis = get_visible_window_rect(hwnd)
    if cur_vis and not was_zoomed:
        if all(abs(cur_vis[i] - target_vis_rect[i]) <= 4 for i in range(4)):
            return False

    ins_l, ins_t, ins_r, ins_b = get_dwm_frame_insets(hwnd)
    raw_l = target_vis_rect[0] - ins_l
    raw_t = target_vis_rect[1] - ins_t
    raw_r = target_vis_rect[2] + ins_r
    raw_b = target_vis_rect[3] + ins_b
    raw_w = max(320, raw_r - raw_l)
    raw_h = max(220, raw_b - raw_t)

    ok = bool(
        _user32.SetWindowPos(
            hwnd,
            0,
            raw_l,
            raw_t,
            raw_w,
            raw_h,
            SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        )
    )
    if ok and was_zoomed and (ins_l, ins_t, ins_r, ins_b) == (0, 0, 0, 0):
        ins_l2, ins_t2, ins_r2, ins_b2 = get_dwm_frame_insets(hwnd)
        if (ins_l2, ins_t2, ins_r2, ins_b2) != (0, 0, 0, 0):
            raw_l2 = target_vis_rect[0] - ins_l2
            raw_t2 = target_vis_rect[1] - ins_t2
            raw_r2 = target_vis_rect[2] + ins_r2
            raw_b2 = target_vis_rect[3] + ins_b2
            _user32.SetWindowPos(
                hwnd,
                0,
                raw_l2,
                raw_t2,
                max(320, raw_r2 - raw_l2),
                max(220, raw_b2 - raw_t2),
                SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
            )
    return ok


def arrange_browsers_around_widget(
    widget_hwnd: int,
    target_hwnd: Optional[int] = None,
    gap: int = 8,
) -> int:
    """
    지정된 위젯(widget_hwnd)과 같은 모니터에 있으면서 겹치는 브라우저 창들을 찾아
    위젯과의 위치 관계(좌/우/상/하)에 맞게 겹치지 않도록 자동 배치합니다.
    반환값: 조정된 브라우저 창 개수
    """
    if sys.platform != "win32" or not widget_hwnd or not _user32.IsWindow(widget_hwnd):
        return 0
    if not _user32.IsWindowVisible(widget_hwnd):
        return 0

    widget_rect = get_visible_window_rect(widget_hwnd) or get_window_rect(widget_hwnd)
    mon_info = get_monitor_rects(widget_hwnd)
    if not widget_rect or not mon_info:
        return 0

    widget_mon, _, work_area = mon_info

    if target_hwnd:
        candidates = [target_hwnd] if is_managed_browser_window(target_hwnd, own_hwnd=widget_hwnd) else []
    else:
        candidates = list_managed_browser_windows(own_hwnd=widget_hwnd)

    adjusted = 0
    for b_hwnd in candidates:
        b_mon_info = get_monitor_rects(b_hwnd)
        if not b_mon_info or b_mon_info[0] != widget_mon:
            # 다른 모니터의 브라우저는 건드리지 않음
            continue

        is_zoomed = bool(_user32.IsZoomed(b_hwnd))
        b_rect = get_visible_window_rect(b_hwnd)
        if not b_rect:
            continue

        # 최대화 창은 작업 영역 전체를 점유하므로 work_area 기준으로 겹침 계산
        effective_b_rect = work_area if is_zoomed else b_rect
        target_rect = compute_non_overlapping_rect(
            browser_rect=effective_b_rect,
            widget_rect=widget_rect,
            work_area=work_area,
            is_maximized=is_zoomed,
            gap=gap,
        )
        if target_rect and apply_visible_window_rect(b_hwnd, target_rect):
            adjusted += 1

    return adjusted


class BrowserOverlapGuard(QObject):
    """
    위젯과 브라우저 간 위치 관계를 실시간 감지하여:
    1) 위젯 실행·이동·고정 시 현재 겹쳐 있는 브라우저를 즉시 분리 배치하고,
    2) 브라우저가 새로 열리거나 활성화·최대화·이동될 때 위젯과 겹치지 않게 자동 조정합니다.
    """

    def __init__(self, frame_widget, enabled: bool = True, gap: int = 8):
        super().__init__(frame_widget)
        self.frame_widget = frame_widget
        self.enabled = bool(enabled)
        self.gap = int(gap)

        self._hooks: List[int] = []
        self._win_event_proc = None
        self._pending_hwnds: Set[int] = set()
        self._recent_adjusted: dict = {}  # {hwnd: timestamp}
        self._running = False

        self._debounce_timer = QTimer(self)
        self._debounce_timer.setSingleShot(True)
        self._debounce_timer.timeout.connect(self._flush_pending)

        # WinEventHook을 보완하는 경량 안전망 타이머 (드래그 중에는 자동 건너뜀)
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(1200)
        self._poll_timer.timeout.connect(self._on_poll_tick)

    def _get_widget_hwnd(self) -> int:
        if not self.frame_widget:
            return 0
        try:
            return int(self.frame_widget.winId())
        except Exception:
            return 0

    def _is_mouse_dragging(self) -> bool:
        if sys.platform != "win32":
            return False
        try:
            return bool(_user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000)
        except Exception:
            return False

    def set_enabled(self, enabled: bool, arrange_immediately: bool = True):
        self.enabled = bool(enabled)
        if self.enabled:
            self.start()
            if arrange_immediately:
                self.schedule_arrange(delay_ms=60, force_all=True)
        else:
            self.stop()

    def start(self):
        if sys.platform != "win32" or not self.enabled:
            return
        if self._running:
            return
        self._running = True
        self._install_hooks()
        self._poll_timer.start()

    def stop(self):
        self._running = False
        self._debounce_timer.stop()
        self._poll_timer.stop()
        self._pending_hwnds.clear()
        self._uninstall_hooks()

    def cleanup(self):
        self.stop()

    def _install_hooks(self):
        if sys.platform != "win32" or self._hooks:
            return
        self._win_event_proc = WINEVENTPROC(self._on_win_event)
        flags = WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS
        event_ranges = [
            (EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND),
            (EVENT_SYSTEM_MOVESIZEEND, EVENT_SYSTEM_MOVESIZEEND),
            (EVENT_OBJECT_SHOW, EVENT_OBJECT_SHOW),
            (EVENT_OBJECT_LOCATIONCHANGE, EVENT_OBJECT_LOCATIONCHANGE),
        ]
        for ev_min, ev_max in event_ranges:
            try:
                h = _user32.SetWinEventHook(
                    ev_min, ev_max, 0, self._win_event_proc, 0, 0, flags
                )
                if h:
                    self._hooks.append(int(h))
            except Exception:
                pass

    def _uninstall_hooks(self):
        if sys.platform != "win32":
            return
        for h in self._hooks:
            try:
                _user32.UnhookWinEvent(h)
            except Exception:
                pass
        self._hooks.clear()
        self._win_event_proc = None

    def _on_win_event(self, _hook, event, hwnd, id_object, id_child, _thread, _time):
        if not self.enabled or not self._running or not hwnd:
            return
        if event in (EVENT_OBJECT_SHOW, EVENT_OBJECT_LOCATIONCHANGE):
            if id_object != OBJID_WINDOW or id_child != CHILDID_SELF:
                return
        if not self.frame_widget or not self.frame_widget.isVisible():
            return

        hwnd_int = int(hwnd)
        own_hwnd = self._get_widget_hwnd()
        if hwnd_int == own_hwnd:
            return

        # 방금 본 가드가 조정한 창의 에코 이벤트 무시
        now = time.monotonic()
        if now - self._recent_adjusted.get(hwnd_int, 0.0) < 0.35:
            return

        # LOCATIONCHANGE는 매우 잦으므로 브라우저 창일 때만 빠르게 필터링
        try:
            proc_name = get_process_name_for_hwnd(hwnd_int)
            if proc_name not in BROWSER_PROCESS_NAMES:
                return
        except Exception:
            return

        self._pending_hwnds.add(hwnd_int)
        delay = 140 if event == EVENT_OBJECT_LOCATIONCHANGE else 100
        self._debounce_timer.start(delay)

    def schedule_arrange(self, delay_ms: int = 120, force_all: bool = False):
        if not self.enabled:
            return
        if force_all:
            self._pending_hwnds.clear()
            self._pending_hwnds.add(0)  # 0 = 전체 브라우저 스캔
        self._debounce_timer.start(max(20, int(delay_ms)))

    def arrange_now(self, target_hwnd: Optional[int] = None) -> int:
        if sys.platform != "win32" or not self.frame_widget or not self.frame_widget.isVisible():
            return 0
        own_hwnd = self._get_widget_hwnd()
        if not own_hwnd:
            return 0

        now = time.monotonic()
        if target_hwnd:
            if now - self._recent_adjusted.get(target_hwnd, 0.0) < 0.30:
                return 0
            count = arrange_browsers_around_widget(own_hwnd, target_hwnd=target_hwnd, gap=self.gap)
            if count > 0:
                self._recent_adjusted[target_hwnd] = time.monotonic()
            return count

        # 전체 스캔 시 조정된 각 창에 쿨다운 기록
        widget_rect = get_visible_window_rect(own_hwnd) or get_window_rect(own_hwnd)
        mon_info = get_monitor_rects(own_hwnd)
        if not widget_rect or not mon_info:
            return 0
        widget_mon, _, work_area = mon_info

        adjusted = 0
        for b_hwnd in list_managed_browser_windows(own_hwnd=own_hwnd):
            if now - self._recent_adjusted.get(b_hwnd, 0.0) < 0.30:
                continue
            b_mon_info = get_monitor_rects(b_hwnd)
            if not b_mon_info or b_mon_info[0] != widget_mon:
                continue
            is_zoomed = bool(_user32.IsZoomed(b_hwnd))
            b_rect = get_visible_window_rect(b_hwnd)
            if not b_rect:
                continue
            effective_b_rect = work_area if is_zoomed else b_rect
            target_rect = compute_non_overlapping_rect(
                browser_rect=effective_b_rect,
                widget_rect=widget_rect,
                work_area=work_area,
                is_maximized=is_zoomed,
                gap=self.gap,
            )
            if target_rect and apply_visible_window_rect(b_hwnd, target_rect):
                self._recent_adjusted[b_hwnd] = time.monotonic()
                adjusted += 1
        return adjusted

    def _flush_pending(self):
        if not self.enabled or not self.frame_widget or not self.frame_widget.isVisible():
            self._pending_hwnds.clear()
            return
        if self._is_mouse_dragging():
            # 사용자가 창을 드래그하는 중에는 간섭하지 않고 놓은 직후에 재시도
            self._debounce_timer.start(180)
            return

        targets = list(self._pending_hwnds)
        self._pending_hwnds.clear()
        if not targets or 0 in targets:
            self.arrange_now(target_hwnd=None)
        else:
            for hwnd in targets:
                self.arrange_now(target_hwnd=hwnd)

    def _on_poll_tick(self):
        if not self.enabled or not self.frame_widget or not self.frame_widget.isVisible():
            return
        if self._is_mouse_dragging():
            return
        self.arrange_now(target_hwnd=None)

    def open_url_without_overlap(self, url: str):
        """
        브라우저로 URL을 연 뒤, 새로 열리거나 활성화된 브라우저 창이
        위젯과 겹치지 않도록 여러 시점에서 위치 관계를 확인·조정합니다.
        """
        webbrowser.open(url)
        if not self.enabled:
            return
        for delay in (180, 550, 1100, 2000):
            QTimer.singleShot(delay, lambda: self.arrange_now(target_hwnd=None))


def open_url_without_overlap(url: str, widget=None):
    """
    임의의 자식 위젯이나 WindowFrame에서 호출할 수 있는 공용 URL 열기 헬퍼.
    WindowFrame의 BrowserOverlapGuard가 있으면 연동하고, 없으면 기본 브라우저 실행 후 조정합니다.
    """
    frame = None
    if widget is not None:
        try:
            frame = widget.window() if hasattr(widget, "window") else widget
        except Exception:
            frame = widget

    guard = getattr(frame, "browser_guard", None) if frame is not None else None
    if guard is not None:
        guard.open_url_without_overlap(url)
        return

    webbrowser.open(url)
    if frame is not None:
        try:
            hwnd = int(frame.winId())
            for delay in (250, 800, 1600):
                QTimer.singleShot(delay, lambda h=hwnd: arrange_browsers_around_widget(h))
        except Exception:
            pass
