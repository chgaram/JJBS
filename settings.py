import os
import re
import json
import sys
import time
import uuid
import threading
import subprocess
from datetime import datetime

_SETTINGS_LOCK = threading.RLock()


class SettingsReadError(Exception):
    """Raised when settings file exists but cannot be loaded safely (e.g. sharing violation, corruption)."""
    pass


def get_settings_file() -> str:
    local_app_data = os.environ.get("LOCALAPPDATA")
    if not local_app_data:
        local_app_data = os.path.expanduser("~")
    app_dir = os.path.join(local_app_data, "WizetWidget")
    os.makedirs(app_dir, exist_ok=True)
    return os.path.join(app_dir, "settings.json")


SETTINGS_FILE = get_settings_file()

DEFAULT_SETTINGS = {
    "version": "2.1.0",
    "role": None,  # "principal", "vice_principal", "teacher"
    "name": "",
    "position_x": -1,
    "position_y": -1,
    "pinned": False,
    "avoid_browser_overlap": True,
    "port": 58250,
    "auto_start": False,
    "opacity": 0.92,
    "active_tab": 0,  # 0: 복무·기안 Wizet, 1: 시간외 Wizet
    "schedules": [],
    "peer_schedules_cache": {},
    "additional_subnets": "",
    "dynamic_scan_subnets": [
        "210.93.76",
        "10.13.210"
    ],
    "draft_requests": [],
    # --- 시간외 Wizet 확장 설정 (단가나 배정액이 0이어도 시간 누계가 먼저 작동하며, 나중에 입력 시 소급 계산됨) ---
    "neis_url": "https://jbe.neis.go.kr/jsp/main.jsp",
    "annual_budget": 0,              # 학교 전체 연간 시간외 수당 총액 (0 = 미설정, 나중에 입력 시 자동 계산)
    "default_hourly_rate": 0,        # 기본 1시간당 수당 단가 (0 = 미설정, 나중에 입력 시 자동 계산)
    "default_allocated_budget": 0,   # 기본 1인당 연간 수당 배정 금액 (0 = 미설정, 나중에 입력 시 자동 계산)
    "deduct_one_hour": False,        # 평일 1시간 공제 옵션
    "staff_rates": {},               # {"홍길동": {"hourly_rate": 0, "allocated_budget": 0, "role": "teacher"}}
    "excluded_overtime_staff": [],   # 관리자가 삭제한 초과근무 대상자(정규화 이름) 목록
    "overtime_records": [],          # 기안자명별 누가기록 리스트 (시간을 항상 우선 누적)
    "overtime_notifications": [],    # 수신된 시간외 알림 리스트
    "duty_history": []               # 본인(교사·관리자)의 출장·연가 등 복무 누가기록 (과거/현재/예정 전체 보존)
}


def normalize_person_name(raw_name: str) -> str:
    """
    이름 비교를 위한 정규화 함수:
    '서지선(3-1)' -> '서지선', '이경화교무' -> '이경화', '교장 홍길동' -> '홍길동', '교사 김철수' -> '김철수', 공백 제거
    """
    if not raw_name:
        return ""
    s = raw_name.strip()
    s = re.sub(r"\(.*?\)|\[.*?\]", "", s).strip()
    role_pat = r"(?:교장선생님|교감선생님|선생님|교무부장|연구부장|행정실장|교무|부장|교사|교감|교장|주무관|실무사|행정)"
    s_no_prefix = re.sub(rf"^{role_pat}\s*", "", s).strip()
    if s_no_prefix:
        s = s_no_prefix
    s_no_suffix = re.sub(rf"\s*{role_pat}$", "", s).strip()
    if s_no_suffix:
        s = s_no_suffix
    s = re.sub(r"\s+", "", s)
    return s.strip()


def prune_expired_schedules(schedules: list, now_str: str = None) -> tuple:
    """
    현재 일시(YYYY-MM-DD HH:MM)와 비교하여 종료 일시(end)가 이미 지나간 출장·연가 일정을 자동 삭제합니다.
    반환값: (유효한 일정 리스트, 변경 여부 bool)
    """
    if not isinstance(schedules, list):
        return [], False
    if not now_str:
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

    kept = []
    seen = set()
    changed = False
    for s in schedules:
        if not isinstance(s, dict):
            changed = True
            continue
        st = str(s.get("start", "")).strip()
        ed = str(s.get("end", "")).strip()
        if not st or not ed or ed <= now_str:
            changed = True
            continue
        key = (s.get("type", "leave"), st, ed)
        if key in seen:
            changed = True
            continue
        seen.add(key)
        kept.append(s)

    kept.sort(key=lambda x: x.get("start", ""))
    if len(kept) != len(schedules):
        changed = True
    return kept, changed


def resolve_matching_staff_name(input_name: str, existing_names: list) -> str:
    """
    입력된 기안자명과 기존 등록된 직원 명단(peer_schedules_cache, staff_rates, overtime_records)을 비교하여:
    1) 완전히 같은 이름이 있으면 그 이름 반환
    2) 괄호/직책을 뗀 정규화 이름(예: '서지선' == '서지선(3-1)', '이경화' == '이경화교무')이 같으면 일치하는 이름 반환
    3) Wizet에 아직 등록되지 않은 신규 직원이면 입력된 이름 그대로 반환 (누가기록에 즉시 신규 등록됨!)
    """
    if not input_name:
        return ""
    clean_in = input_name.strip()
    if clean_in in existing_names:
        return clean_in

    norm_in = normalize_person_name(clean_in)
    if not norm_in:
        return clean_in

    for ename in existing_names:
        if normalize_person_name(ename) == norm_in:
            return ename

    return clean_in


def write_debug_log(msg: str):
    try:
        if getattr(sys, "frozen", False):
            log_dir = os.path.dirname(sys.executable)
        else:
            log_dir = os.path.dirname(os.path.abspath(__file__))
        log_path = os.path.join(log_dir, "startup_debug.log")
        with open(log_path, "a", encoding="utf-8") as lf:
            lf.write(f"[{datetime.now()}] {msg}\n")
    except Exception:
        pass


_INVALID_DUMMY_STAFF_WORDS = {
    "완결", "완춑", "완겨", "단가", "누적", "내역", "전송", "조과근", "초과근", "초과근무",
    "시간외", "결재대기", "결재다기", "진행", "전결", "승인", "기안자", "결재자", "신청자",
    "기결", "기결취소", "취소", "선택", "선택됨", "선택안됨", "선택함", "미선택", "선택해제",
    "체크", "체크됨", "체크안됨", "해제됨", "해당", "해당없음", "해당없", "없음", "있음",
    "구분없음", "내용없음", "사유없음", "비고없음", "첨부없음", "파일없음", "미확인", "미등록",
    "미입력", "미제출", "미승인", "미적용", "미결", "보류", "반려", "회수", "상신", "기안",
    "검토", "협조", "결재", "열람", "공람", "시행", "발송", "접수", "배부", "완료", "대기",
    "일반", "긴급", "보통", "공개", "비공개", "부분공개", "정상", "전체", "기본", "상세",
    "조회", "검색", "목록", "항목", "첨부", "파일", "확인", "수정", "삭제", "등록", "추가",
    "저장", "닫기", "열기", "보기", "정렬", "이전", "다음", "처음", "마지막", "펼침", "접힘",
}

_INVALID_DUMMY_SUBSTRINGS = (
    "선택", "해당", "없음", "있음", "체크", "해제", "초과", "조과", "시간외", "근무", "신청",
    "결재", "기안", "완결", "완겨", "승인", "대기", "전결", "반려", "기결", "취소", "첨부",
    "파일", "항목", "목록", "조회", "검색", "등록", "수정", "삭제", "확인", "적용", "미결",
)


def is_invalid_dummy_staff_name(raw_name: str) -> bool:
    """
    나이스 UI/접근성 라벨('선택됨', '해당없음', '완결', '기결취소' 등)처럼
    절대 실제 교직원 성명이 될 수 없는 비인명 문자열인지 검사합니다.
    """
    if not raw_name or not isinstance(raw_name, str):
        return True
    clean = raw_name.strip()
    compact = re.sub(r"\s+", "", clean)
    norm = normalize_person_name(clean)
    if not compact or not norm:
        return True
    if clean in _INVALID_DUMMY_STAFF_WORDS or compact in _INVALID_DUMMY_STAFF_WORDS or norm in _INVALID_DUMMY_STAFF_WORDS:
        return True
    if compact.endswith(("됨", "없음", "있음", "안됨", "여부", "사항")) or norm.endswith(("됨", "없음", "있음", "안됨", "여부", "사항")):
        return True
    for sub in _INVALID_DUMMY_SUBSTRINGS:
        if sub in compact or sub in norm:
            return True
    return False


def _migrate_and_sanitize_settings(merged: dict) -> bool:
    """
    1) 기존 peer_schedules_cache 교직원들을 staff_rates에 자동 동기화 (단가/배정액 미입력 시 0으로 유지 가능)
    2) 이전에 잘못 등록되었을 수 있는 비인명('선택됨', '해당없음', '완결', '단가', '조과근', '결재대기' 등) 더미 이름과 기록을 정리
    """
    changed = False

    excluded_raw = merged.get("excluded_overtime_staff", [])
    if not isinstance(excluded_raw, list):
        excluded_raw = []
    excluded_norm = {normalize_person_name(x) for x in excluded_raw if x}

    staff_rates = merged.get("staff_rates", {})
    if not isinstance(staff_rates, dict):
        staff_rates = {}

    for bad in list(staff_rates.keys()):
        if is_invalid_dummy_staff_name(bad) or normalize_person_name(bad) in excluded_norm:
            staff_rates.pop(bad, None)
            changed = True

    default_rate = int(merged.get("default_hourly_rate", 0) or 0)
    default_alloc = int(merged.get("default_allocated_budget", 0) or 0)

    peer_cache = merged.get("peer_schedules_cache", {})
    if isinstance(peer_cache, dict):
        for bad in list(peer_cache.keys()):
            if is_invalid_dummy_staff_name(bad):
                peer_cache.pop(bad, None)
                changed = True
        for pname, pinfo in peer_cache.items():
            if not pname:
                continue
            if normalize_person_name(pname) in excluded_norm:
                continue
            if pname not in staff_rates:
                staff_rates[pname] = {
                    "hourly_rate": default_rate,
                    "allocated_budget": default_alloc,
                    "role": pinfo.get("role", "teacher") if isinstance(pinfo, dict) else "teacher"
                }
                changed = True
            elif pname in staff_rates and isinstance(staff_rates[pname], dict):
                if "allocated_budget" not in staff_rates[pname]:
                    staff_rates[pname]["allocated_budget"] = default_alloc
                    changed = True

    merged["staff_rates"] = staff_rates

    # 2-1) 현재 일시 기준으로 이미 종료된 과거 출장·연가 일정 자동 정리 (본인 및 피어 캐시 모두)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    raw_scheds = merged.get("schedules", [])
    pruned_scheds, sched_changed = prune_expired_schedules(raw_scheds, now_str=now_str)
    if sched_changed:
        merged["schedules"] = pruned_scheds
        changed = True

    if isinstance(peer_cache, dict):
        for pname, pinfo in peer_cache.items():
            if isinstance(pinfo, dict) and isinstance(pinfo.get("schedules"), list):
                p_kept, p_chg = prune_expired_schedules(pinfo["schedules"], now_str=now_str)
                if p_chg:
                    pinfo["schedules"] = p_kept
                    changed = True

    # 3) 기존 overtime_records의 날짜·시간 정규화 및 (기안자 + 날짜 + 시간) 동일 중복 데이터 자동 정리
    records = merged.get("overtime_records", [])
    if isinstance(records, list) and records:
        seen_entries = []
        unique_records = []
        for r in records:
            if not isinstance(r, dict):
                continue
            raw_d = str(r.get("drafter", "")).strip()
            if is_invalid_dummy_staff_name(raw_d):
                changed = True
                continue
            drafter_norm = normalize_person_name(raw_d)
            wdate = normalize_work_date(str(r.get("work_date", "")).strip())
            tkey, tdisp = normalize_time_range(str(r.get("time_range", "")).strip())
            hrs = float(r.get("hours", 0.0) or 0.0)

            wdt_text = format_overtime_work_datetime(wdate, tdisp, include_prefix=True)
            if r.get("work_date") != wdate or r.get("time_range") != tdisp or r.get("work_datetime_text") != wdt_text:
                r["work_date"] = wdate
                r["time_range"] = tdisp
                r["time_key"] = tkey
                r["work_datetime_text"] = wdt_text
                changed = True

            is_dup = False
            for ex in seen_entries:
                if ex["date"] == wdate and is_similar_person_name(ex["drafter"], drafter_norm):
                    if ex["time_key"] == tkey:
                        is_dup = True
                        break
                    if ("~" not in ex["time_key"] or "~" not in tkey) and abs(ex["hours"] - hrs) < 0.01:
                        is_dup = True
                        break

            if is_dup:
                changed = True
            else:
                seen_entries.append({
                    "drafter": drafter_norm,
                    "date": wdate,
                    "time_key": tkey,
                    "hours": hrs
                })
                unique_records.append(r)
        merged["overtime_records"] = unique_records

    return changed


def load_settings() -> dict:
    with _SETTINGS_LOCK:
        if not os.path.exists(SETTINGS_FILE):
            initial = DEFAULT_SETTINGS.copy()
            _migrate_and_sanitize_settings(initial)
            save_settings(initial)
            return initial

        for attempt in range(5):
            try:
                with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                merged = DEFAULT_SETTINGS.copy()
                merged.update(loaded)
                if _migrate_and_sanitize_settings(merged):
                    save_settings(merged)
                return merged
            except (PermissionError, OSError) as e:
                write_debug_log(f"load_settings sharing violation/lock (attempt {attempt + 1}/5): {e}")
                time.sleep(0.05)
            except json.JSONDecodeError as e:
                raise SettingsReadError(f"Settings JSON decode error: {e}")

        raise SettingsReadError("Could not read settings.json after 5 attempts.")


def save_settings(data: dict):
    with _SETTINGS_LOCK:
        data["version"] = DEFAULT_SETTINGS["version"]
        tmp_file = f"{SETTINGS_FILE}.{os.getpid()}.{threading.get_ident()}.tmp"
        for attempt in range(5):
            try:
                with open(tmp_file, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=4)
                os.replace(tmp_file, SETTINGS_FILE)
                return
            except (PermissionError, OSError) as e:
                write_debug_log(f"save_settings lock/sharing violation (attempt {attempt + 1}/5): {e}")
                time.sleep(0.05)
            except Exception as e:
                write_debug_log(f"save_settings error: {e}")
                break
            finally:
                if os.path.exists(tmp_file):
                    try:
                        os.remove(tmp_file)
                    except Exception:
                        pass

        # Fallback: direct write if os.replace failed due to external file watcher/AV
        try:
            with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=4)
        except Exception as e:
            write_debug_log(f"save_settings fallback direct write error: {e}")


def save_settings_dict(updates: dict):
    """Safely reload settings from disk, update the specified keys, and write back to disk."""
    with _SETTINGS_LOCK:
        try:
            current = load_settings()
            current.update(updates)
            save_settings(current)
        except SettingsReadError as e:
            write_debug_log(f"Aborting settings save because file load failed: {e}")
        except Exception as e:
            write_debug_log(f"Error updating specific settings: {e}")


def set_startup(enable: bool):
    """Register or unregister the app in Windows HKEY_CURRENT_USER Run registry."""
    if sys.platform != "win32":
        return
    try:
        import winreg
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        app_name = "WizetWidget"
        if getattr(sys, "frozen", False):
            exe_cmd = f'"{sys.executable}"'
        else:
            exe_cmd = f'"{sys.executable}" "{os.path.abspath(sys.argv[0])}"'

        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE)
        if enable:
            winreg.SetValueEx(key, app_name, 0, winreg.REG_SZ, exe_cmd)
        else:
            try:
                winreg.DeleteValue(key, app_name)
            except FileNotFoundError:
                pass
        winreg.CloseKey(key)
    except Exception as e:
        write_debug_log(f"Failed to modify startup registry: {e}")


def restart_program():
    """Restart the current process and exit cleanly."""
    try:
        from PySide6.QtWidgets import QApplication
        env = os.environ.copy()
        for k in ("_MEIPASS", "MEIPASS2", "_MEIPASS2", "QT_QPA_PLATFORM_PLUGIN_PATH"):
            env.pop(k, None)

        if getattr(sys, "frozen", False):
            args = [sys.executable] + sys.argv[1:]
        else:
            args = [sys.executable] + sys.argv

        subprocess.Popen(args, close_fds=True, env=env)
        app = QApplication.instance()
        if app:
            app.quit()
        os._exit(0)
    except Exception as e:
        write_debug_log(f"Failed to restart program: {e}")


def get_all_known_staff_names(app_settings: dict = None) -> list:
    """
    Wizet에 등록된 직원(peer_schedules_cache), 단가 설정된 직원(staff_rates),
    그리고 이미 시간외 누가기록에 등장한 미등록 직원까지 모두 포함한 전체 이름 목록을 반환합니다.
    (단, 관리자가 초과근무 대상자에서 삭제한 직원은 제외)
    """
    if app_settings is None:
        app_settings = load_settings()
    excluded_norm = {
        normalize_person_name(x)
        for x in (app_settings.get("excluded_overtime_staff") or [])
        if x
    }
    names = []
    for k in app_settings.get("staff_rates", {}).keys():
        if k and normalize_person_name(k) not in excluded_norm and k not in names:
            names.append(k)
    for k in app_settings.get("peer_schedules_cache", {}).keys():
        if k and normalize_person_name(k) not in excluded_norm and k not in names:
            names.append(k)
    for rec in app_settings.get("overtime_records", []):
        d = rec.get("drafter", "").strip()
        if d and d not in names:
            names.append(d)
    return names


def calculate_summary(app_settings: dict = None) -> dict:
    """
    1) 시간당 단가(hourly_rate)나 1인당 연간 수당 배정액(allocated_budget), 또는 학교 전체 예산(annual_budget)을
       아직 입력하지 않았더라도(0원), 일단 시간 누계(total_hours)를 정확히 합산하여 기록합니다!
    2) 나중에 단가나 배정 금액을 입력하면, 기존에 쌓여 있던 모든 시간 누가기록에 대해
       즉시 소급하여 수당 금액과 남은 시간외 근무 가능시간(및 2/3 경보 여부)을 자동 계산합니다!
    """
    if app_settings is None:
        app_settings = load_settings()

    annual_budget = float(app_settings.get("annual_budget", 0) or 0)
    default_rate = float(app_settings.get("default_hourly_rate", 0) or 0)
    default_alloc = float(app_settings.get("default_allocated_budget", 0) or 0)
    staff_rates = app_settings.get("staff_rates", {})
    peer_cache = app_settings.get("peer_schedules_cache", {})
    records = app_settings.get("overtime_records", [])
    excluded_norm = {
        normalize_person_name(x)
        for x in (app_settings.get("excluded_overtime_staff") or [])
        if x
    }

    staff_summary = {}

    # 1. staff_rates에 등록된 교직원 초기화
    for name, info in staff_rates.items():
        if not name or normalize_person_name(name) in excluded_norm:
            continue
        if isinstance(info, dict):
            rate = float(info.get("hourly_rate", 0) or 0)
            alloc = float(info.get("allocated_budget", 0) or 0)
        else:
            rate = float(info or 0)
            alloc = 0.0
        eff_rate = rate if rate > 0 else default_rate
        eff_alloc = alloc if alloc > 0 else default_alloc

        staff_summary[name] = {
            "name": name,
            "hourly_rate": eff_rate,
            "allocated_budget": eff_alloc,
            "total_hours": 0.0,
            "total_amount": 0,
            "record_count": 0,
            "last_date": "-",
            "last_work_datetime": "-",
            "is_wizet_registered": name in peer_cache,
            "records": []
        }

    # 2. peer_schedules_cache에만 있는 교직원도 포함 (단, 삭제된 초과근무 대상자는 제외)
    for pname in peer_cache.keys():
        if not pname or normalize_person_name(pname) in excluded_norm:
            continue
        matched = resolve_matching_staff_name(pname, list(staff_summary.keys()))
        if matched not in staff_summary:
            staff_summary[pname] = {
                "name": pname,
                "hourly_rate": default_rate,
                "allocated_budget": default_alloc,
                "total_hours": 0.0,
                "total_amount": 0,
                "record_count": 0,
                "last_date": "-",
                "last_work_datetime": "-",
                "is_wizet_registered": True,
                "records": []
            }
        else:
            staff_summary[matched]["is_wizet_registered"] = True

    total_used_amount = 0
    total_used_hours = 0.0

    # 3. 시간외 근무 누가기록 합산
    # 단가가 0(미입력)이어도 시간(hours)은 무조건 누적되고, 나중에 단가를 입력하면 현재 설정된 단가로 즉시 소급 계산됨!
    for rec in records:
        raw_drafter = rec.get("drafter", "").strip() or "미상"
        matched_name = resolve_matching_staff_name(raw_drafter, list(staff_summary.keys()))

        hours = float(rec.get("hours", 0.0) or 0.0)
        if matched_name in staff_summary:
            rate = staff_summary[matched_name]["hourly_rate"]
        else:
            rec_rate = float(rec.get("hourly_rate", 0) or 0)
            rate = rec_rate if rec_rate > 0 else default_rate
            staff_summary[matched_name] = {
                "name": matched_name,
                "hourly_rate": rate,
                "allocated_budget": default_alloc,
                "total_hours": 0.0,
                "total_amount": 0,
                "record_count": 0,
                "last_date": "-",
                "last_work_datetime": "-",
                "is_wizet_registered": False,
                "records": []
            }

        amount = int(round(hours * rate)) if rate > 0 else 0
        staff_summary[matched_name]["total_hours"] = round(staff_summary[matched_name]["total_hours"] + hours, 2)
        staff_summary[matched_name]["total_amount"] += amount
        staff_summary[matched_name]["record_count"] += 1
        work_date = rec.get("work_date", "-")
        work_dt_disp = format_overtime_work_datetime(work_date, rec.get("time_range", ""), include_prefix=False)
        if staff_summary[matched_name]["last_date"] == "-" or work_date >= staff_summary[matched_name]["last_date"]:
            staff_summary[matched_name]["last_date"] = work_date
            staff_summary[matched_name]["last_work_datetime"] = work_dt_disp or work_date
        staff_summary[matched_name]["records"].append(rec)

        total_used_amount += amount
        total_used_hours = round(total_used_hours + hours, 2)

    # 학교 전체 연간 예산이 0이고 개인별 배정액 합계가 있으면 개인별 배정액 합계를 전체 예산으로 자동 활용
    sum_individual_alloc = sum(s["allocated_budget"] for s in staff_summary.values() if s["allocated_budget"] > 0)
    effective_annual_budget = annual_budget if annual_budget > 0 else sum_individual_alloc

    remaining_budget = max(0.0, effective_annual_budget - total_used_amount) if effective_annual_budget > 0 else 0.0
    usage_ratio = (total_used_amount / effective_annual_budget) if effective_annual_budget > 0 else 0.0
    is_global_warning = (effective_annual_budget > 0) and (total_used_amount >= (effective_annual_budget * (2.0 / 3.0)))

    # 각 교직원별 남은 가능시간 및 2/3 경보 여부 계산 (개인별 배정액이 있으면 개인별 배정액 우선, 없으면 학교 전체 잔여예산 기준)
    for name, sinfo in staff_summary.items():
        rate = sinfo["hourly_rate"]
        alloc = sinfo["allocated_budget"]
        used_amt = sinfo["total_amount"]

        if rate <= 0:
            # 아직 시간당 단가를 입력하지 않은 상태 -> 시간 누계만 표시하고 금액/가능시간은 '단가 미입력' 상태로 안내
            sinfo["rate_configured"] = False
            sinfo["budget_configured"] = (alloc > 0 or effective_annual_budget > 0)
            sinfo["remaining_possible_hours"] = None
            sinfo["is_staff_warning"] = False
            sinfo["staff_usage_percent"] = 0.0
        else:
            sinfo["rate_configured"] = True
            if alloc > 0:
                sinfo["budget_configured"] = True
                staff_rem_budget = max(0.0, alloc - used_amt)
                sinfo["remaining_possible_hours"] = round(staff_rem_budget / rate, 1)
                sinfo["is_staff_warning"] = (used_amt >= (alloc * (2.0 / 3.0))) or is_global_warning
                sinfo["staff_usage_percent"] = round((used_amt / alloc) * 100, 1)
            elif effective_annual_budget > 0:
                sinfo["budget_configured"] = True
                sinfo["remaining_possible_hours"] = round(remaining_budget / rate, 1)
                sinfo["is_staff_warning"] = is_global_warning
                sinfo["staff_usage_percent"] = round(usage_ratio * 100, 1)
            else:
                sinfo["budget_configured"] = False
                sinfo["remaining_possible_hours"] = None
                sinfo["is_staff_warning"] = False
                sinfo["staff_usage_percent"] = 0.0

    default_rem_hours = round(remaining_budget / default_rate, 1) if (default_rate > 0 and effective_annual_budget > 0) else None
    any_staff_warning = any(s.get("is_staff_warning", False) for s in staff_summary.values())

    return {
        "annual_budget": int(effective_annual_budget),
        "raw_annual_budget": int(annual_budget),
        "default_hourly_rate": int(default_rate),
        "default_allocated_budget": int(default_alloc),
        "budget_configured": effective_annual_budget > 0,
        "rate_configured": default_rate > 0 or any(s.get("rate_configured") for s in staff_summary.values()),
        "total_used_amount": int(total_used_amount),
        "total_used_hours": round(total_used_hours, 2),
        "remaining_budget": int(remaining_budget),
        "usage_ratio": usage_ratio,
        "usage_percent": round(usage_ratio * 100, 1),
        "two_thirds_threshold": int(round(effective_annual_budget * (2.0 / 3.0))),
        "is_warning": is_global_warning or any_staff_warning,
        "default_remaining_hours": default_rem_hours,
        "staff_summary": staff_summary
    }


def normalize_work_date(raw_date: str) -> str:
    """
    날짜 문자열('2026.11.12', '2026-11-12', '26/11/12', '2026년 11월 12일' 등)을
    표준 'YYYY-MM-DD' 형식으로 정규화합니다.
    """
    if not raw_date:
        return ""
    s = str(raw_date).strip()
    m = re.search(r"(20\d{2}|\d{2})\s*[-./년]\s*(\d{1,2})\s*[-./월]\s*(\d{1,2})", s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if y < 100:
            y += 2000
        return f"{y:04d}-{mo:02d}-{d:02d}"
    return s


def normalize_time_range(raw_time_range: str) -> tuple:
    """
    시간 범위 문자열('16:30 ~ 20:30', '16:30~20:30', '16시30분-20시30분', '16.30~20.30' 등)을 분석하여
    (비교용 표준키 'HH:MM~HH:MM', 표시용 문자열 'HH:MM ~ HH:MM') 튜플로 반환합니다.
    """
    if not raw_time_range:
        return "", ""
    s = str(raw_time_range).strip()
    # OCR에서 숫자 0/1이 영문 O/I/l로 오인식된 경우 보정
    s_fixed = re.sub(r"(?<=\d)[Oo](?=\d|:|\s|$)", "0", s)
    s_fixed = re.sub(r"(?<=\d)[Il|](?=\d|:|\s|$)", "1", s_fixed)

    m = re.search(
        r"(\d{1,2})\s*[:.시;]\s*(\d{2})\s*분?\s*(?:~|-|∼|〜|–|—|ㅡ|一|부터)\s*(\d{1,2})\s*[:.시;]\s*(\d{2})",
        s_fixed
    )
    if m:
        sh, sm, eh, em = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
        key = f"{sh:02d}:{sm:02d}~{eh:02d}:{em:02d}"
        disp = f"{sh:02d}:{sm:02d} ~ {eh:02d}:{em:02d}"
        return key, disp

    compact = re.sub(r"\s+", "", s)
    return compact, s


def format_overtime_work_datetime(work_date: str, time_range: str = "", include_prefix: bool = False) -> str:
    """
    상신일자(기안일자)가 아닌 실제 '초과근무신청 시간외 근무신청 일자: 년,월,일, 시~시'를
    표준 누가기록 표시 형식으로 변환합니다.
    예) ('2026-12-28', '17:00 ~ 20:00')
      -> include_prefix=False: '2026년 12월 28일 17:00 ~ 20:00'
      -> include_prefix=True : '초과근무신청 시간외 근무신청 일자: 2026년 12월 28일 17:00 ~ 20:00'
    """
    norm_d = normalize_work_date(work_date or "")
    m_d = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", norm_d)
    if m_d:
        date_kor = f"{int(m_d.group(1))}년 {int(m_d.group(2)):02d}월 {int(m_d.group(3)):02d}일"
    else:
        date_kor = norm_d or (work_date or "").strip()

    _, tdisp = normalize_time_range(time_range or "")
    body = f"{date_kor} {tdisp}".strip() if tdisp else date_kor
    if include_prefix:
        return f"초과근무신청 시간외 근무신청 일자: {body}" if body else "초과근무신청 시간외 근무신청 일자:"
    return body


def is_similar_person_name(name1: str, name2: str) -> bool:
    """
    동일 행 반복 클릭 시 OCR이 성명 3글자 중 1글자(모음/받침 등)를 미세하게 다르게 읽은 경우에도
    동일인의 중복 클릭으로 판별할 수 있도록 검사합니다.
    """
    n1 = normalize_person_name(name1)
    n2 = normalize_person_name(name2)
    if not n1 or not n2:
        return False
    if n1 == n2:
        return True
    if len(n1) == len(n2) and len(n1) >= 3:
        matches = sum(1 for a, b in zip(n1, n2) if a == b)
        if matches >= len(n1) - 1:
            return True
    return False


def save_overtime_items_to_settings(items: list, skip_duplicates: bool = True) -> tuple:
    """
    인식된 시간외 근무 항목 리스트([{"drafter", "work_date", "time_range", "hours"}, ...])를
    설정 파일에 즉시 누가기록합니다.
    [중복 방지 핵심 규칙]
    1) 시간외 행에서 인식하는 날짜(work_date)와 시간(time_range)을 중복 방지 기준 데이터로 저장·비교합니다.
    2) 입력된 날짜와 시간이 같으면(동일 날짜 + 동일 시간대) 중복으로 판단하여 입력되지 않습니다.
    3) 날짜는 같으나 시간이 다르면(동일 날짜 + 다른 시간대) 새로운 데이터로 저장하고 누가시간에 합산됩니다.
    반환값: (saved_records, skipped_duplicates)
    """
    with _SETTINGS_LOCK:
        app_settings = load_settings()
        known_names = get_all_known_staff_names(app_settings)
        staff_rates = app_settings.get("staff_rates", {})
        peer_cache = app_settings.get("peer_schedules_cache", {})
        def_rate = int(app_settings.get("default_hourly_rate", 0) or 0)
        def_alloc = int(app_settings.get("default_allocated_budget", 0) or 0)
        records = app_settings.get("overtime_records", [])

        # 기존 저장된 기록들의 (정규화이름, 표준날짜, 표준시간대, 근무시간) 목록 구성
        existing_entries = []
        for r in records:
            r_drafter = normalize_person_name(r.get("drafter", ""))
            r_date = normalize_work_date(r.get("work_date", ""))
            r_time_key, _ = normalize_time_range(r.get("time_range", ""))
            r_hours = float(r.get("hours", 0.0) or 0.0)
            existing_entries.append({
                "drafter": r_drafter,
                "date": r_date,
                "time_key": r_time_key,
                "hours": r_hours
            })

        saved = []
        duplicates = []

        for d in items:
            raw_drafter = str(d.get("drafter", "")).strip()
            raw_date = str(d.get("work_date", "")).strip()
            raw_time = str(d.get("time_range", "")).strip()
            hours = float(d.get("hours", 0.0) or 0.0)

            if not raw_drafter or not raw_date or hours <= 0 or is_invalid_dummy_staff_name(raw_drafter):
                continue

            work_date = normalize_work_date(raw_date)
            time_key, time_disp = normalize_time_range(raw_time)
            drafter = resolve_matching_staff_name(raw_drafter, known_names)
            norm_drafter = normalize_person_name(drafter)

            if skip_duplicates:
                is_dup = False
                for ex in existing_entries:
                    # 날짜가 다르면 중복이 아님
                    if ex["date"] != work_date:
                        continue
                    # 동일인(또는 동일 행 반복 클릭 시 OCR 1글자 오차 범위 내 이름)인지 확인
                    if not is_similar_person_name(ex["drafter"], norm_drafter):
                        continue
                    # 날짜가 같고 시간대(time_key)까지 같으면 중복! (시간대가 다르면 중복이 아니므로 저장 및 합산!)
                    if ex["time_key"] == time_key:
                        is_dup = True
                        break
                    # 만약 한쪽이 구체적인 HH:MM~HH:MM이 아닌 '4시간' 형태인데 시간(hours)이 같다면 중복 처리
                    if ("~" not in ex["time_key"] or "~" not in time_key) and abs(ex["hours"] - hours) < 0.01:
                        is_dup = True
                        break

                if is_dup:
                    duplicates.append({
                        "drafter": drafter,
                        "work_date": work_date,
                        "time_range": time_disp,
                        "hours": hours
                    })
                    continue

            # 같은 날짜라도 다른 시간대이거나 신규 날짜인 경우 확인 (누가시간 합산 표시용 메타데이터)
            same_date_diff_time = any(
                ex["date"] == work_date and is_similar_person_name(ex["drafter"], norm_drafter) and ex["time_key"] != time_key
                for ex in existing_entries
            )

            existing_entries.append({
                "drafter": norm_drafter,
                "date": work_date,
                "time_key": time_key,
                "hours": hours
            })

            if drafter not in known_names:
                known_names.append(drafter)

            if drafter in staff_rates:
                info = staff_rates[drafter]
                rate = int(info.get("hourly_rate", def_rate) if isinstance(info, dict) else info)
            else:
                rate = def_rate
                staff_rates[drafter] = {
                    "hourly_rate": rate,
                    "allocated_budget": def_alloc,
                    "role": "teacher"
                }

            if drafter not in peer_cache:
                peer_cache[drafter] = {"role": "teacher", "schedules": []}

            amount = int(round(hours * rate)) if rate > 0 else 0
            work_dt_full = format_overtime_work_datetime(work_date, time_disp, include_prefix=True)
            user_raw = str(d.get("raw_text", "")).strip()
            rec = {
                "id": str(uuid.uuid4()),
                "drafter": drafter,
                "work_date": work_date,
                "time_range": time_disp,
                "time_key": time_key,
                "work_datetime_text": work_dt_full,
                "hours": hours,
                "hourly_rate": rate,
                "amount": amount,
                "same_date_added": same_date_diff_time,
                "raw_text": user_raw if user_raw.startswith("[수동기록]") else f"{work_dt_full} ({drafter})",
                "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            }
            records.append(rec)
            saved.append(rec)

        if saved:
            excluded_list = list(app_settings.get("excluded_overtime_staff", []) or [])
            saved_norms = {normalize_person_name(r.get("drafter", "")) for r in saved}
            excluded_list = [x for x in excluded_list if normalize_person_name(x) not in saved_norms]
            save_settings_dict({
                "staff_rates": staff_rates,
                "peer_schedules_cache": peer_cache,
                "overtime_records": records,
                "excluded_overtime_staff": excluded_list
            })

        return saved, duplicates


def cancel_overtime_items_in_settings(items: list) -> tuple:
    """
    '초과근무 기결취소' 항목 리스트([{"drafter", "work_date", "time_range", "hours"}, ...])에 해당하는
    기존 초과근무 누가기록을 삭제하고 합계 시간에서 차감합니다.
    매칭 우선순위:
      1) 동일인 + 동일 신청일자(work_date) + 동일 신청시간대(time_key)
      2) 동일인 + 동일 신청일자 + 동일 근무시간(hours)
      3) 시간대가 없는 일자 단독 기결취소인 경우 동일인 + 동일 신청일자의 기록 전체 삭제
    반환값: (removed_records, not_found_items)
    """
    with _SETTINGS_LOCK:
        app_settings = load_settings()
        records = list(app_settings.get("overtime_records", []))
        removed = []
        not_found = []

        for d in items:
            raw_drafter = str(d.get("drafter", "")).strip()
            raw_date = str(d.get("work_date", "")).strip()
            raw_time = str(d.get("time_range", "")).strip()
            hours = float(d.get("hours", 0.0) or 0.0)

            if not raw_drafter or not raw_date:
                continue

            norm_drafter = normalize_person_name(raw_drafter)
            work_date = normalize_work_date(raw_date)
            time_key, time_disp = normalize_time_range(raw_time)

            matched_indices = []
            # 1순위: (기안자 + 날짜 + 정확한 시간대) 일치
            if time_key:
                for idx, r in enumerate(records):
                    r_d = normalize_person_name(r.get("drafter", ""))
                    r_date = normalize_work_date(r.get("work_date", ""))
                    r_tkey, _ = normalize_time_range(r.get("time_range", ""))
                    if r_date == work_date and is_similar_person_name(r_d, norm_drafter) and r_tkey == time_key:
                        matched_indices.append(idx)
                        break

            # 2순위: (기안자 + 날짜 + 동일 근무시간) 일치
            if not matched_indices and hours > 0:
                for idx, r in enumerate(records):
                    r_d = normalize_person_name(r.get("drafter", ""))
                    r_date = normalize_work_date(r.get("work_date", ""))
                    r_hrs = float(r.get("hours", 0.0) or 0.0)
                    if r_date == work_date and is_similar_person_name(r_d, norm_drafter) and abs(r_hrs - hours) < 0.01:
                        matched_indices.append(idx)
                        break

            # 3순위: 시간대/시간이 생략된 기결취소(날짜만 존재)인 경우 해당 날짜의 해당 직원 기록 삭제
            if not matched_indices and not time_key and hours <= 0:
                for idx, r in enumerate(records):
                    r_d = normalize_person_name(r.get("drafter", ""))
                    r_date = normalize_work_date(r.get("work_date", ""))
                    if r_date == work_date and is_similar_person_name(r_d, norm_drafter):
                        matched_indices.append(idx)

            if matched_indices:
                for idx in sorted(matched_indices, reverse=True):
                    removed.append(records.pop(idx))
            else:
                not_found.append({
                    "drafter": raw_drafter,
                    "work_date": work_date,
                    "time_range": time_disp or "-",
                    "hours": hours,
                })

        if removed:
            save_settings_dict({"overtime_records": records})

        return removed, not_found


def delete_overtime_staff(target_names: list, delete_records: bool = True) -> dict:
    """
    인사이동·사용자 변경 등을 감안하여 초과근무 대상자를 영구 삭제합니다.
    - staff_rates, peer_schedules_cache(해당 인원 캐시), overtime_records(delete_records=True 시)에서 제거하고,
      excluded_overtime_staff에 기록하여 네트워크 캐시로 자동 되살아나지 않도록 차단합니다.
    (단, 나중에 해당 이름으로 신규 초과근무가 기록되거나 세팅에서 직접 추가하면 다시 복원됩니다.)
    """
    if not target_names:
        return {"deleted_staff": [], "deleted_records_count": 0, "deleted_hours": 0.0}

    with _SETTINGS_LOCK:
        app_settings = load_settings()
        staff_rates = dict(app_settings.get("staff_rates", {}))
        peer_cache = dict(app_settings.get("peer_schedules_cache", {}))
        records = list(app_settings.get("overtime_records", []))
        excluded_list = list(app_settings.get("excluded_overtime_staff", []) or [])

        target_norms = {normalize_person_name(n) for n in target_names if n and normalize_person_name(n)}
        target_exact = {str(n).strip() for n in target_names if n and str(n).strip()}

        def _is_target(name_str: str) -> bool:
            s = str(name_str or "").strip()
            return (s in target_exact) or (normalize_person_name(s) in target_norms)

        deleted_staff = []
        for k in list(staff_rates.keys()):
            if _is_target(k):
                staff_rates.pop(k, None)
                if k not in deleted_staff:
                    deleted_staff.append(k)

        for k in list(peer_cache.keys()):
            if _is_target(k):
                peer_cache.pop(k, None)
                if k not in deleted_staff:
                    deleted_staff.append(k)

        deleted_rec_count = 0
        deleted_hours = 0.0
        if delete_records:
            kept_records = []
            for r in records:
                dname = str(r.get("drafter", "")).strip()
                if _is_target(dname):
                    deleted_rec_count += 1
                    deleted_hours += float(r.get("hours", 0.0) or 0.0)
                    if dname and dname not in deleted_staff:
                        deleted_staff.append(dname)
                else:
                    kept_records.append(r)
            records = kept_records

        for tn in target_norms:
            if tn and tn not in excluded_list:
                excluded_list.append(tn)

        save_settings_dict({
            "staff_rates": staff_rates,
            "peer_schedules_cache": peer_cache,
            "overtime_records": records,
            "excluded_overtime_staff": excluded_list
        })

        return {
            "deleted_staff": deleted_staff or list(target_exact),
            "deleted_records_count": deleted_rec_count,
            "deleted_hours": round(deleted_hours, 2),
        }


# ==============================================================================
# 본인(교사·관리자) 복무(출장·연가·조퇴·외출 등) 누가기록 관리
# ==============================================================================

def calculate_duty_hours(start_dt: str, end_dt: str) -> float:
    """
    복무(출장·연가·조퇴·외출 등) 시작/종료 일시('YYYY-MM-DD HH:MM')로부터 소요 시간을 계산합니다.
    - 당일 복무: 정확한 (종료 - 시작) 시간 (최대 8시간)
    - 다일 복무: 일수 × 8시간 기준 (시작일·종료일 부분시간 반영)
    """
    try:
        st = datetime.strptime(start_dt.strip(), "%Y-%m-%d %H:%M")
        ed = datetime.strptime(end_dt.strip(), "%Y-%m-%d %H:%M")
        if ed <= st:
            return 0.0
        if st.date() == ed.date():
            hrs = (ed - st).total_seconds() / 3600.0
            return round(min(8.0, hrs), 2)
        days = (ed.date() - st.date()).days + 1
        return round(days * 8.0, 2)
    except Exception:
        return 0.0


def add_duty_history_record(sched_type: str, start_dt: str, end_dt: str, label: str = "", raw_text: str = "") -> tuple:
    """
    교사·관리자의 나이스 출장·연가·조퇴·외출 일정을 영구 누가기록(duty_history)에 저장합니다.
    - 이미 종료된 과거 일정도 누가기록으로 정상 보존됩니다.
    - 동일한 (type, start, end) 기록은 중복 저장을 자동 방지합니다.
    반환값: (saved_record or None, is_duplicate: bool)
    """
    st = str(start_dt or "").strip()
    ed = str(end_dt or "").strip()
    if not st or not ed or ed <= st:
        return None, False

    dtype = "trip" if sched_type == "trip" else "leave"
    lbl = (label or "").strip() or ("출장" if dtype == "trip" else "연가")

    with _SETTINGS_LOCK:
        app_settings = load_settings()
        history = list(app_settings.get("duty_history", []) or [])

        for existing in history:
            if (
                existing.get("type") == dtype
                and existing.get("start") == st
                and existing.get("end") == ed
            ):
                return None, True

        rec = {
            "id": str(uuid.uuid4()),
            "type": dtype,
            "label": lbl,
            "start": st,
            "end": ed,
            "hours": calculate_duty_hours(st, ed),
            "raw_text": (raw_text or "")[:200],
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        history.append(rec)
        history.sort(key=lambda x: (x.get("start", ""), x.get("created_at", "")), reverse=True)
        save_settings_dict({"duty_history": history})
        return rec, False


def update_duty_history_record(old_start: str, old_end: str, sched_type: str, new_start: str, new_end: str, label: str = ""):
    """스케줄이 수정될 때 duty_history의 대응 기록도 함께 갱신합니다."""
    with _SETTINGS_LOCK:
        app_settings = load_settings()
        history = list(app_settings.get("duty_history", []) or [])
        updated = False
        for r in history:
            if r.get("start") == old_start and r.get("end") == old_end and r.get("type") == sched_type:
                r["start"] = new_start
                r["end"] = new_end
                if label:
                    r["label"] = label
                r["hours"] = calculate_duty_hours(new_start, new_end)
                updated = True
                break
        if updated:
            history.sort(key=lambda x: (x.get("start", ""), x.get("created_at", "")), reverse=True)
            save_settings_dict({"duty_history": history})


def remove_duty_history_record(rec_id: str) -> bool:
    with _SETTINGS_LOCK:
        app_settings = load_settings()
        history = list(app_settings.get("duty_history", []) or [])
        new_hist = [r for r in history if r.get("id") != rec_id]
        if len(new_hist) == len(history):
            return False
        save_settings_dict({"duty_history": new_hist})
        return True


def clear_duty_history():
    save_settings_dict({"duty_history": []})


def get_duty_history_summary(app_settings: dict = None) -> dict:
    """
    저장된 본인 복무 누가기록(duty_history)의 출장·연가별 건수 및 누적 시간을 집계합니다.
    """
    if app_settings is None:
        app_settings = load_settings()
    history = list(app_settings.get("duty_history", []) or [])
    trip_count = 0
    trip_hours = 0.0
    leave_count = 0
    leave_hours = 0.0
    for r in history:
        if not isinstance(r, dict):
            continue
        hrs = float(r.get("hours", 0.0) or 0.0)
        if hrs <= 0 and r.get("start") and r.get("end"):
            hrs = calculate_duty_hours(r["start"], r["end"])
        if r.get("type") == "trip":
            trip_count += 1
            trip_hours += hrs
        else:
            leave_count += 1
            leave_hours += hrs
    return {
        "trip_count": trip_count,
        "trip_hours": round(trip_hours, 2),
        "leave_count": leave_count,
        "leave_hours": round(leave_hours, 2),
        "total_count": trip_count + leave_count,
        "total_hours": round(trip_hours + leave_hours, 2),
        "records": history,
    }


def remove_duplicate_overtime_records() -> tuple:
    """
    저장된 시간외 근무 누가기록(overtime_records)에서
    동일한 [기안자명 + 신청일자(work_date) + 신청시간대(time_range)]를 가진 중복 기록을 찾아 제거합니다.
    (단, 날짜가 같더라도 신청시간대가 다르면 정상 기록이므로 유지합니다.)
    반환값: (제거된 건수, 제거된 기록 리스트)
    """
    with _SETTINGS_LOCK:
        app_settings = load_settings()
        records = app_settings.get("overtime_records", [])
        seen_entries = []
        unique_records = []
        removed_records = []

        for r in records:
            drafter_norm = normalize_person_name(str(r.get("drafter", "")).strip())
            wdate = normalize_work_date(str(r.get("work_date", "")).strip())
            tkey, tdisp = normalize_time_range(str(r.get("time_range", "")).strip())
            hrs = float(r.get("hours", 0.0) or 0.0)

            r["work_date"] = wdate
            r["time_range"] = tdisp
            r["time_key"] = tkey

            is_dup = False
            for ex in seen_entries:
                if ex["date"] == wdate and is_similar_person_name(ex["drafter"], drafter_norm):
                    if ex["time_key"] == tkey:
                        is_dup = True
                        break
                    if ("~" not in ex["time_key"] or "~" not in tkey) and abs(ex["hours"] - hrs) < 0.01:
                        is_dup = True
                        break

            if is_dup:
                removed_records.append(r)
            else:
                seen_entries.append({
                    "drafter": drafter_norm,
                    "date": wdate,
                    "time_key": tkey,
                    "hours": hrs
                })
                unique_records.append(r)

        if removed_records:
            save_settings_dict({"overtime_records": unique_records})

        return len(removed_records), removed_records

