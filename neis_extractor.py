import os
import re
import sys
import atexit
import threading
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QPixmap
import settings


def normalize_date(year_str: str, month_str: str, day_str: str) -> str:
    y = int(year_str)
    if y < 100:
        y += 2000
    m = int(month_str)
    d = int(day_str)
    return f"{y:04d}-{m:02d}-{d:02d}"


def calculate_hours_from_range(sh: int, sm: int, eh: int, em: int, deduct_one_hour: bool = False) -> float:
    start_mins = sh * 60 + sm
    end_mins = eh * 60 + em
    if end_mins < start_mins:
        end_mins += 24 * 60
    diff_mins = max(0, end_mins - start_mins)
    hours = diff_mins / 60.0
    if deduct_one_hour and hours > 1.0:
        hours = max(0.0, hours - 1.0)
    return round(hours, 2)


# 한국인 성씨 목록 (기안자 성명 판별 시 '완결', '진행', '초과근무', '시간외' 등 비인명 단어 오인식을 원천 차단)
KOREAN_SURNAMES = set(
    "김이박최정강조윤장임한오서신권황안송전홍유고문양손배조백허유남심노정하곽성차주우구신임나전민유진지엄채원천방공강현함변염양변여추노도소신석선설마길주연방위표명기반왕금옥육인맹제모장남탁국여진어은편구용"
    "독고동방사공선우제갈황보남궁서문"
)

# 나이스 결재/복무 화면에서 절대 기안자(사람 이름)가 될 수 없는 행정·결재·상태 용어 및 OCR 오인식 변형 사전
EXCLUDE_KOREAN_WORDS = {
    # 결재 상태 및 버튼 용어 ('완결', '진행', '기안' 등이 이름으로 오인되는 현상 완벽 차단)
    "완결", "완춑", "완겨", "완결함", "진행", "진행중", "미결", "전결", "대결", "후결", "보류", "반려", "회수",
    "상신", "기안", "검토", "협조", "결재", "승인", "열람", "공람", "시행", "발송", "발신", "수신",
    "접수", "배부", "재기안", "취소", "기결", "기결취소", "기결취", "취소신청", "완료", "대기", "결재대기", "결재다기", "결재완결", "결재진행",
    "기안한문서", "결재할문서", "결재한문서", "문서함", "개인문서함", "부서문서함", "문서처리",
    # 복무 및 초과근무 용어 (OCR 오인식 변형 및 위젯 UI 단어 포함)
    "초과근무", "초과근", "조과근", "조과근무", "초과근무신청", "시간외", "시간외근무", "근무신청", "근무신청일자",
    "신청일자", "근무일자", "기안일자", "결재일자", "문서번호", "등록번호", "문서제목", "제목",
    "결재자", "결재자명", "최종결재자", "결재선", "결재정보", "결재상태", "진행상태", "상태",
    "기안자", "기안자명", "신청자", "신청자명", "성명", "작성자", "대상자", "근무자", "사용자",
    "교장", "교감", "교사", "선생님", "주무관", "실무사", "행정실장", "교무부장", "연구부장", "부장",
    "구분", "사유", "목적", "시간", "일자", "날짜", "오후", "오전", "합계", "총계", "소계", "누계",
    "단가", "누적", "내역", "전송", "공지", "세팅", "예산", "총액", "잔여", "소진", "경보", "정상",
    "가능", "남은", "관리", "위젯", "일정", "오늘", "내일", "이번",
    "평일", "휴일", "공휴일", "토요일", "일요일", "월요일", "화요일", "수요일", "목요일", "금요일",
    "근무", "신청", "문서", "내용", "비고", "첨부", "붙임", "안내", "알림", "확인", "조회",
    "부서", "직위", "직급", "학교", "초등학교", "중학교", "고등학교", "교육청", "유치원",
    "전북", "특별자치도", "나이스", "시스템", "닫기", "저장", "수정", "삭제", "등록", "추가",
    "출장", "연가", "조퇴", "지각", "외출", "복무", "병가", "공가", "특별휴가", "휴가",
    "검색", "목록", "출력", "인쇄", "파일", "다운로드", "선택", "전체", "기본", "상세",
    "선택됨", "선택안됨", "선택함", "미선택", "선택해제", "체크됨", "체크안됨", "체크", "해제됨", "해제",
    "해당", "해당없", "해당없음", "없음", "있음", "구분없음", "내용없음", "사유없음", "비고없음", "첨부없음", "파일없음",
    "미확인", "미등록", "미입력", "미제출", "미승인", "미적용", "펼침", "접힘", "정렬", "항목",
    "이전", "다음", "처음", "마지막", "권한", "유형", "정보", "현황", "예정", "종료", "마감",
    "신규", "기존", "자동", "수동", "임시", "지정", "제출", "처리", "표시", "설정", "변경", "보기", "열기", "여부", "사항",
    "공개", "비공개", "부분공개", "일반", "보안", "긴급", "중요",
    "시청시간", "신청시간", "근무시간", "인정시간", "실근무", "사전신청", "사후확인"
}

EXCLUDE_SUBSTRINGS = (
    "선택", "해당", "없음", "있음", "체크", "해제",
    "초과", "조과", "시간외", "근무", "신청", "결재", "기안", "완결", "완겨", "승인", "대기",
    "전결", "반려", "기결", "취소", "일자", "문서", "제목", "사유", "목적", "상태", "구분", "학교", "단가",
    "출장", "연가", "조퇴", "외출", "복무", "수당", "합계", "오전", "오후", "평일", "휴일",
    "첨부", "파일", "항목", "목록", "조회", "검색", "등록", "수정", "삭제", "확인", "적용",
    "미결", "열람", "공람", "접수", "발송", "시행", "배부", "협조", "검토", "상신", "보류", "회수",
    "완료", "진행", "가능", "불가", "누적", "누계", "예산", "잔여", "소진", "경보", "전송", "공지",
    "세팅", "시간", "날짜", "기간", "일시", "권한", "유형", "정보", "여부", "사항"
)


def is_overtime_cancellation_text(text: str) -> bool:
    """
    '초과근무 기결취소', '초과근무신청 기결취소', '시간외근무 기결취소', '기결 취소' 등
    기결취소(기존 초과근무 누가기록 삭제 및 합계시간 차감 대상) 여부를 판별합니다.
    """
    if not text:
        return False
    compact = re.sub(r"\s+", "", text)
    cancel_keywords = (
        "기결취소", "초과근무취소", "초과근무신청취소", "시간외취소", "시간외근무취소",
        "근무신청취소", "결재취소", "초과취소", "기결취"
    )
    if any(k in compact for k in cancel_keywords):
        return True
    if ("초과" in compact or "조과" in compact or "시간외" in compact) and "취소" in compact:
        return True
    return False


def is_valid_person_name_token(token: str, admin_names: set = None, known_names: list = None) -> bool:
    """
    추출된 토큰이 실제 기안자(교직원 성명)일 수 있는지 엄격히 검사합니다.
    - '완결', '완겨', '단가', '전결', '승인', '초과근무', '조과근' 등 비인명 단어 완벽 차단
    - 관리자(결재자: 교장/교감) 이름 차단
    - 한국인 성씨로 시작하는 2~4글자 한글 성명만 허용
    """
    if not token:
        return False
    clean = token.strip()
    if settings.is_invalid_dummy_staff_name(clean):
        return False
    base = settings.normalize_person_name(clean)
    if not base or len(base) < 2 or len(base) > 4:
        return False
    if not re.match(r"^[가-힣]{2,4}$", base):
        return False
    if clean in EXCLUDE_KOREAN_WORDS or base in EXCLUDE_KOREAN_WORDS:
        return False
    if base.endswith(("됨", "없음", "있음", "안됨", "여부", "사항")):
        return False
    for sub in EXCLUDE_SUBSTRINGS:
        if sub in base:
            return False
    if admin_names:
        for adm in admin_names:
            if not adm:
                continue
            if clean == adm or base == adm:
                return False
            # OCR에서 결재자 이름 받침이 하나 빠진 경우(예: '황석인' -> '황석이', '최상진' -> '최상지')도 결재자로 간주하여 제외
            if len(adm) == 3 and len(base) == 3 and base[:2] == adm[:2]:
                return False

    # 첫 글자(또는 앞 2글자 복성)가 한국인 성씨인지 확인
    if base[0] in KOREAN_SURNAMES or base[:2] in KOREAN_SURNAMES:
        return True

    return False


def get_admin_approver_names() -> set:
    """
    결재자(교장/교감)의 이름이 기안자명으로 잘못 들어가는 것을 방지하기 위해
    현재 관리자 본인 이름 및 캐시된 교장/교감 이름을 반환합니다.
    """
    admins = set()
    try:
        app_settings = settings.load_settings()
        my_name = app_settings.get("name", "").strip()
        my_role = app_settings.get("role", "")
        if my_name and my_role in ("principal", "vice_principal"):
            admins.add(my_name)
            admins.add(settings.normalize_person_name(my_name))
        for pname, pinfo in app_settings.get("peer_schedules_cache", {}).items():
            if isinstance(pinfo, dict) and pinfo.get("role") in ("principal", "vice_principal"):
                admins.add(pname)
                admins.add(settings.normalize_person_name(pname))
    except Exception:
        pass
    return admins


def extract_drafter_from_row_segments(segments: list, known_names: list, admin_names: set,
                                      drafter_col_x: tuple = None, approver_col_x: tuple = None,
                                      dt_end_str: str = "") -> str:
    """
    한 줄(Row) 내의 컬럼 세그먼트들에서 기안자명을 정확히 추출합니다.
    1) 헤더에서 '기안자' 컬럼 X좌표 범위(drafter_col_x)가 파악되었다면 해당 X좌표 범위의 이름을 최우선 선택
    2) 문서제목('초과근무신청 시간외 근무신청 일자: YYYY-MM-DD HH:MM~HH:MM') 텍스트 부분은 먼저 제거하고,
       그 오른쪽에 위치한 첫 번째 인물 컬럼(기안자)을 선택하며 결재자 컬럼/결재자 이름/완결 상태어는 제외합니다.
    """
    # 1. X좌표 기반 '기안자' 헤더 컬럼 매칭
    if drafter_col_x is not None:
        col_min, col_max = drafter_col_x
        col_center = (col_min + col_max) / 2.0
        best_cand = ""
        best_dist = 999999.0
        for seg in segments:
            if not isinstance(seg, dict):
                continue
            sx = seg.get("x", 0)
            sw = seg.get("w", 0)
            scenter = sx + sw / 2.0
            if abs(scenter - col_center) <= 130:
                if approver_col_x:
                    app_center = (approver_col_x[0] + approver_col_x[1]) / 2.0
                    if abs(scenter - app_center) < abs(scenter - col_center):
                        continue
                txt = seg.get("text", "").strip()
                for tok in re.findall(r"[가-힣]{2,4}(?:\([0-9\-]+\))?", txt):
                    if is_valid_person_name_token(tok, admin_names, known_names):
                        dist = abs(scenter - col_center)
                        if dist < best_dist:
                            best_dist = dist
                            best_cand = settings.resolve_matching_staff_name(tok, known_names)
        if best_cand:
            return best_cand

    # 결재자 컬럼에 해당하는 세그먼트는 제외하고 텍스트 조합
    filtered_texts = []
    for seg in segments:
        if isinstance(seg, dict):
            if approver_col_x is not None:
                scenter = seg.get("x", 0) + seg.get("w", 0) / 2.0
                app_center = (approver_col_x[0] + approver_col_x[1]) / 2.0
                if abs(scenter - app_center) <= 90:
                    continue
            filtered_texts.append(seg.get("text", ""))
        else:
            filtered_texts.append(str(seg))

    row_text = "  ".join(filtered_texts)

    # 2. '결재자: OOO', '최종결재자: OOO' 패턴 마스킹 제거
    row_text_clean = re.sub(
        r"(?:결\s*재\s*자(?:\s*명)?|최\s*종\s*결\s*재(?:\s*자)?|승\s*인\s*자)\s*[:：|]?\s*[가-힣]{2,5}",
        " ",
        row_text
    )

    # 3. 명시적 '기안자 / 신청자 / 근무자 / 대상자 / 성명' 라벨 패턴
    label_patterns = [
        r"(?:기\s*안\s*자(?:\s*명)?|신\s*청\s*자(?:\s*명)?|성\s*명|작\s*성\s*자|대\s*상\s*자|근\s*무\s*자)\s*[:：|]?\s*([가-힣]{2,5}(?:\([0-9\-]+\))?)",
        r"([가-힣]{2,4})\s*\(\s*(?:교사|선생님|주무관|실무사|행정|기간제|강사)\s*\)",
        r"(?:교사|선생님|주무관|실무사|교무)\s+([가-힣]{2,4})"
    ]
    for pat in label_patterns:
        for m in re.findall(pat, row_text_clean):
            cand = m.strip()
            if is_valid_person_name_token(cand, admin_names, known_names):
                return settings.resolve_matching_staff_name(cand, known_names)

    # 4. 문서제목('초과근무신청 시간외 근무신청 일자: YYYY-MM-DD HH:MM~HH:MM') 앞부분에서 오인식된 단어('조과근' 등)가
    # 이름으로 잡히지 않도록, 날짜/시간 범위 문자열이 있으면 그 뒷부분(오른쪽 컬럼)부터 좌->우 순서대로 우선 탐색!
    search_parts = [row_text_clean]
    if dt_end_str and dt_end_str in row_text_clean:
        idx = row_text_clean.find(dt_end_str) + len(dt_end_str)
        right_part = row_text_clean[idx:]
        left_part = row_text_clean[:row_text_clean.find(dt_end_str)]
        search_parts = [right_part, left_part]

    # 5. 각 영역(오른쪽 기안자 컬럼 우선 -> 왼쪽 보조)에서 좌->우 순서로 첫 번째 유효 성명 추출
    # (나이스 테이블 순서: [문서제목] -> [기안자] -> [기안일자] -> [결재자] -> [결재상태(완결)])
    for part in search_parts:
        if not part or not part.strip():
            continue
        tokens = re.findall(r"(?<![가-힣])([가-힣]{2,4}(?:\([0-9\-]+\))?)(?![가-힣])", part)
        for tok in tokens:
            if is_valid_person_name_token(tok, admin_names, known_names):
                return settings.resolve_matching_staff_name(tok, known_names)

        if known_names:
            best_k = ""
            best_pos = 999999
            for kname in known_names:
                if not is_valid_person_name_token(kname, admin_names, known_names):
                    continue
                base_k = settings.normalize_person_name(kname)
                pos = part.find(kname)
                if pos < 0 and len(base_k) >= 2:
                    pos = part.find(base_k)
                if 0 <= pos < best_pos:
                    best_pos = pos
                    best_k = kname
            if best_k:
                return best_k

    return ""


_OVERTIME_DATE_PAT = re.compile(
    r"(20\d{2}|\d{2})\s*[-./년]\s*(\d{1,2})\s*[-./월]\s*(\d{1,2})\s*일?\.?(?:\s*\([월화수목금토일]\))?"
)

_OVERTIME_TIME_RANGE_PAT = re.compile(
    r"(?:"
    r"(\d{1,2})\s*[:.;]\s*(\d{2})\s*분?\s*(?:~|-|∼|〜|～|–|—|ㅡ|一|부터)\s*"
    r"(?:(?:20\d{2}|\d{2})\s*[-./년]\s*\d{1,2}\s*[-./월]\s*\d{1,2}\s*일?\.?(?:\s*\([월화수목금토일]\))?\s*)?"
    r"(\d{1,2})\s*[:.;]\s*(\d{2})\s*분?"
    r"|"
    r"(\d{1,2})\s*시(?!간)(?:\s*(\d{1,2})\s*분)?\s*(?:~|-|∼|〜|～|–|—|ㅡ|一|부터)\s*"
    r"(?:(?:20\d{2}|\d{2})\s*[-./년]\s*\d{1,2}\s*[-./월]\s*\d{1,2}\s*일?\.?(?:\s*\([월화수목금토일]\))?\s*)?"
    r"(\d{1,2})\s*시(?!간)(?:\s*(\d{1,2})\s*분)?"
    r"|"
    r"(?<!\d)(\d{1,2})\s*(?:~|-|∼|〜|～|부터)\s*(\d{1,2})\s*시(?!간)"
    r")"
)

_SUBMIT_DATE_PREFIX_RE = re.compile(r"(?:상신일|기안일|결재일|등록일|작성일|제출일)(?:자)?\s*[:：|]?\s*$")
_WORK_DATE_PREFIX_RE = re.compile(
    r"(?:초과근무신청|시간외\s*근무신청|시간외\s*근무|초과근무|근무신청|근무일자|시간외|일자|날짜)\s*[:：]?\s*$"
)


def _unpack_time_range_match(tm) -> tuple:
    """
    _OVERTIME_TIME_RANGE_PAT 매치에서 (sh, sm, eh, em) 정수 튜플을 반환합니다.
    ('17:00~20:00', '17시~20시', '17시 30분~20시', '17~20시' 모두 지원)
    """
    g = tm.groups()
    if g[0] is not None:
        sh, sm, eh, em = int(g[0]), int(g[1]), int(g[2]), int(g[3])
    elif g[4] is not None:
        sh, sm = int(g[4]), int(g[5] or 0)
        eh, em = int(g[6]), int(g[7] or 0)
    else:
        sh, sm, eh, em = int(g[8]), 0, int(g[9]), 0
    if 0 <= sh <= 23 and 0 <= sm <= 59 and 0 <= eh <= 24 and 0 <= em <= 59:
        if (eh * 60 + em) != (sh * 60 + sm):
            return sh, sm, eh, em
    return None


def _score_overtime_date_match(text: str, dm, tm_start: int = None) -> tuple:
    """
    텍스트 내 여러 날짜(상신일자/기안일자 vs '초과근무신청 시간외 근무신청 일자: YYYY-MM-DD') 중
    상신일자가 아닌 실제 '시간외 근무신청 일자'에 최고 점수를 부여합니다.
    """
    prefix = text[max(0, dm.start() - 36):dm.start()]
    # 같은 파이프(|) 셀 범위 확인
    seg_left = text.rfind("|", 0, dm.start())
    seg_right = text.find("|", dm.end())
    seg_text = text[(seg_left + 1 if seg_left >= 0 else 0):(seg_right if seg_right >= 0 else len(text))]

    score = 0
    if _SUBMIT_DATE_PREFIX_RE.search(prefix):
        score -= 200
    if _WORK_DATE_PREFIX_RE.search(prefix):
        score += 120
    if any(k in seg_text for k in ("초과근무", "시간외", "근무신청", "일자:", "일자 :", "기결취소")):
        score += 80
    elif "|" in text:
        # 별도 컬럼에 날짜만 단독으로 있는 경우(대부분 우측 상신일자/기안일자 컬럼) 감점
        if re.fullmatch(r"[\s0-9\-./년월일()]+", seg_text.strip()):
            score -= 60

    dist_penalty = 0
    if tm_start is not None:
        # 시간 범위 바로 앞의 날짜 우대 (단, 상신일자 감점보다 우선하지 않음)
        if dm.end() <= tm_start:
            gap = tm_start - dm.end()
            if gap <= 45 and "|" not in text[dm.end():tm_start]:
                score += 90
            dist_penalty = -gap
        else:
            dist_penalty = -(dm.start() - tm_start + 500)

    return (score, dist_penalty)


def _extract_overtime_pairs_from_text(text: str) -> list:
    """
    한 행(또는 병합된 줄)에서 상신일자(기안일자)를 제외하고
    실제 '초과근무신청 시간외 근무신청 일자: 년,월,일, 시~시' 목록을 추출합니다.
    반환값: [{"work_date": str, "sh": int, "sm": int, "eh": int, "em": int, "span_text": str}, ...]
    """
    if not text:
        return []

    date_matches = list(_OVERTIME_DATE_PAT.finditer(text))
    time_matches = list(_OVERTIME_TIME_RANGE_PAT.finditer(text))
    if not date_matches or not time_matches:
        return []

    pairs = []
    for tm in time_matches:
        unpacked = _unpack_time_range_match(tm)
        if not unpacked:
            continue
        sh, sm, eh, em = unpacked
        # 모든 날짜 후보 중 상신일자가 아닌 실제 시간외 근무신청 일자를 최고 점수로 선택
        best_dm = max(date_matches, key=lambda dm: _score_overtime_date_match(text, dm, tm.start()))
        try:
            work_date = normalize_date(*best_dm.groups())
        except Exception:
            continue
        span_start = min(best_dm.start(), tm.start())
        span_end = max(best_dm.end(), tm.end())
        pairs.append({
            "work_date": work_date,
            "sh": sh,
            "sm": sm,
            "eh": eh,
            "em": em,
            "span_text": text[span_start:span_end],
            "tm_text": tm.group(0),
        })
    return pairs


def _pick_best_overtime_date_only(text: str):
    """기결취소 등 시간대 없이 날짜만 있는 경우 상신일자를 피하고 실제 근무일자를 선택합니다."""
    date_matches = list(_OVERTIME_DATE_PAT.finditer(text or ""))
    if not date_matches:
        return None
    return max(date_matches, key=lambda dm: _score_overtime_date_match(text, dm, None))


def parse_neis_overtime_text(text: str, known_names: list = None, deduct_one_hour: bool = False,
                             ocr_rows_meta: list = None) -> list:
    """
    4세대 나이스(NEIS) 초과근무신청 / 시간외 근무신청 텍스트(단일 건 또는 다중 행 표)에서
    상신일자(기안일자)가 아닌 실제 '초과근무신청 시간외 근무신청 일자: 년,월,일, 시~시'와
    기안자명·근무 시간을 정확히 추출합니다.
    """
    if not text or not text.strip():
        return []

    if known_names is None:
        known_names = settings.get_all_known_staff_names()
    admin_names = get_admin_approver_names()

    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
    # OCR에서 숫자 사이 O/o -> 0, I/l -> 1 오인식 보정
    cleaned = re.sub(r"(?<=\d)[Oo](?=\d|:|\.|\s|$)", "0", cleaned)
    cleaned = re.sub(r"(?<=\d)[Il](?=\d|:|\.|\s|$)", "1", cleaned)
    lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]

    records = []

    def _make_record(drafter: str, work_date: str, sh: int, sm: int, eh: int, em: int, is_cancel: bool) -> dict:
        hours = calculate_hours_from_range(sh, sm, eh, em, deduct_one_hour)
        time_range = f"{sh:02d}:{sm:02d} ~ {eh:02d}:{em:02d}"
        wdt_text = settings.format_overtime_work_datetime(work_date, time_range, include_prefix=True)
        return {
            "drafter": drafter,
            "work_date": work_date,
            "time_range": time_range,
            "work_datetime_text": wdt_text,
            "hours": hours,
            "is_cancel": is_cancel,
            "raw_text": wdt_text
        }

    # 1. OCR 좌표 메타데이터(ocr_rows_meta)가 있는 경우
    if ocr_rows_meta:
        drafter_col_x = None
        approver_col_x = None
        for rmeta in ocr_rows_meta:
            for seg in rmeta.get("segments", []):
                stxt = re.sub(r"\s+", "", seg.get("text", ""))
                if any(k in stxt for k in ("기안자", "신청자", "성명", "근무자", "대상자")):
                    drafter_col_x = (seg["x"], seg["x"] + seg["w"])
                elif any(k in stxt for k in ("결재자", "최종결재", "승인자")):
                    approver_col_x = (seg["x"], seg["x"] + seg["w"])

        global_fallback_drafter = ""
        for r_idx, rmeta in enumerate(ocr_rows_meta):
            segs = rmeta.get("segments", [])
            row_str = "  |  ".join(s.get("text", "") for s in segs)
            row_is_cancel = is_overtime_cancellation_text(row_str)
            pairs = _extract_overtime_pairs_from_text(row_str)
            if not pairs:
                if row_is_cancel:
                    d_only_m = _pick_best_overtime_date_only(row_str)
                    if d_only_m:
                        row_drafter = extract_drafter_from_row_segments(
                            segs, known_names, admin_names, drafter_col_x, approver_col_x, dt_end_str=d_only_m.group(0)
                        ) or global_fallback_drafter
                        try:
                            work_date = normalize_date(*d_only_m.groups())
                            wdt_text = settings.format_overtime_work_datetime(work_date, "", include_prefix=True)
                            records.append({
                                "drafter": row_drafter,
                                "work_date": work_date,
                                "time_range": "",
                                "work_datetime_text": wdt_text,
                                "hours": 0.0,
                                "is_cancel": True,
                                "raw_text": f"초과근무 기결취소 일자: {work_date}"
                            })
                        except Exception:
                            pass
                        continue
                if re.search(r"(?:기\s*안\s*자|신\s*청\s*자|성\s*명|대\s*상\s*자|근\s*무\s*자)", row_str):
                    d_cand = extract_drafter_from_row_segments(segs, known_names, admin_names, drafter_col_x, approver_col_x)
                    if d_cand:
                        global_fallback_drafter = d_cand
                continue

            for p in pairs:
                row_drafter = extract_drafter_from_row_segments(
                    segs, known_names, admin_names, drafter_col_x, approver_col_x, dt_end_str=p["tm_text"]
                )
                if not row_drafter:
                    for adj_idx in (r_idx + 1, r_idx - 1, r_idx + 2, r_idx - 2):
                        if 0 <= adj_idx < len(ocr_rows_meta):
                            adj_segs = ocr_rows_meta[adj_idx].get("segments", [])
                            adj_str = "  |  ".join(s.get("text", "") for s in adj_segs)
                            if not _extract_overtime_pairs_from_text(adj_str):
                                adj_cand = extract_drafter_from_row_segments(
                                    adj_segs, known_names, admin_names, drafter_col_x, approver_col_x
                                )
                                if adj_cand:
                                    row_drafter = adj_cand
                                    break
                if not row_drafter:
                    row_drafter = global_fallback_drafter
                records.append(_make_record(row_drafter, p["work_date"], p["sh"], p["sm"], p["eh"], p["em"], row_is_cancel))

        if records and any(r.get("drafter") for r in records):
            return records
        records = []

    # 2. 줄(Line) 단위 다중 행 분석 (클립보드 복사 또는 텍스트 직접 수정 시)
    global_drafter = ""
    block_is_cancel = is_overtime_cancellation_text(cleaned) if len(lines) <= 5 else False
    for ln in lines:
        if not _extract_overtime_pairs_from_text(ln):
            if re.search(r"(?:기\s*안\s*자|신\s*청\s*자|성\s*명|대\s*상\s*자|근\s*무\s*자)", ln):
                segs = [s.strip() for s in re.split(r"\t+|\s{2,}|\|", ln) if s.strip()]
                cand = extract_drafter_from_row_segments(segs, known_names, admin_names)
                if cand:
                    global_drafter = cand

    all_segs = [s.strip() for s in re.split(r"\t+|\s{2,}|\||\n", cleaned) if s.strip()]
    single_block_drafter = extract_drafter_from_row_segments(all_segs, known_names, admin_names) if len(lines) <= 10 else ""

    for idx, ln in enumerate(lines):
        target_ln = ln
        pairs = _extract_overtime_pairs_from_text(target_ln)
        if not pairs and idx + 1 < len(lines) and not _extract_overtime_pairs_from_text(lines[idx + 1]):
            combined_two = ln + " " + lines[idx + 1]
            pairs = _extract_overtime_pairs_from_text(combined_two)
            if pairs:
                target_ln = combined_two
        if not pairs:
            if is_overtime_cancellation_text(target_ln):
                d_only_m = _pick_best_overtime_date_only(target_ln)
                if d_only_m:
                    segs = [s.strip() for s in re.split(r"\t+|\s{2,}|\|", target_ln) if s.strip()]
                    row_drafter = extract_drafter_from_row_segments(
                        segs, known_names, admin_names, dt_end_str=d_only_m.group(0)
                    ) or global_drafter or single_block_drafter
                    try:
                        work_date = normalize_date(*d_only_m.groups())
                        wdt_text = settings.format_overtime_work_datetime(work_date, "", include_prefix=True)
                        records.append({
                            "drafter": row_drafter,
                            "work_date": work_date,
                            "time_range": "",
                            "work_datetime_text": wdt_text,
                            "hours": 0.0,
                            "is_cancel": True,
                            "raw_text": f"초과근무 기결취소 일자: {work_date}"
                        })
                    except Exception:
                        pass
            continue

        row_is_cancel = is_overtime_cancellation_text(target_ln) or (
            block_is_cancel and len(lines) <= 4
        )
        segs = [s.strip() for s in re.split(r"\t+|\s{2,}|\|", target_ln) if s.strip()]
        for p in pairs:
            row_drafter = extract_drafter_from_row_segments(
                segs, known_names, admin_names, dt_end_str=p["tm_text"]
            )
            if not row_drafter:
                for adj_idx in (idx + 1, idx - 1, idx + 2, idx - 2, idx + 3):
                    if 0 <= adj_idx < len(lines) and not _extract_overtime_pairs_from_text(lines[adj_idx]):
                        adj_segs = [s.strip() for s in re.split(r"\t+|\s{2,}|\|", lines[adj_idx]) if s.strip()]
                        adj_cand = extract_drafter_from_row_segments(adj_segs, known_names, admin_names)
                        if adj_cand:
                            row_drafter = adj_cand
                            break
            if not row_drafter:
                row_drafter = global_drafter or single_block_drafter

            records.append(_make_record(row_drafter, p["work_date"], p["sh"], p["sm"], p["eh"], p["em"], row_is_cancel))

    if records:
        return records

    # 3. 날짜와 시간 범위가 줄바꿈으로 떨어진 경우 보조 파싱 (상신일자 배제 + 실제 시간외 근무신청 일자 최우선 선택)
    fallback_drafter = global_drafter or extract_drafter_from_row_segments(all_segs, known_names, admin_names)
    fallback_is_cancel = is_overtime_cancellation_text(cleaned)

    fallback_pairs = _extract_overtime_pairs_from_text(cleaned)
    if fallback_pairs:
        for p in fallback_pairs:
            records.append(_make_record(fallback_drafter, p["work_date"], p["sh"], p["sm"], p["eh"], p["em"], fallback_is_cancel))
    elif fallback_is_cancel:
        chosen_dm = _pick_best_overtime_date_only(cleaned)
        if chosen_dm:
            work_date = normalize_date(*chosen_dm.groups())
            wdt_text = settings.format_overtime_work_datetime(work_date, "", include_prefix=True)
            records.append({
                "drafter": fallback_drafter,
                "work_date": work_date,
                "time_range": "",
                "work_datetime_text": wdt_text,
                "hours": 0.0,
                "is_cancel": True,
                "raw_text": f"초과근무 기결취소 일자: {work_date}"
            })

    return records


def group_ocr_words_into_table_rows(words: list) -> tuple:
    """
    Windows OCR에서 추출된 단어들의 (x, y, w, h, text) 좌표를 분석하여:
    1) Y좌표(세로 위치)가 같은 단어들을 하나의 행(Row)으로 묶고,
    2) 행 내부에서 X좌표(가로 위치) 간격이 넓으면(테이블의 서로 다른 컬럼이면) '  |  ' 구분자로 분리합니다.
    """
    if not words:
        return "", []

    for w in words:
        w["cy"] = w["y"] + w["h"] / 2.0
        w["right"] = w["x"] + w["w"]

    words_sorted_y = sorted(words, key=lambda item: item["cy"])

    rows = []
    for w in words_sorted_y:
        placed = False
        for r in rows:
            avg_h = max(12.0, r["avg_h"])
            if abs(w["cy"] - r["cy"]) <= avg_h * 0.65:
                r["words"].append(w)
                n = len(r["words"])
                r["cy"] = ((r["cy"] * (n - 1)) + w["cy"]) / n
                r["avg_h"] = ((r["avg_h"] * (n - 1)) + w["h"]) / n
                placed = True
                break
        if not placed:
            rows.append({
                "cy": w["cy"],
                "avg_h": float(w["h"]),
                "words": [w]
            })

    rows.sort(key=lambda r: r["cy"])
    formatted_lines = []
    ocr_rows_meta = []

    for r in rows:
        r_words = sorted(r["words"], key=lambda item: item["x"])
        avg_h = max(12.0, r["avg_h"])
        col_gap_threshold = max(20.0, avg_h * 1.15)

        segments = []
        cur_seg = None

        for w in r_words:
            txt = w["text"].strip()
            if not txt:
                continue
            if cur_seg is None:
                cur_seg = {
                    "x": w["x"],
                    "right": w["right"],
                    "w": w["w"],
                    "text": txt
                }
            else:
                gap = w["x"] - cur_seg["right"]
                if gap >= col_gap_threshold:
                    segments.append(cur_seg)
                    cur_seg = {
                        "x": w["x"],
                        "right": w["right"],
                        "w": w["w"],
                        "text": txt
                    }
                else:
                    prev_txt = cur_seg["text"]
                    if re.search(r"[가-힣]$", prev_txt) and re.match(r"^[가-힣]", txt) and gap < avg_h * 0.6:
                        cur_seg["text"] = prev_txt + txt
                    else:
                        cur_seg["text"] = prev_txt + " " + txt
                    cur_seg["right"] = max(cur_seg["right"], w["right"])
                    cur_seg["w"] = cur_seg["right"] - cur_seg["x"]

        if cur_seg is not None:
            segments.append(cur_seg)

        if segments:
            for seg in segments:
                st = seg["text"].strip()
                if re.match(r"^[가-힣](?:\s+[가-힣]){1,3}$", st):
                    seg["text"] = re.sub(r"\s+", "", st)
                else:
                    seg["text"] = re.sub(
                        r"(?<![가-힣])([가-힣])\s+([가-힣])(?:\s+([가-힣]))?(?![가-힣])",
                        lambda m: "".join(g for g in m.groups() if g),
                        st
                    )
            line_str = "  |  ".join(seg["text"] for seg in segments)
            formatted_lines.append(line_str)
            ocr_rows_meta.append({
                "cy": r["cy"],
                "segments": segments
            })

    return "\n".join(formatted_lines), ocr_rows_meta


def _prepare_upscaled_image_for_ocr(image_path: str) -> str:
    """
    나이스의 작은 테이블 글씨(10~11pt 한글 성명)가 깨지지 않도록
    이미지가 작으면 최소 2.0~2.5배 업스케일링한 임시 이미지를 생성하여 OCR 정확도를 극대화합니다.
    """
    try:
        from PySide6.QtGui import QImage
        img = QImage(image_path)
        if not img.isNull() and img.width() < 2400:
            scale = 2.5 if img.width() < 1200 else 1.8
            scaled = img.scaled(
                int(img.width() * scale),
                int(img.height() * scale),
                Qt.KeepAspectRatio,
                Qt.SmoothTransformation
            )
            tmp_up = os.path.join(tempfile.gettempdir(), f"neis_ocr_up_{int(time.time() * 1000)}.png")
            scaled.save(tmp_up, "PNG")
            return tmp_up
    except Exception:
        pass
    return image_path


class _PersistentWinRTOcr:
    """
    상주형 Windows 내장 WinRT OCR 워커 프로세스.
    클릭마다 powershell.exe를 새로 띄우지 않고 메모리에 OcrEngine('ko')을 유지하여
    연속 클릭 시 OCR 지연 시간을 1,500ms -> ~80ms 수준으로 10배 이상 단축합니다.
    """
    _PS_WORKER = r"""
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime

$null = [Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null = [Windows.Foundation.IAsyncOperation`1,Windows.Foundation,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime]
$null = [Windows.Globalization.Language,Windows.Foundation,ContentType=WindowsRuntime]

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

Function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}

$lang = New-Object Windows.Globalization.Language('ko')
if ([Windows.Media.Ocr.OcrEngine]::IsLanguageSupported($lang)) {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
} else {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
}

[Console]::Out.WriteLine('__OCR_READY__')
[Console]::Out.Flush()

while ($true) {
    $imgPath = [Console]::In.ReadLine()
    if ($null -eq $imgPath) { break }
    $imgPath = $imgPath.Trim()
    if ($imgPath -eq '__QUIT__') { break }
    if ($imgPath -eq '') { continue }
    $fs = $null
    $stream = $null
    try {
        $fs = [System.IO.File]::OpenRead($imgPath)
        $stream = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($fs)
        $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        foreach ($line in $result.Lines) {
            foreach ($w in $line.Words) {
                $r = $w.BoundingRect
                [Console]::Out.WriteLine("$([int]$r.X)`t$([int]$r.Y)`t$([int]$r.Width)`t$([int]$r.Height)`t$($w.Text)")
            }
        }
    } catch {
        [Console]::Out.WriteLine("__OCR_ERR__$($_.Exception.Message)")
    } finally {
        if ($stream) { try { $stream.Dispose() } catch {} }
        if ($fs) { try { $fs.Dispose() } catch {} }
        [Console]::Out.WriteLine('__OCR_END__')
        [Console]::Out.Flush()
    }
}
"""

    def __init__(self):
        self._lock = threading.Lock()
        self._proc = None
        self._ready = False
        atexit.register(self.close)

    def _start_locked(self) -> bool:
        if self._proc is not None and self._proc.poll() is None and self._ready:
            return True
        self._close_locked()
        try:
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            self._proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", self._PS_WORKER],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                startupinfo=startupinfo,
                creationflags=subprocess.CREATE_NO_WINDOW
            )
            ready_line = self._readline_with_timeout(self._proc.stdout, timeout=10.0)
            if ready_line and "__OCR_READY__" in ready_line:
                self._ready = True
                return True
        except Exception:
            pass
        self._close_locked()
        return False

    def _readline_with_timeout(self, pipe, timeout: float = 6.0) -> str:
        box = [None]
        def _reader():
            try:
                raw = pipe.readline()
                box[0] = raw.decode("utf-8", errors="ignore") if raw else ""
            except Exception:
                box[0] = ""
        t = threading.Thread(target=_reader, daemon=True)
        t.start()
        t.join(timeout)
        if t.is_alive():
            return None
        return box[0]

    def _close_locked(self):
        proc = self._proc
        self._proc = None
        self._ready = False
        if proc is not None:
            try:
                if proc.stdin:
                    proc.stdin.write(b"__QUIT__\n")
                    proc.stdin.flush()
            except Exception:
                pass
            try:
                proc.terminate()
            except Exception:
                pass

    def close(self):
        with self._lock:
            self._close_locked()

    def warmup(self):
        with self._lock:
            self._start_locked()

    def recognize(self, image_path: str) -> tuple:
        """
        반환값: (ok: bool, words: list, err: str)
        """
        with self._lock:
            if not self._start_locked():
                return False, [], ""
            try:
                self._proc.stdin.write((image_path + "\n").encode("utf-8"))
                self._proc.stdin.flush()
                words = []
                err_msg = ""
                deadline = time.time() + 6.0
                while True:
                    rem = max(0.2, deadline - time.time())
                    ln = self._readline_with_timeout(self._proc.stdout, timeout=rem)
                    if ln is None:
                        # 타임아웃 -> 워커 재기동 후 폴백 허용
                        self._close_locked()
                        return False, [], "[OCR 타임아웃]"
                    ln_s = ln.strip()
                    if not ln:
                        self._close_locked()
                        return False, [], ""
                    if ln_s == "__OCR_END__":
                        return True, words, err_msg
                    if ln_s.startswith("__OCR_ERR__"):
                        err_msg = ln_s[len("__OCR_ERR__"):]
                        continue
                    parts = ln_s.split("\t", 4)
                    if len(parts) == 5:
                        try:
                            words.append({
                                "x": int(parts[0]),
                                "y": int(parts[1]),
                                "w": int(parts[2]),
                                "h": int(parts[3]),
                                "text": parts[4].strip()
                            })
                        except ValueError:
                            continue
            except Exception:
                self._close_locked()
                return False, [], ""


_PERSISTENT_OCR = _PersistentWinRTOcr()


class _PersistentUiaWorker:
    """
    상주형 Windows UI Automation 워커 프로세스.
    OCR이 격리된 3글자 한글 성명을 놓쳤을 때 보조 DOM 조회가 1,500ms 이상 지연되지 않고
    ~30~80ms 내에 즉시 응답하도록 UIAutomationClient를 메모리에 유지합니다.
    """
    _PS_UIA_WORKER = r"""
$ErrorActionPreference = 'SilentlyContinue'
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, WindowsBase

$walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker

function Get-ElemText($elem) {
    if (-not $elem) { return "" }
    $txt = $elem.Current.Name
    if ([string]::IsNullOrWhiteSpace($txt)) {
        $vp = $null
        if ($elem.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)) {
            $txt = $vp.Current.Value
        }
    }
    if ([string]::IsNullOrWhiteSpace($txt)) {
        $tp = $null
        if ($elem.TryGetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern, [ref]$tp)) {
            $txt = $tp.DocumentRange.GetText(300)
        }
    }
    return $txt
}

[Console]::Out.WriteLine('__UIA_READY__')
[Console]::Out.Flush()

while ($true) {
    $line = [Console]::In.ReadLine()
    if ($null -eq $line) { break }
    $line = $line.Trim()
    if ($line -eq '__QUIT__') { break }
    $parts = $line.Split(',')
    if ($parts.Length -ne 2) {
        [Console]::Out.WriteLine('__UIA_END__')
        [Console]::Out.Flush()
        continue
    }
    try {
        $cx = [int]$parts[0]
        $cy = [int]$parts[1]
        $pt = New-Object System.Windows.Point($cx, $cy)
        $el = [System.Windows.Automation.AutomationElement]::FromPoint($pt)
        if ($el) {
            $collected = @{}
            $addCell = {
                param($elem)
                if (-not $elem) { return }
                $ct = $elem.Current.ControlType.ProgrammaticName
                if ($ct -match "CheckBox|RadioButton|ScrollBar|Thumb|Image|ToolTip|Separator|HeaderItem") { return }
                $r = $elem.Current.BoundingRectangle
                if ($r.IsEmpty -or $r.Width -le 2 -or $r.Height -le 2 -or $r.Height -gt 130) { return }
                $midY = $r.Top + ($r.Height / 2.0)
                if ([Math]::Abs($midY - $cy) -gt 46) { return }
                $txt = Get-ElemText $elem
                if (-not [string]::IsNullOrWhiteSpace($txt)) {
                    $clean = ($txt -replace "[\r\n\t]+", " ").Trim()
                    if ($clean -match "^(선택됨|선택\s*안\s*됨|선택안됨|선택|체크됨|체크\s*안\s*됨|해제됨|해당없음|해당\s*없음|없음|펼침|접힘)$") { return }
                    if ($clean.Length -gt 0 -and $clean.Length -lt 350) {
                        $key = "$([int]$r.Left)_$([int]$r.Top)_$clean"
                        if (-not $collected.ContainsKey($key)) {
                            $collected[$key] = "$([int]$r.Left)`t$([int]$r.Top)`t$([int]$r.Width)`t$([int]$r.Height)`t$clean"
                        }
                    }
                }
            }

            & $addCell $el
            $curr = $el
            $rowAncestor = $null
            for ($i = 0; $i -lt 9; $i++) {
                $parent = $walker.GetParent($curr)
                if (-not $parent) { break }
                $pr = $parent.Current.BoundingRectangle
                $ctype = $parent.Current.ControlType.ProgrammaticName
                if (-not $pr.IsEmpty -and $pr.Width -ge 220 -and $pr.Height -ge 14 -and $pr.Height -le 125) {
                    $rowAncestor = $parent
                }
                if ($ctype -match "DataItem|ListItem|TreeItem") {
                    $rowAncestor = $parent
                    break
                }
                $curr = $parent
            }

            if ($rowAncestor) {
                $children = $rowAncestor.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
                foreach ($ch in $children) {
                    & $addCell $ch
                }
            }

            $joined = ($collected.Values -join " ")
            if ($collected.Count -lt 3 -or ($joined -notmatch "\d{1,2}\s*[:;시.]\s*\d{2}")) {
                for ($dx = -770; $dx -le 770; $dx += 110) {
                    $sx = $cx + $dx
                    if ($sx -lt 5) { continue }
                    $spt = New-Object System.Windows.Point($sx, $cy)
                    $sel = [System.Windows.Automation.AutomationElement]::FromPoint($spt)
                    if ($sel) {
                        & $addCell $sel
                        $sp = $walker.GetParent($sel)
                        if ($sp) { & $addCell $sp }
                    }
                }
            }

            foreach ($val in $collected.Values) {
                [Console]::Out.WriteLine($val)
            }
        }
    } catch {
    } finally {
        [Console]::Out.WriteLine('__UIA_END__')
        [Console]::Out.Flush()
    }
}
"""

    def __init__(self):
        self._lock = threading.Lock()
        self._proc = None
        self._ready = False
        atexit.register(self.close)

    def _readline_with_timeout(self, pipe, timeout: float = 2.0) -> str:
        box = [None]
        def _reader():
            try:
                raw = pipe.readline()
                box[0] = raw.decode("utf-8", errors="ignore") if raw else ""
            except Exception:
                box[0] = ""
        t = threading.Thread(target=_reader, daemon=True)
        t.start()
        t.join(timeout)
        if t.is_alive():
            return None
        return box[0]

    def _start_locked(self) -> bool:
        if self._proc is not None and self._proc.poll() is None and self._ready:
            return True
        self._close_locked()
        try:
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            self._proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", self._PS_UIA_WORKER],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                startupinfo=startupinfo,
                creationflags=subprocess.CREATE_NO_WINDOW
            )
            ready_line = self._readline_with_timeout(self._proc.stdout, timeout=8.0)
            if ready_line and "__UIA_READY__" in ready_line:
                self._ready = True
                return True
        except Exception:
            pass
        self._close_locked()
        return False

    def _close_locked(self):
        proc = self._proc
        self._proc = None
        self._ready = False
        if proc is not None:
            try:
                if proc.stdin:
                    proc.stdin.write(b"__QUIT__\n")
                    proc.stdin.flush()
            except Exception:
                pass
            try:
                proc.terminate()
            except Exception:
                pass

    def close(self):
        with self._lock:
            self._close_locked()

    def warmup(self):
        with self._lock:
            self._start_locked()

    def extract_row(self, screen_x: int, screen_y: int) -> tuple:
        with self._lock:
            if not self._start_locked():
                return False, []
            try:
                self._proc.stdin.write(f"{int(screen_x)},{int(screen_y)}\n".encode("utf-8"))
                self._proc.stdin.flush()
                words = []
                deadline = time.time() + 1.8
                while True:
                    rem = max(0.15, deadline - time.time())
                    ln = self._readline_with_timeout(self._proc.stdout, timeout=rem)
                    if ln is None:
                        self._close_locked()
                        return False, []
                    if not ln:
                        self._close_locked()
                        return False, []
                    ln_s = ln.strip()
                    if ln_s == "__UIA_END__":
                        return True, words
                    parts = ln_s.split("\t", 4)
                    if len(parts) == 5:
                        try:
                            words.append({
                                "x": int(parts[0]),
                                "y": int(parts[1]),
                                "w": int(parts[2]),
                                "h": int(parts[3]),
                                "text": parts[4].strip()
                            })
                        except ValueError:
                            continue
            except Exception:
                self._close_locked()
                return False, []


_PERSISTENT_UIA = _PersistentUiaWorker()


def warmup_ocr_worker():
    """백그라운드에서 WinRT OCR 및 UIA 상주 워커를 미리 예열하여 첫 클릭부터 즉시 응답하게 합니다."""
    if sys.platform != "win32":
        return
    threading.Thread(target=_PERSISTENT_OCR.warmup, daemon=True).start()
    threading.Thread(target=_PERSISTENT_UIA.warmup, daemon=True).start()


def shutdown_workers():
    """프로그램 종료 시 상주형 OCR 및 UIA 백그라운드 워커 프로세스를 깔끔하게 종료합니다."""
    try:
        _PERSISTENT_OCR.close()
    except Exception:
        pass
    try:
        _PERSISTENT_UIA.close()
    except Exception:
        pass


def run_windows_ocr_raw_words(image_path: str) -> tuple:
    """
    Windows 내장 OCR을 실행하여 단어별 (x, y, w, h, text) 리스트와 스케일된 이미지 높이를 반환합니다.
    1순위: 상주형 WinRT OCR 워커 (~60~150ms)
    2순위: 단발성 PowerShell WinRT OCR 폴백
    반환값: (words_list, image_height, error_str)
    """
    if not os.path.exists(image_path):
        return [], 0, ""

    target_img = _prepare_upscaled_image_for_ocr(image_path)
    img_height = 0
    try:
        from PySide6.QtGui import QImage
        qimg = QImage(target_img)
        if not qimg.isNull():
            img_height = qimg.height()
    except Exception:
        pass

    try:
        ok, fast_words, fast_err = _PERSISTENT_OCR.recognize(target_img)
        if ok:
            return fast_words, img_height, (f"[OCR 오류] {fast_err}" if fast_err and not fast_words else "")

        ps_script = f"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime

$null = [Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null = [Windows.Foundation.IAsyncOperation`1,Windows.Foundation,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime]
$null = [Windows.Globalization.Language,Windows.Foundation,ContentType=WindowsRuntime]

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
}})[0]

Function Await($WinRtTask, $ResultType) {{
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}}

$fs = [System.IO.File]::OpenRead('{target_img.replace("'", "''")}')
$stream = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($fs)
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])

$lang = New-Object Windows.Globalization.Language('ko')
if ([Windows.Media.Ocr.OcrEngine]::IsLanguageSupported($lang)) {{
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
}} else {{
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
}}

$result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
foreach ($line in $result.Lines) {{
    foreach ($w in $line.Words) {{
        $r = $w.BoundingRect
        Write-Output "$([int]$r.X)`t$([int]$r.Y)`t$([int]$r.Width)`t$([int]$r.Height)`t$($w.Text)"
    }}
}}
$stream.Dispose()
$fs.Dispose()
"""
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        output = subprocess.check_output(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
            startupinfo=startupinfo,
            creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=12
        )
        raw_out = output.decode("utf-8", errors="ignore").strip()
        words = []
        for ln in raw_out.splitlines():
            parts = ln.split("\t", 4)
            if len(parts) == 5:
                try:
                    words.append({
                        "x": int(parts[0]),
                        "y": int(parts[1]),
                        "w": int(parts[2]),
                        "h": int(parts[3]),
                        "text": parts[4].strip()
                    })
                except ValueError:
                    continue
        return words, img_height, ""
    except Exception as e:
        return [], img_height, f"[OCR 오류] {e}"
    finally:
        if target_img != image_path and os.path.exists(target_img):
            try:
                os.remove(target_img)
            except Exception:
                pass


def run_windows_ocr_with_layout(image_path: str) -> tuple:
    """
    Windows 내장 OCR을 실행하여 단어별 (X, Y, Width, Height) 좌표를 가져온 뒤,
    테이블 행(Row)과 컬럼(Column) 구조를 유지한 텍스트와 메타데이터를 반환합니다.
    """
    words, _, err = run_windows_ocr_raw_words(image_path)
    if err and not words:
        return err, []
    return group_ocr_words_into_table_rows(words)


def run_windows_ocr_on_image(image_path: str) -> str:
    txt, _ = run_windows_ocr_with_layout(image_path)
    return txt


def simulate_copy_from_foreground_window() -> str:
    clipboard = QApplication.clipboard()
    if not clipboard:
        return ""
    return clipboard.text() or ""


def parse_clipboard_html_and_text(html_str: str, plain_text: str, known_names: list = None, deduct_one_hour: bool = False) -> tuple:
    """
    클립보드에 복사(Ctrl+C)된 HTML 테이블(<tr>/<td>) 또는 탭(\t)/줄바꿈(\n) 구분 텍스트를 분석하여
    기안자명·신청일자·시간을 추출합니다.
    반환값: (formatted_text, parsed_items, rows_meta)
    """
    known_names = known_names or []
    rows_meta = []
    formatted_lines = []

    # 1. HTML <tr> / <td> 파싱 시도
    if html_str and ("<tr" in html_str.lower() or "<td" in html_str.lower()):
        tr_matches = re.findall(r"<tr[^>]*>(.*?)</tr>", html_str, flags=re.IGNORECASE | re.DOTALL)
        for r_idx, tr_html in enumerate(tr_matches):
            td_matches = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr_html, flags=re.IGNORECASE | re.DOTALL)
            if not td_matches:
                continue
            segments = []
            for c_idx, td_inner in enumerate(td_matches):
                clean_cell = re.sub(r"<[^>]+>", " ", td_inner)
                clean_cell = (
                    clean_cell.replace("&nbsp;", " ")
                    .replace("&lt;", "<")
                    .replace("&gt;", ">")
                    .replace("&amp;", "&")
                    .replace("&quot;", '"')
                )
                clean_cell = re.sub(r"\s+", " ", clean_cell).strip()
                if clean_cell:
                    x_pos = c_idx * 220
                    segments.append({
                        "x": x_pos,
                        "right": x_pos + 180,
                        "w": 180,
                        "text": clean_cell
                    })
            if segments:
                formatted_lines.append("  |  ".join(s["text"] for s in segments))
                rows_meta.append({
                    "cy": r_idx * 36.0,
                    "segments": segments
                })

    # 2. 탭(\t) 또는 파이프 구분 텍스트 파싱
    plain_rows_meta = []
    plain_formatted_lines = []
    if plain_text:
        for r_idx, raw_ln in enumerate(plain_text.splitlines()):
            ln = raw_ln.strip()
            if not ln:
                continue
            if "\t" in ln:
                cols = [c.strip() for c in ln.split("\t") if c.strip()]
            elif "  |  " in ln:
                cols = [c.strip() for c in ln.split("  |  ") if c.strip()]
            else:
                cols = [c.strip() for c in re.split(r"\s{2,}", ln) if c.strip()]

            segments = []
            for c_idx, col_txt in enumerate(cols):
                x_pos = c_idx * 220
                segments.append({
                    "x": x_pos,
                    "right": x_pos + 180,
                    "w": 180,
                    "text": col_txt
                })
            if segments:
                plain_formatted_lines.append("  |  ".join(s["text"] for s in segments))
                plain_rows_meta.append({
                    "cy": r_idx * 36.0,
                    "segments": segments
                })

    if not rows_meta:
        rows_meta = plain_rows_meta
        formatted_lines = plain_formatted_lines

    formatted_text = "\n".join(formatted_lines) if formatted_lines else (plain_text or "")

    # A) 메타 기반 파싱
    parsed_meta = parse_neis_overtime_text(
        formatted_text,
        known_names=known_names,
        deduct_one_hour=deduct_one_hour,
        ocr_rows_meta=rows_meta if rows_meta else None
    )

    # B) 순수 plain_text 직접 파싱 (eXBuilder6 등에서 셀이 줄바꿈으로 복사된 경우 완벽 지원)
    parsed_plain = []
    if plain_text:
        parsed_plain = parse_neis_overtime_text(
            plain_text,
            known_names=known_names,
            deduct_one_hour=deduct_one_hour,
            ocr_rows_meta=None
        )

    valid_meta_count = sum(1 for p in parsed_meta if p.get("drafter") and p.get("work_date"))
    valid_plain_count = sum(1 for p in parsed_plain if p.get("drafter") and p.get("work_date"))

    if valid_plain_count > valid_meta_count:
        plain_fmt = "\n".join(plain_formatted_lines) if plain_formatted_lines else plain_text
        return plain_fmt, parsed_plain, plain_rows_meta

    if not parsed_meta and parsed_plain:
        plain_fmt = "\n".join(plain_formatted_lines) if plain_formatted_lines else plain_text
        return plain_fmt, parsed_plain, plain_rows_meta

    return formatted_text, parsed_meta, rows_meta


def extract_uia_row_at_point(screen_x: int, screen_y: int) -> tuple:
    """
    Windows UI Automation (AutomationElement::FromPoint)을 사용하여
    마우스로 클릭한 화면 좌표 (screen_x, screen_y)의 셀 및 부모 행 요소를 읽어옵니다.
    1순위: 상주형 UIA 워커 (~30~80ms 즉시 응답)
    2순위: 단발성 PowerShell UIA 폴백
    """
    ok, fast_words = _PERSISTENT_UIA.extract_row(screen_x, screen_y)
    if ok:
        if not fast_words:
            return "", []
        return group_ocr_words_into_table_rows(fast_words)

    ps_script = f"""
$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, WindowsBase

$cx = {int(screen_x)}
$cy = {int(screen_y)}
$pt = New-Object System.Windows.Point($cx, $cy)
$el = [System.Windows.Automation.AutomationElement]::FromPoint($pt)
if (-not $el) {{ exit 0 }}

$walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
$collected = @{{}}

function Get-ElemText($elem) {{
    if (-not $elem) {{ return "" }}
    $txt = $elem.Current.Name
    if ([string]::IsNullOrWhiteSpace($txt)) {{
        $vp = $null
        if ($elem.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)) {{
            $txt = $vp.Current.Value
        }}
    }}
    if ([string]::IsNullOrWhiteSpace($txt)) {{
        $tp = $null
        if ($elem.TryGetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern, [ref]$tp)) {{
            $txt = $tp.DocumentRange.GetText(300)
        }}
    }}
    return $txt
}}

function Add-CellElement($elem) {{
    if (-not $elem) {{ return }}
    $ct = $elem.Current.ControlType.ProgrammaticName
    if ($ct -match "CheckBox|RadioButton|ScrollBar|Thumb|Image|ToolTip|Separator|HeaderItem") {{ return }}
    $r = $elem.Current.BoundingRectangle
    if ($r.IsEmpty -or $r.Width -le 2 -or $r.Height -le 2 -or $r.Height -gt 130) {{ return }}
    $midY = $r.Top + ($r.Height / 2.0)
    if ([Math]::Abs($midY - $cy) -gt 46) {{ return }}

    $txt = Get-ElemText $elem
    if (-not [string]::IsNullOrWhiteSpace($txt)) {{
        $clean = ($txt -replace "[\\r\\n\\t]+", " ").Trim()
        if ($clean -match "^(선택됨|선택\\s*안\\s*됨|선택안됨|선택|체크됨|체크\\s*안\\s*됨|해제됨|해당없음|해당\\s*없음|없음|펼침|접힘)$") {{ return }}
        if ($clean.Length -gt 0 -and $clean.Length -lt 350) {{
            $key = "$([int]$r.Left)_$([int]$r.Top)_$clean"
            if (-not $collected.ContainsKey($key)) {{
                $collected[$key] = "$([int]$r.Left)`t$([int]$r.Top)`t$([int]$r.Width)`t$([int]$r.Height)`t$clean"
            }}
        }}
    }}
}}

Add-CellElement $el

$curr = $el
$rowAncestor = $null
for ($i = 0; $i -lt 9; $i++) {{
    $parent = $walker.GetParent($curr)
    if (-not $parent) {{ break }}
    $pr = $parent.Current.BoundingRectangle
    $ctype = $parent.Current.ControlType.ProgrammaticName
    if (-not $pr.IsEmpty -and $pr.Width -ge 220 -and $pr.Height -ge 14 -and $pr.Height -le 125) {{
        $rowAncestor = $parent
    }}
    if ($ctype -match "DataItem|ListItem|TreeItem") {{
        $rowAncestor = $parent
        break
    }}
    $curr = $parent
}}

if ($rowAncestor) {{
    $children = $rowAncestor.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
    foreach ($ch in $children) {{
        Add-CellElement $ch
    }}
}}

$joined = ($collected.Values -join " ")
if ($collected.Count -lt 3 -or ($joined -notmatch "\\d{{1,2}}\\s*[:;시.]\\s*\\d{{2}}")) {{
    for ($dx = -800; $dx -le 800; $dx += 75) {{
        $sx = $cx + $dx
        if ($sx -lt 5) {{ continue }}
        $spt = New-Object System.Windows.Point($sx, $cy)
        $sel = [System.Windows.Automation.AutomationElement]::FromPoint($spt)
        if ($sel) {{
            Add-CellElement $sel
            $sp = $walker.GetParent($sel)
            if ($sp) {{ Add-CellElement $sp }}
        }}
    }}
}}

foreach ($val in $collected.Values) {{
    Write-Output $val
}}
"""
    try:
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        output = subprocess.check_output(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
            startupinfo=startupinfo,
            creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=1.8
        )
        raw_out = output.decode("utf-8", errors="ignore").strip()
        if not raw_out:
            return "", []

        words = []
        for ln in raw_out.splitlines():
            parts = ln.split("\t", 4)
            if len(parts) == 5:
                try:
                    words.append({
                        "x": int(parts[0]),
                        "y": int(parts[1]),
                        "w": int(parts[2]),
                        "h": int(parts[3]),
                        "text": parts[4].strip()
                    })
                except ValueError:
                    continue
        if not words:
            return "", []
        return group_ocr_words_into_table_rows(words)
    except Exception:
        return "", []


def extract_uia_row_with_headers_at_point(screen_x: int, screen_y: int) -> tuple:
    """
    클릭한 화면 좌표 (screen_x, screen_y)의 UIA 행 텍스트와 함께
    상위 테이블/그리드의 컬럼 헤더 X좌표('기안자/신청자/성명' vs '결재자/최종결재자/승인자')를 추출합니다.
    반환값: (uia_text: str, uia_meta: list, header_cols: dict)
      header_cols = {"applicant_cols": [(l, r), ...], "approver_cols": [(l, r), ...]}
    """
    empty_headers = {"applicant_cols": [], "approver_cols": []}
    ps_script = f"""
$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, WindowsBase

$cx = {int(screen_x)}
$cy = {int(screen_y)}
$pt = New-Object System.Windows.Point($cx, $cy)
$el = [System.Windows.Automation.AutomationElement]::FromPoint($pt)
if (-not $el) {{ exit 0 }}

$walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
$collected = @{{}}
$headers = @{{}}

function Get-ElemText($elem) {{
    if (-not $elem) {{ return "" }}
    $txt = $elem.Current.Name
    if ([string]::IsNullOrWhiteSpace($txt)) {{
        $vp = $null
        if ($elem.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)) {{
            $txt = $vp.Current.Value
        }}
    }}
    if ([string]::IsNullOrWhiteSpace($txt)) {{
        $tp = $null
        if ($elem.TryGetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern, [ref]$tp)) {{
            $txt = $tp.DocumentRange.GetText(300)
        }}
    }}
    return $txt
}}

function Add-CellElement($elem) {{
    if (-not $elem) {{ return }}
    $r = $elem.Current.BoundingRectangle
    if ($r.IsEmpty -or $r.Width -le 2 -or $r.Height -le 2 -or $r.Height -gt 130) {{ return }}
    $midY = $r.Top + ($r.Height / 2.0)
    if ([Math]::Abs($midY - $cy) -gt 46) {{ return }}

    $txt = Get-ElemText $elem
    if (-not [string]::IsNullOrWhiteSpace($txt)) {{
        $clean = ($txt -replace "[\\r\\n\\t]+", " ").Trim()
        if ($clean.Length -gt 0 -and $clean.Length -lt 350) {{
            $key = "$([int]$r.Left)_$([int]$r.Top)_$clean"
            if (-not $collected.ContainsKey($key)) {{
                $collected[$key] = "CELL`t$([int]$r.Left)`t$([int]$r.Top)`t$([int]$r.Width)`t$([int]$r.Height)`t$clean"
            }}
        }}
    }}
}}

function Add-HeaderElement($elem) {{
    if (-not $elem) {{ return }}
    $r = $elem.Current.BoundingRectangle
    if ($r.IsEmpty -or $r.Width -le 4 -or $r.Height -le 4 -or $r.Height -gt 90) {{ return }}
    if ($r.Top -ge ($cy - 10)) {{ return }}
    $txt = Get-ElemText $elem
    if ([string]::IsNullOrWhiteSpace($txt)) {{ return }}
    $clean = ($txt -replace "[\\r\\n\\t\\s]+", "").Trim()
    if ($clean.Length -gt 0 -and $clean.Length -le 24) {{
        if ($clean -match "기안자|신청자|출장자|복무자|대상자|작성자|성명|결재자|최종결재|결재권자|승인자|승인권자|검토자|협조자|전결자|대결자|결재선") {{
            $hkey = "$([int]$r.Left)_$([int]$r.Right)_$clean"
            if (-not $headers.ContainsKey($hkey)) {{
                $headers[$hkey] = "HDR`t$([int]$r.Left)`t$([int]$r.Top)`t$([int]$r.Width)`t$([int]$r.Height)`t$clean"
            }}
        }}
    }}
}}

Add-CellElement $el

$curr = $el
$rowAncestor = $null
$tableAncestor = $null
for ($i = 0; $i -lt 12; $i++) {{
    $parent = $walker.GetParent($curr)
    if (-not $parent) {{ break }}
    $pr = $parent.Current.BoundingRectangle
    $ctype = $parent.Current.ControlType.ProgrammaticName
    if (-not $rowAncestor -and -not $pr.IsEmpty -and $pr.Width -ge 220 -and $pr.Height -ge 14 -and $pr.Height -le 125) {{
        $rowAncestor = $parent
    }}
    if ($ctype -match "DataItem|ListItem|TreeItem" -and -not $rowAncestor) {{
        $rowAncestor = $parent
    }}
    if ($ctype -match "Table|DataGrid|List" -and -not $pr.IsEmpty -and $pr.Width -ge 260 -and $pr.Height -ge 80) {{
        $tableAncestor = $parent
        if ($rowAncestor) {{ break }}
    }}
    if (-not $tableAncestor -and $rowAncestor -and -not $pr.IsEmpty -and $pr.Width -ge 350 -and $pr.Height -ge 130 -and $pr.Height -le 980) {{
        $tableAncestor = $parent
    }}
    $curr = $parent
}}

if ($rowAncestor) {{
    $children = $rowAncestor.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
    $cc = 0
    foreach ($ch in $children) {{
        $cc++
        if ($cc -gt 200) {{ break }}
        Add-CellElement $ch
    }}
}}

$joined = ($collected.Values -join " ")
if ($collected.Count -lt 3 -or ($joined -notmatch "\\d{{1,2}}\\s*[:;시.]\\s*\\d{{2}}")) {{
    for ($dx = -800; $dx -le 800; $dx += 75) {{
        $sx = $cx + $dx
        if ($sx -lt 5) {{ continue }}
        $spt = New-Object System.Windows.Point($sx, $cy)
        $sel = [System.Windows.Automation.AutomationElement]::FromPoint($spt)
        if ($sel) {{
            Add-CellElement $sel
            $sp = $walker.GetParent($sel)
            if ($sp) {{ Add-CellElement $sp }}
        }}
    }}
}}

if ($tableAncestor) {{
    $hdrCond = New-Object System.Windows.Automation.PropertyCondition(
        [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
        [System.Windows.Automation.ControlType]::HeaderItem
    )
    $hdrItems = $tableAncestor.FindAll([System.Windows.Automation.TreeScope]::Descendants, $hdrCond)
    $hc = 0
    foreach ($hi in $hdrItems) {{
        $hc++
        if ($hc -gt 60) {{ break }}
        Add-HeaderElement $hi
    }}

    if ($headers.Count -eq 0) {{
        $tr = $tableAncestor.Current.BoundingRectangle
        $topLimit = $tr.Top + 72
        $allDesc = $tableAncestor.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
        $dc = 0
        foreach ($d in $allDesc) {{
            $dc++
            if ($dc -gt 180) {{ break }}
            $dr = $d.Current.BoundingRectangle
            if (-not $dr.IsEmpty -and $dr.Top -le $topLimit -and $dr.Height -le 58) {{
                Add-HeaderElement $d
            }}
        }}
    }}
}}

foreach ($val in $collected.Values) {{
    Write-Output $val
}}
foreach ($hval in $headers.Values) {{
    Write-Output $hval
}}
"""
    try:
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        output = subprocess.check_output(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
            startupinfo=startupinfo,
            creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=4.0
        )
        raw_out = output.decode("utf-8", errors="ignore").strip()
        if not raw_out:
            return "", [], empty_headers

        words = []
        applicant_cols = []
        approver_cols = []
        for ln in raw_out.splitlines():
            parts = ln.split("\t", 5)
            if len(parts) != 6:
                continue
            kind = parts[0]
            try:
                x = int(parts[1])
                y = int(parts[2])
                w = int(parts[3])
                h = int(parts[4])
                txt = parts[5].strip()
            except ValueError:
                continue
            if not txt:
                continue
            if kind == "CELL":
                words.append({"x": x, "y": y, "w": w, "h": h, "text": txt})
            elif kind == "HDR":
                if any(k in txt for k in ("결재자", "최종결재", "결재권자", "승인자", "승인권자", "검토자", "협조자", "전결자", "대결자", "결재선")):
                    approver_cols.append((x, x + w))
                elif any(k in txt for k in ("기안자", "신청자", "출장자", "복무자", "대상자", "작성자", "성명")):
                    applicant_cols.append((x, x + w))

        header_cols = {"applicant_cols": applicant_cols, "approver_cols": approver_cols}
        if not words:
            return "", [], header_cols
        uia_text, uia_meta = group_ocr_words_into_table_rows(words)
        return uia_text, uia_meta, header_cols
    except Exception:
        return "", [], empty_headers


def extract_uia_detail_duty_from_point(screen_x: int, screen_y: int) -> str:
    """
    목록 행에 시간이 표시되지 않고 클릭 시 상세 팝업/패널이 열리거나,
    상세 폼에서 '구분: 출장' 위/아래 줄에 '출장기간 / 복무기간 / 기간 / 일시'가 별도 행으로 있을 때
    레이블이 붙은 기간 행의 정확한 시간 텍스트를 UIA로 안전하게 읽어옵니다.
    (일반 목록의 다른 행을 섞지 않도록 레이블이 있는 행만 추출합니다.)
    """
    ps_script = f"""
$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, WindowsBase

$cx = {int(screen_x)}
$cy = {int(screen_y)}
$pt = New-Object System.Windows.Point($cx, $cy)
$el = [System.Windows.Automation.AutomationElement]::FromPoint($pt)
if (-not $el) {{ exit 0 }}

$walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
$container = $el
for ($i = 0; $i -lt 10; $i++) {{
    $p = $walker.GetParent($container)
    if (-not $p) {{ break }}
    $pr = $p.Current.BoundingRectangle
    if (-not $pr.IsEmpty -and $pr.Width -ge 350 -and $pr.Height -ge 160 -and $pr.Height -le 950) {{
        $container = $p
        if ($pr.Height -ge 280) {{ break }}
    }}
    $container = $p
}}

$rows = @{{}}
$desc = $container.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
$count = 0
foreach ($ch in $desc) {{
    $count++
    if ($count -gt 450) {{ break }}
    $r = $ch.Current.BoundingRectangle
    if ($r.IsEmpty -or $r.Width -le 2 -or $r.Height -le 2 -or $r.Height -gt 120) {{ continue }}
    $txt = $ch.Current.Name
    if ([string]::IsNullOrWhiteSpace($txt)) {{
        $vp = $null
        if ($ch.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)) {{
            $txt = $vp.Current.Value
        }}
    }}
    if ([string]::IsNullOrWhiteSpace($txt)) {{ continue }}
    $clean = ($txt -replace "[\\r\\n\\t]+", " ").Trim()
    if ($clean.Length -eq 0 -or $clean.Length -gt 240) {{ continue }}
    $bucket = [int]([Math]::Round(($r.Top + $r.Height / 2.0) / 22.0))
    if (-not $rows.ContainsKey($bucket)) {{
        $rows[$bucket] = New-Object System.Collections.ArrayList
    }}
    $null = $rows[$bucket].Add([PSCustomObject]@{{ X = [int]$r.Left; T = $clean }})
}}

foreach ($k in ($rows.Keys | Sort-Object)) {{
    $sorted = $rows[$k] | Sort-Object X
    $seen = @{{}}
    $parts = @()
    foreach ($it in $sorted) {{
        if (-not $seen.ContainsKey($it.T)) {{
            $seen[$it.T] = $true
            $parts += $it.T
        }}
    }}
    $line = $parts -join "  |  "
    if ($line -match "출장기간|복무기간|근무상황기간|신청기간|사용기간|출장일시|근무일시|일시|기간|시작시간|종료시간") {{
        Write-Output $line
    }}
}}
"""
    try:
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        output = subprocess.check_output(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
            startupinfo=startupinfo,
            creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=3.5
        )
        return output.decode("utf-8", errors="ignore").strip()
    except Exception:
        return ""


_BROWSER_PROCESS_NAMES = {
    "msedge.exe", "chrome.exe", "whale.exe", "firefox.exe",
    "iexplore.exe", "brave.exe", "opera.exe", "vivaldi.exe",
}

_NEIS_WINDOW_TITLE_KEYWORDS = (
    "나이스", "neis", "교육행정", "업무포털", "전북", "전라북도",
    "교육청", "전자결재", "복무", "근무상황", "출장", "에듀파인", "k-에듀파인",
    "초과", "시간외", "결재", "기안",
)


def get_window_info_at_point(phys_x: int, phys_y: int) -> dict:
    """
    Windows API(WindowFromPoint / GetAncestor / GetWindowTextW / GetWindowRect / QueryFullProcessImageNameW)를
    사용해 클릭한 화면 물리 좌표 (phys_x, phys_y)의 최상위 창 정보를 반환합니다.
    """
    if sys.platform != "win32":
        return {}
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        pt = wintypes.POINT(int(phys_x), int(phys_y))
        hwnd = user32.WindowFromPoint(pt)
        if not hwnd:
            return {}
        root_hwnd = user32.GetAncestor(hwnd, 2) or hwnd  # GA_ROOT = 2

        title_len = user32.GetWindowTextLengthW(root_hwnd)
        title = ""
        if title_len > 0:
            buf = ctypes.create_unicode_buffer(title_len + 2)
            user32.GetWindowTextW(root_hwnd, buf, title_len + 1)
            title = buf.value or ""

        rect = wintypes.RECT()
        rect_tuple = None
        if user32.GetWindowRect(root_hwnd, ctypes.byref(rect)):
            rect_tuple = (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))

        proc_name = ""
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(root_hwnd, ctypes.byref(pid))
        if pid.value:
            hproc = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
            if hproc:
                try:
                    pbuf = ctypes.create_unicode_buffer(520)
                    psize = wintypes.DWORD(520)
                    if kernel32.QueryFullProcessImageNameW(hproc, 0, pbuf, ctypes.byref(psize)):
                        proc_name = os.path.basename(pbuf.value).lower()
                finally:
                    kernel32.CloseHandle(hproc)

        return {
            "hwnd": int(root_hwnd),
            "title": title,
            "process": proc_name,
            "rect": rect_tuple,
            "x": int(phys_x),
            "y": int(phys_y),
        }
    except Exception:
        return {}


def is_neis_browser_window(win_info: dict) -> bool:
    """
    클릭한 창이 4세대 나이스(또는 교육행정 업무포털) 웹 브라우저 본문 영역인지 검증합니다.
    - 한글(HWP), 엑셀, 카카오톡, 탐색기, 일반 웹사이트(네이버/유튜브 등) 클릭을 원천 차단합니다.
    - 브라우저 상단 탭바/주소창/북마크바(상단 95px 이내) 클릭도 차단합니다.
    """
    if not win_info or not isinstance(win_info, dict):
        return False

    proc = (win_info.get("process") or "").strip().lower()
    title = (win_info.get("title") or "").strip()
    title_l = title.lower()

    is_browser = proc in _BROWSER_PROCESS_NAMES
    has_neis_kw = any(kw in title_l for kw in _NEIS_WINDOW_TITLE_KEYWORDS)

    # 브라우저가 아닌 일반 앱(HWP, Excel, KakaoTalk 등)은 제목에 '나이스'/'neis'가 명시되지 않는 한 차단
    if not is_browser:
        if not ("나이스" in title_l or "neis" in title_l):
            return False
    else:
        if not has_neis_kw:
            return False

    # 브라우저 상단 탭/주소창/북마크 영역 클릭 제외
    rect = win_info.get("rect")
    click_y = win_info.get("y")
    if rect and len(rect) == 4 and click_y is not None:
        win_top = rect[1]
        win_bottom = rect[3]
        if (win_bottom - win_top) > 200 and click_y < (win_top + 95):
            return False

    return True


def capture_row_band_at_cursor(own_widgets: list = None, clip_rect: tuple = None, phys_x: int = None) -> str:
    """
    마우스 클릭이 발생한 즉시 메인 GUI 스레드에서 현재 커서 위치(QCursor.pos())의
    가로 행 밴드(높이 80 논리 픽셀)를 모니터 상대 좌표로 정확히 캡처하여 임시 PNG 경로를 반환합니다.
    - 다중 모니터(4K, 150% 배율 등) 환경에서 검은 화면이나 Y축 밀림이 발생하지 않도록
      screen.geometry() 기준 상대 좌표를 사용합니다.
    - clip_rect(클릭한 나이스 브라우저 창의 물리 RECT)가 전달되면 가로 캡처 범위를
      해당 브라우저 창 내부로만 제한하여 옆에 띄워 둔 다른 프로그램 글자가 섞이는 것을 차단합니다.
    - 2줄로 줄바꿈된 나이스 기간/시간 셀도 위·아래가 잘리지 않고 온전히 캡처됩니다.
    - Wizet 자체 위젯 창 영역이 같은 Y축에 겹쳐 있을 경우 흰색으로 마스킹하여 위젯 글자가 오인식되지 않게 합니다.
    """
    try:
        from PySide6.QtGui import QCursor, QPainter, QColor
        qpos = QCursor.pos()
        screen = QApplication.screenAt(qpos) or QApplication.primaryScreen()
        if not screen:
            return ""

        geo = screen.geometry()
        rel_y = qpos.y() - geo.top()
        band_half_h = 40
        band_height = 80
        band_top = max(0, min(max(0, geo.height() - band_height), rel_y - band_half_h))
        band_left = 0
        band_width = geo.width()

        # 클릭한 브라우저 창 좌우 경계로 가로 캡처 대역을 안전하게 클리핑 (다중 모니터 DPI 보정)
        if clip_rect and len(clip_rect) == 4:
            try:
                dpr_screen = float(screen.devicePixelRatio() or 1.0)
                if phys_x is None and sys.platform == "win32":
                    import ctypes
                    from ctypes import wintypes
                    _pt = wintypes.POINT()
                    ctypes.windll.user32.GetCursorPos(ctypes.byref(_pt))
                    phys_x = int(_pt.x)
                if phys_x is not None:
                    win_left_log = qpos.x() - (phys_x - clip_rect[0]) / dpr_screen
                    win_right_log = qpos.x() + (clip_rect[2] - phys_x) / dpr_screen
                    rel_left = int(max(0, min(geo.width() - 10, win_left_log - geo.left())))
                    rel_right = int(max(rel_left + 10, min(geo.width(), win_right_log - geo.left())))
                    if (rel_right - rel_left) >= 240:
                        band_left = rel_left
                        band_width = rel_right - rel_left
            except Exception:
                pass

        pixmap = screen.grabWindow(0, band_left, band_top, band_width, band_height)
        if pixmap.isNull():
            return ""

        # Wizet 자체 창이 캡처 대역과 겹치면 흰색으로 가려서 위젯 내부 텍스트가 인식되지 않도록 차단
        if own_widgets:
            dpr = pixmap.width() / float(max(1, band_width))
            band_global_left = geo.left() + band_left
            band_global_right = band_global_left + band_width
            band_global_top = geo.top() + band_top
            band_global_bottom = band_global_top + band_height
            painter = None
            for w in own_widgets:
                try:
                    if not w.isVisible():
                        continue
                    fg = w.frameGeometry()
                    if fg.bottom() < band_global_top or fg.top() > band_global_bottom:
                        continue
                    if fg.right() < band_global_left or fg.left() > band_global_right:
                        continue
                    if painter is None:
                        painter = QPainter(pixmap)
                    mask_x = int(max(0, (fg.left() - band_global_left) * dpr))
                    mask_w = int(min(pixmap.width() - mask_x, (fg.width() + 8) * dpr))
                    if mask_w > 0:
                        painter.fillRect(mask_x, 0, mask_w, pixmap.height(), QColor("#FFFFFF"))
                except Exception:
                    continue
            if painter is not None:
                painter.end()

        # 작은 9~10pt 콜론(':')과 숫자가 선명하게 읽히도록 고배율 스무스 업스케일링 (Windows OCR 최대 10000px 지원)
        if pixmap.width() < 2400:
            scale = 2.6
        elif pixmap.width() < 4000:
            scale = 1.8
        else:
            scale = 1.0

        if scale > 1.05:
            pixmap = pixmap.scaled(
                int(pixmap.width() * scale),
                int(pixmap.height() * scale),
                Qt.KeepAspectRatio,
                Qt.SmoothTransformation
            )

        tmp_path = os.path.join(
            tempfile.gettempdir(),
            f"neis_row_click_{os.getpid()}_{int(time.time() * 1000)}.png"
        )
        pixmap.save(tmp_path, "PNG")
        return tmp_path
    except Exception:
        return ""


def _build_merged_center_row_meta(ocr_rows_meta: list, img_height: int) -> list:
    """
    단일 행 클릭 밴드 내에서 제목 컬럼이 2줄로 줄바꿈되어 있고 기안자명·기안일자·결재상태(완결) 등
    비링크 컬럼이나 링크 컬럼 어디를 클릭하더라도,
    클릭 중심(center_y) 행의 서브 라인들을 X좌표 컬럼별로 병합하여 하나의 완전한 행(Row)으로 재구성합니다.
    (단, 위·아래 인접한 다른 행과 합쳐지지 않도록 날짜/시간/이름 중복 여부를 엄격히 검사)
    """
    if not ocr_rows_meta:
        return []

    center_y = (img_height / 2.0) if img_height > 0 else 50.0
    max_dist = (img_height * 0.38) if img_height > 0 else 42.0

    # 클릭한 Y좌표(center_y)에서 가장 가까운 서브 라인을 기준점으로 잡고 그 주변 서브 라인만 후보로 선택
    anchor_row = min(ocr_rows_meta, key=lambda r: abs(r.get("cy", center_y) - center_y))
    anchor_cy = anchor_row.get("cy", center_y)

    candidate_rows = [
        r for r in ocr_rows_meta
        if abs(r.get("cy", center_y) - center_y) <= max_dist
        and abs(r.get("cy", anchor_cy) - anchor_cy) <= (img_height * 0.34 if img_height > 0 else 36.0)
    ]
    if not candidate_rows:
        candidate_rows = [anchor_row]

    # 기준 행(anchor_row)과 가까운 순서로 정렬한 뒤, 위->아래(cy) 순으로 병합
    candidate_rows.sort(key=lambda r: r.get("cy", 0))
    date_check_re = re.compile(r"(?:20\d{2}|\d{2})\s*[-./년]\s*\d{1,2}\s*[-./월]\s*\d{1,2}")
    time_range_re = re.compile(r"\d{1,2}\s*[:.시]\s*\d{2}\s*분?\s*(?:~|-|∼|〜|부터)\s*\d{1,2}\s*[:.시]\s*\d{2}")

    merged_cols = []
    for r in candidate_rows:
        for seg in r.get("segments", []):
            sx = seg["x"]
            sright = seg["right"]
            stxt = seg["text"].strip()
            if not stxt:
                continue

            placed = False
            for col in merged_cols:
                overlap = min(col["right"], sright) - max(col["x"], sx)
                min_w = max(1, min(col["right"] - col["x"], sright - sx))
                if overlap >= -25 and (overlap >= min_w * 0.20 or abs(col["x"] - sx) <= 45):
                    is_wrapped_range = bool(
                        re.search(r"(?:~|-|∼|〜|부터)\s*$", col["text"])
                        or re.match(r"^\s*(?:~|-|∼|〜|까지)", stxt)
                    )
                    # 같은 X 컬럼에 날짜가 둘 다 있거나 시간범위가 둘 다 있으면 다른 행이므로 병합 금지 (단, 줄바꿈된 기간 범위는 병합 허용)
                    if not is_wrapped_range and date_check_re.search(col["text"]) and date_check_re.search(stxt):
                        continue
                    if not is_wrapped_range and time_range_re.search(col["text"]) and time_range_re.search(stxt):
                        continue
                    col["text"] = col["text"] + " " + stxt
                    col["x"] = min(col["x"], sx)
                    col["right"] = max(col["right"], sright)
                    col["w"] = col["right"] - col["x"]
                    placed = True
                    break

            if not placed:
                merged_cols.append({
                    "x": sx,
                    "right": sright,
                    "w": sright - sx,
                    "text": stxt
                })

    merged_cols.sort(key=lambda c: c["x"])
    if not merged_cols:
        return []
    return [{
        "cy": center_y,
        "segments": merged_cols
    }]


def extract_single_row_band_from_image(image_path: str, known_names: list = None, deduct_one_hour: bool = False) -> tuple:
    """
    캡처된 단일 행 밴드 이미지에서 클릭 중심(center_y)에 가장 가까운 행의 초과근무 내역을 추출합니다.
    반환값: (band_text, parsed_items, band_meta)
    """
    if not image_path or not os.path.exists(image_path):
        return "", [], []

    try:
        words, img_h, _ = run_windows_ocr_raw_words(image_path)
        if not words:
            return "", [], []

        band_text, band_meta = group_ocr_words_into_table_rows(words)
        center_y = (img_h / 2.0) if img_h > 0 else 50.0
        center_tol = (img_h * 0.28) if img_h > 0 else 28.0

        # 1) 클릭한 Y 중심(center_y) 허용 범위 내의 가장 가까운 행 우선 검사 (인접 위·아래 행 오인식 차단)
        sorted_meta = sorted(band_meta, key=lambda r: abs(r.get("cy", center_y) - center_y))
        for rmeta in sorted_meta:
            if abs(rmeta.get("cy", center_y) - center_y) > center_tol:
                continue
            row_str = "  |  ".join(s.get("text", "") for s in rmeta.get("segments", []))
            cand_items = parse_neis_overtime_text(
                row_str, known_names=known_names, deduct_one_hour=deduct_one_hour, ocr_rows_meta=[rmeta]
            )
            valid = [
                p for p in cand_items
                if p.get("drafter") and p.get("work_date") and (p.get("hours", 0) > 0 or p.get("is_cancel"))
            ]
            if valid:
                return row_str, [valid[0]], [rmeta]

        # 2) 줄바꿈된 셀(2줄 제목 + 중앙 기안자명)을 X좌표 컬럼 기준으로 병합하여 파싱
        merged_meta = _build_merged_center_row_meta(band_meta, img_h)
        if merged_meta:
            merged_str = "  |  ".join(s.get("text", "") for s in merged_meta[0].get("segments", []))
            merged_items = parse_neis_overtime_text(
                merged_str, known_names=known_names, deduct_one_hour=deduct_one_hour, ocr_rows_meta=merged_meta
            )
            valid_merged = [
                p for p in merged_items
                if p.get("drafter") and p.get("work_date") and (p.get("hours", 0) > 0 or p.get("is_cancel"))
            ]
            if valid_merged:
                return merged_str, [valid_merged[0]], merged_meta
            if merged_items:
                return merged_str, [merged_items[0]], merged_meta

        return band_text, [], band_meta
    finally:
        if image_path and os.path.exists(image_path):
            try:
                os.remove(image_path)
            except Exception:
                pass


def extract_single_row_band_at_point(screen_x: int, screen_y: int) -> tuple:
    tmp_path = capture_row_band_at_cursor()
    if not tmp_path:
        return "", []
    try:
        return run_windows_ocr_with_layout(tmp_path)
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass


def extract_row_at_screen_point(screen_x: int, screen_y: int, known_names: list = None,
                                deduct_one_hour: bool = False, pre_captured_band_path: str = "",
                                allow_uia: bool = True) -> dict:
    """
    마우스로 클릭한 화면 좌표 (screen_x, screen_y)에서 행(Row) 데이터를 자동 추출합니다.
    1순위: 클릭 즉시 캡처된 단일 행 밴드(pre_captured_band_path) 상주형 정밀 OCR (~80ms)
    2순위: 부족한 정보가 있을 경우 Windows UI Automation 보조 추출 (연속 클릭 대기열이 없을 때만 실행)
    """
    known_names = known_names or []
    admin_names = get_admin_approver_names()

    band_path = pre_captured_band_path or capture_row_band_at_cursor()
    band_text, band_parsed, band_meta = extract_single_row_band_from_image(
        band_path, known_names=known_names, deduct_one_hour=deduct_one_hour
    )

    if band_parsed and all(p.get("drafter") and p.get("work_date") for p in band_parsed):
        return {
            "raw_text": band_text,
            "parsed_items": band_parsed,
            "partial_drafter": "",
            "partial_dt": None,
            "rows_meta": band_meta
        }

    # 2순위 보조: UIA 추출 시도 (연속 클릭 중이면 지연 및 엉뚱한 행 읽기 방지를 위해 건너뜀)
    uia_text, uia_meta = ("", [])
    uia_parsed = []
    if allow_uia:
        uia_text, uia_meta = extract_uia_row_at_point(screen_x, screen_y)
        if uia_text:
            uia_parsed = parse_neis_overtime_text(
                uia_text, known_names=known_names, deduct_one_hour=deduct_one_hour, ocr_rows_meta=uia_meta
            )
            if uia_parsed and all(p.get("drafter") and p.get("work_date") for p in uia_parsed):
                return {
                    "raw_text": uia_text,
                    "parsed_items": [uia_parsed[0]],
                    "partial_drafter": "",
                    "partial_dt": None,
                    "rows_meta": uia_meta
                }

    parsed = band_parsed or uia_parsed
    combined_text = "\n".join(filter(None, [band_text, uia_text]))
    combined_meta = (band_meta or []) + (uia_meta or [])

    # 만약 날짜/시간은 찾았는데 기안자명이 비어있거나, 기안자명만 클릭한 경우 (컬럼 개별 클릭 조합 지원)
    partial_dt = None
    partial_drafter = ""

    if parsed and parsed[0].get("work_date") and not parsed[0].get("drafter"):
        partial_dt = parsed[0]

    for meta_row in combined_meta:
        cand = extract_drafter_from_row_segments(
            meta_row.get("segments", []),
            known_names=known_names,
            admin_names=admin_names
        )
        if cand:
            partial_drafter = cand
            break

    if partial_dt and partial_drafter:
        partial_dt["drafter"] = partial_drafter
        return {
            "raw_text": combined_text,
            "parsed_items": [partial_dt],
            "partial_drafter": "",
            "partial_dt": None,
            "rows_meta": combined_meta
        }

    return {
        "raw_text": combined_text,
        "parsed_items": parsed,
        "partial_drafter": partial_drafter,
        "partial_dt": partial_dt,
        "rows_meta": combined_meta
    }


# ==============================================================================
# 4세대 나이스 복무(출장·연가·조퇴·외출·병가·공가·특별휴가) 행 클릭 & Ctrl+C 추출
# ==============================================================================

_TRIP_SPECIFIC_KEYWORDS = (
    "관내출장", "관외출장", "국내출장", "국외출장", "출장신청",
)
_TRIP_KEYWORDS = (
    "관내출장", "관외출장", "국내출장", "국외출장", "출장신청", "출장",
)
_TRIP_SUB_KEYWORDS = ("관내", "관외")

_LEAVE_SPECIFIC_KEYWORDS = (
    "반일연가(오전)", "반일연가(오후)", "반일연가",
    "오전반일", "오후반일", "시간외연가",
    "특별휴가", "경조사휴가", "학습휴가", "장기재직휴가", "포상휴가", "청원휴가", "모성보호",
    "연가", "조퇴", "외출", "지각", "병가", "공가", "휴직",
)
_LEAVE_KEYWORDS = _LEAVE_SPECIFIC_KEYWORDS + ("휴가",)

_DUTY_FALLBACK_KEYWORDS = ("근무상황신청", "개인근무상황신청")

# 복무(출장·연가)가 절대 아닌 항목 (초과근무, 취소·반려, 검색 UI, 회계·여비·공문 안내 등)
_DUTY_HARD_EXCLUDE_TERMS = (
    "초과근무", "조과근", "시간외근무", "시간외",
    "기결취소", "기결취", "신청취소", "출장취소", "연가취소", "복무취소", "결재취소",
    "조회기간", "검색기간", "조회조건", "검색조건", "조회일자", "기준일자",
    "일괄결재", "엑셀다운", "초기화", "결재함조회", "문서함조회", "연가사용촉진",
    "출장비", "출장여비", "여비지급", "여비정산", "출장정산", "여비신청", "여비",
    "지출결의", "지출품의", "연가보상", "보상비", "복무기강", "복무점검",
    "가정통신문", "생활지도", "방학중", "학부모", "지급계획", "정산안내",
    "출장보고서", "결과보고", "사전답사",
)

# 사이드바 메뉴명·테이블 헤더·복합 비복무 단어 (이 단어 안에 포함된 '출장'/'연가'/'휴가'는 복무 유형으로 오인하지 않도록 제거 후 판별)
_DUTY_MENU_AND_NOISE_TERMS = (
    "개인출장관리", "개인근무상황관리", "근무상황부조회", "근무상황조회", "근무상황관리", "근무상황부",
    "출장관리", "출장현황", "출장내역", "출장보고", "출장지", "출장목적", "출장자",
    "복무관리", "복무현황", "연가현황", "연가일수", "연가사용", "연가촉진", "연가계획",
    "휴가철", "휴가계획", "휴가안내", "지각생", "외출증", "외출금지",
)

_DUTY_COMPOUND_SURNAMES = ("남궁", "황보", "제갈", "선우", "독고", "동방", "사공", "서문")

_DUTY_NON_PERSON_WORDS = {
    "전주", "전주시", "김제", "김제시", "정읍", "정읍시", "남원", "남원시", "익산", "익산시", "군산", "군산시",
    "완주", "완주군", "장수", "장수군", "진안", "진안군", "무주", "무주군", "임실", "임실군", "순창", "순창군",
    "고창", "고창군", "부안", "부안군", "전북", "서울", "대전", "세종", "광주", "부산", "대구", "인천",
    "관내", "관외", "국내", "국외", "개인", "공적", "사유", "방문", "현장", "체험", "학습", "연수", "회의",
    "협의", "협의회", "심사", "평가", "지도", "점검", "참관", "인솔", "동행", "지원", "봉사", "진료", "검진", "치료",
    "휴양", "경조", "결혼", "장례", "공연", "강당", "교실", "병원", "치과", "내과", "외과", "약국", "부설",
    "전주부설", "부설초", "교육청", "지원청", "연수원", "연구회", "위원회", "간담회", "설명회", "워크숍",
    "종일", "전일", "반일", "오전", "오후", "시간", "기간", "일시", "내용", "장소", "출장지", "행선지",
    "방과후", "정보화", "한글날", "컨설팅", "교육부", "장학사", "연구사", "교직원", "학부모", "학생회",
    "교과서", "졸업생", "신입생", "재학생", "방문객", "민원인", "담당자", "관리자", "책임자", "대표자",
    "참석자", "인솔자", "지도자", "진행자", "계획", "안내", "공문", "제출", "홍보", "통지", "결과", "보고",
}

_DUTY_PLACE_SUFFIXES = (
    "지원청", "교육청", "연수원", "연구회", "위원회", "간담회", "설명회", "발표회", "전시회", "박람회",
    "시상식", "졸업식", "입학식", "수료식", "행정실", "교무실", "보건실", "상담실", "자료실", "도서관",
    "체육관", "복지관", "운동장", "교육장", "시청", "군청", "구청", "도청", "센터",
    "시", "군", "읍", "면", "청", "팀", "초", "중", "고"
)

_APPROVAL_STATUS_WORDS = {
    "완결", "완춑", "완겨", "전결", "대결", "후결", "대기", "결재대기", "결재다기",
    "진행", "진행중", "승인", "반려", "미결", "회수", "결재완료", "결재완결", "결재진행",
    "기결", "상신", "완료", "보류",
}


def _is_non_duty_excluded_text(text: str) -> bool:
    """
    클릭한 텍스트가 출장·연가 등 실제 복무 일정이 아닌 제외 대상인지 판별합니다.
    (초과근무, 기결취소/반려/회수, 나이스 검색필터/메뉴바, 여비/출장비/회계/공문안내 등)
    """
    if not text:
        return True
    compact = re.sub(r"\s+", "", text)
    for kw in _DUTY_HARD_EXCLUDE_TERMS:
        if kw in compact:
            return True
    # 단독 결재상태 토큰으로 '반려', '회수', '취소', '결재반려', '결재취소'가 있으면 무효 처리
    if re.search(r"(?:^|[\s|\[\(\/])(?:반려|회수|취소|결재반려|결재취소)(?:$|[\s|\]\)\/])", text):
        return True
    return False


def _is_duty_person_name_candidate(token: str, known_names: list = None) -> bool:
    if not token:
        return False
    base = settings.normalize_person_name(token)
    if not base or len(base) < 2 or len(base) > 4:
        return False
    if not re.match(r"^[가-힣]{2,4}$", base):
        return False
    if token.strip() in _DUTY_NON_PERSON_WORDS or base in _DUTY_NON_PERSON_WORDS:
        return False
    if token.strip() in EXCLUDE_KOREAN_WORDS or base in EXCLUDE_KOREAN_WORDS:
        return False
    for sub in EXCLUDE_SUBSTRINGS:
        if sub in base:
            return False

    # 이미 알고 있는 교직원 명단에 정확히 매칭되면 즉시 허용
    if known_names:
        norm_known = {settings.normalize_person_name(k) for k in known_names if k}
        if base in norm_known:
            return True

    # 3~4글자이면서 지역/기관 접미사('전주시', '교육청', '연수원' 등)로 끝나면 비인명 제외
    if len(base) >= 3 and base.endswith(_DUTY_PLACE_SUFFIXES):
        return False

    # 명단에 없는 4글자 단어는 복성(남궁/황보/제갈/선우 등)만 인명으로 인정하여
    # '안전점검', '장학지도', '진로체험', '민원처리' 같은 4글자 일반 명사 오인식을 원천 차단
    if len(base) == 4:
        return base[:2] in _DUTY_COMPOUND_SURNAMES

    return bool(base[0] in KOREAN_SURNAMES or base[:2] in _DUTY_COMPOUND_SURNAMES)


def verify_duty_owner(
    row_text: str,
    target_user_name: str,
    known_names: list = None,
    allow_unnamed: bool = False,
    user_role: str = "teacher",
    row_meta: list = None,
    header_cols: dict = None,
) -> tuple:
    """
    나이스 복무(출장·연가 등) 행의 기안자/신청자/대상자가 현재 Wizet 사용자(target_user_name)와 일치하는지 엄격히 검증합니다.
    - 타인이 기안자/신청자이거나 본인이 결재자(결재권자·최종결재자·승인자·검토자)인 경우 반드시 차단(False)합니다.
    - UIA 테이블 헤더(header_cols)가 확보된 경우 '기안자/신청자/성명' 컬럼과 '결재자/최종결재자' 컬럼 X좌표로 1차 정확 판별합니다.
    - 관리자(principal/vice_principal) 계정은 성명이 없는 행(allow_unnamed)을 절대 허용하지 않으며,
      날짜/기간 뒤쪽의 우측 결재자 슬롯('... | 2026.12.21 | 최상진 | 완결')에만 본인 이름이 1회 등장하는 경우도 결재자로 간주해 차단합니다.
    - 교사(teacher) 계정은 개인근무상황관리·개인출장관리처럼 타인 성명이 전혀 없고 성명 컬럼 자체가 없는 행만 allow_unnamed로 허용합니다.
    반환값: (is_match: bool, detected_applicant: str, reason: str)
      reason: 'matched' | 'personal_unnamed' | 'no_target_config' | 'other_applicant' | 'approver_only' | 'name_not_found'
    """
    target_norm = settings.normalize_person_name(target_user_name or "")
    if not target_norm:
        return True, "", "no_target_config"
    if not row_text and not row_meta:
        return False, "", "name_not_found"

    is_admin = user_role in ("principal", "vice_principal")
    if is_admin:
        # 관리자(교장/교감)는 본인 성명이 신청자로 명시 확인되지 않은 무명 행을 절대 자동등록하지 않음
        allow_unnamed = False

    known_names = known_names or []
    all_known = list(known_names) + [target_user_name, target_norm]
    norm_known_others = {
        settings.normalize_person_name(k)
        for k in known_names
        if k and settings.normalize_person_name(k) and settings.normalize_person_name(k) != target_norm
    }

    target_word_re = re.compile(
        rf"(?<![가-힣])(?:(?:교장|교감|교사|선생님|교무부장|연구부장|행정실장|부장|주무관|실무사)\s*)?{re.escape(target_norm)}(?:\s*(?:교장|교감|교사|선생님|부장|주무관|실무사|\([^)]*\)))?(?![가-힣])"
    )

    def _has_target_name(txt: str) -> bool:
        if not txt:
            return False
        if target_word_re.search(txt):
            return True
        compact_s = re.sub(r"\s+", "", txt)
        if compact_s == target_norm:
            return True
        return False

    # 0) UIA 테이블 헤더 컬럼 X좌표 기반 최우선 판별 (DOM 좌표 정확 매칭)
    effective_text = row_text or ""
    stripped_target_from_approver_col = False
    if row_meta and isinstance(header_cols, dict):
        app_cols = header_cols.get("applicant_cols") or []
        apv_cols = header_cols.get("approver_cols") or []
        all_segs = []
        for rm in row_meta:
            for seg in (rm.get("segments") or []):
                if seg.get("text", "").strip():
                    all_segs.append(seg)

        def _seg_in_cols(seg, cols):
            sx = seg.get("x", 0)
            sr = seg.get("right", sx + seg.get("w", 0))
            scx = (sx + sr) / 2.0
            for cl, cr in cols:
                if (cl - 12) <= scx <= (cr + 12):
                    return True
                overlap = min(sr, cr) - max(sx, cl)
                if overlap >= max(8, min(sr - sx, cr - cl) * 0.35):
                    return True
            return False

        # 0-A) 신청자/기안자/성명 컬럼이 존재하고 값이 있으면 즉시 확정 판별!
        if app_cols and all_segs:
            app_texts = [s["text"].strip() for s in all_segs if _seg_in_cols(s, app_cols)]
            app_joined = " ".join(app_texts).strip()
            if app_joined:
                if _has_target_name(app_joined):
                    return True, target_norm, "matched"
                # 신청자 컬럼에 다른 사람 이름이 있는 경우 즉시 차단
                det_other = ""
                for kn in sorted(norm_known_others, key=len, reverse=True):
                    if re.search(rf"(?<![가-힣]){re.escape(kn)}(?![가-힣])", app_joined):
                        det_other = kn
                        break
                if not det_other:
                    for tok in re.findall(r"(?<![가-힣])([가-힣]{2,4})(?![가-힣])", app_joined):
                        tn = settings.normalize_person_name(tok)
                        if tn and tn != target_norm and tn not in EXCLUDE_KOREAN_WORDS and tn not in _DUTY_NON_PERSON_WORDS:
                            det_other = tn
                            break
                # 본인이 결재자 컬럼에 있는지 확인하여 안내 문구 구분
                in_apv = bool(apv_cols and any(_has_target_name(s["text"]) for s in all_segs if _seg_in_cols(s, apv_cols)))
                return False, det_other, ("approver_only" if in_apv else "other_applicant")

        # 0-B) 결재자/최종결재자/승인자 컬럼 셀 제거 (결재자 이름이 신청자로 오인되지 않도록 원천 분리)
        if apv_cols and all_segs:
            kept_texts = []
            for s in all_segs:
                in_apv = _seg_in_cols(s, apv_cols)
                in_app = bool(app_cols and _seg_in_cols(s, app_cols))
                if in_apv and not in_app:
                    if _has_target_name(s["text"]):
                        stripped_target_from_approver_col = True
                    continue
                kept_texts.append(s["text"].strip())
            if kept_texts:
                effective_text = "  |  ".join(kept_texts)

    # 1) 명시적 결재자/결재권자/승인자/검토자/협조자/전결자 라벨 영역 마스킹
    approver_label_pat = re.compile(
        r"(?:결\s*재\s*자(?:\s*명)?|최\s*종\s*결\s*재(?:\s*자)?|결\s*재\s*권\s*자|승\s*인\s*자|승\s*인\s*권\s*자|"
        r"검\s*토\s*자|협\s*조\s*자|전\s*결\s*자|대\s*결\s*자|결\s*재\s*선)\s*[:：|]?\s*"
        r"(?:교장|교감|교무부장|연구부장|행정실장|부장|교사)?\s*([가-힣]{2,4})"
    )
    approver_box_pat = re.compile(
        r"(?:^|[\s|])(?:검\s*토|협\s*조|결\s*재|승\s*인|전\s*결|대\s*결)\s*[:：]\s*"
        r"(?:교장|교감|교무부장|연구부장|행정실장|부장|교사)?\s*([가-힣]{2,4})"
    )
    target_masked_as_approver = stripped_target_from_approver_col

    def _mask_approver(m):
        nonlocal target_masked_as_approver
        if settings.normalize_person_name(m.group(1)) == target_norm:
            target_masked_as_approver = True
        return " | "

    cleaned = approver_label_pat.sub(_mask_approver, effective_text)
    cleaned = approver_box_pat.sub(_mask_approver, cleaned)

    # 2) 명시적 신청자/기안자/출장자/성명 라벨이 있는 경우 최우선 확정 판별
    explicit_applicant_pat = re.compile(
        r"(?:기\s*안\s*자(?:\s*명)?|신\s*청\s*자(?:\s*명)?|출\s*장\s*자(?:\s*명)?|복\s*무\s*자|대\s*상\s*자|작\s*성\s*자|성\s*명)\s*[:：|]?\s*"
        r"(?:교장|교감|교사|선생님|주무관|실무사|행정실장|부장)?\s*([가-힣]{2,4})"
    )
    m_exp = explicit_applicant_pat.search(cleaned)
    if m_exp:
        cand = settings.normalize_person_name(m_exp.group(1))
        if cand == target_norm:
            return True, cand, "matched"
        if cand and cand not in EXCLUDE_KOREAN_WORDS and cand not in _DUTY_NON_PERSON_WORDS:
            return False, cand, ("approver_only" if target_masked_as_approver else "other_applicant")

    # 3) 파이프(|) / 탭(\t)으로 구분된 셀 단위로 분석
    segments = [seg.strip() for seg in re.split(r"\s*\|\s*|\t+", cleaned) if seg.strip()]

    # 본인 이름 등장 위치 전부 수집
    target_seg_indices = []
    for idx, seg in enumerate(segments):
        if _has_target_name(seg):
            target_seg_indices.append(idx)

    # 행 전체에서 타인 성명 추출 (1. 알려진 교직원 명단은 복합 셀 내부까지 탐지, 2. 단독/준단독 성명 셀, 3. 괄호 안 성명)
    found_other_names = []  # [(seg_idx, char_pos, norm_name, is_known)]
    semi_standalone_re = re.compile(
        r"^(?:(?:\d+(?:-\d+)?\s+)?(?:교장|교감|교사|선생님|교무부장|연구부장|행정실장|부장|주무관|실무사|담당)?\s*)"
        r"([가-힣]{2,4})"
        r"(?:\s*(?:교장|교감|교사|선생님|부장|주무관|실무사|\([^)]*\)|\d{2,4}[-./]\d{1,2}[-./]\d{1,2}.*))?$"
    )
    bracket_name_re = re.compile(r"[\(\[](?:교장|교감|교사|선생님|부장|주무관|실무사)?\s*([가-힣]{2,4})[\)\]]")

    for idx, seg in enumerate(segments):
        # 3-1) 알고 있는 교직원 명단 (예: '1 홍길동', '홍길동 2026.12.21', '출장신청(홍길동)' 등 복합 셀 포함)
        for kn in sorted(norm_known_others, key=len, reverse=True):
            m_kn = re.search(rf"(?<![가-힣]){re.escape(kn)}(?![가-힣])", seg)
            if m_kn:
                found_other_names.append((idx, m_kn.start(), kn, True))

        # 3-2) 단독/준단독 성명 셀 (예: '홍길동', '1 홍길동', '3-2 홍길동', '교사 홍길동', '홍길동(교사)', '홍길동 2026.12.21')
        m_cell = semi_standalone_re.match(seg)
        if m_cell:
            cand_raw = m_cell.group(1)
            cand_norm = settings.normalize_person_name(cand_raw)
            if cand_norm and cand_norm != target_norm and _is_duty_person_name_candidate(cand_raw, all_known):
                if not any(o[0] == idx and o[2] == cand_norm for o in found_other_names):
                    found_other_names.append((idx, m_cell.start(1), cand_norm, cand_norm in norm_known_others))

        # 3-3) 괄호/대괄호 안 성명 (예: '출장신청(홍길동)')
        for m_br in bracket_name_re.finditer(seg):
            cand_raw = m_br.group(1)
            cand_norm = settings.normalize_person_name(cand_raw)
            if cand_norm and cand_norm != target_norm and _is_duty_person_name_candidate(cand_raw, all_known):
                if not any(o[0] == idx and o[2] == cand_norm for o in found_other_names):
                    found_other_names.append((idx, m_br.start(1), cand_norm, cand_norm in norm_known_others))

    # 3-A) 행에 본인 이름 자체가 없는 경우 -> 즉시 차단!
    if not target_seg_indices:
        other_name = ""
        if found_other_names:
            other_name = found_other_names[0][2]
        else:
            for tok in re.findall(r"(?<![가-힣])([가-힣]{2,4})(?![가-힣])", cleaned):
                tn = settings.normalize_person_name(tok)
                if tn and tn != target_norm and _is_duty_person_name_candidate(tok, all_known):
                    other_name = tn
                    break
        if other_name:
            return False, other_name, ("approver_only" if target_masked_as_approver else "other_applicant")
        if target_masked_as_approver:
            return False, "", "approver_only"
        if allow_unnamed:
            return True, target_norm, "personal_unnamed"
        return False, "", "name_not_found"

    # 3-B) 행에 본인 이름이 있는 경우 -> 본인보다 앞쪽(왼쪽)에 다른 신청자/기안자가 있는지 엄격 검사
    first_target_idx = target_seg_indices[0]
    for o_idx, o_pos, o_name, _ in found_other_names:
        if o_idx < first_target_idx:
            return False, o_name, "approver_only"

    # 같은 셀 안에 '홍길동 최상진'처럼 다른 사람 이름이 본인보다 먼저 나오는 경우도 검사
    if 0 <= first_target_idx < len(segments):
        same_seg = segments[first_target_idx]
        t_pos = same_seg.find(target_norm)
        if t_pos > 0:
            before_target = same_seg[:t_pos]
            for o_idx, o_pos, o_name, _ in found_other_names:
                if o_idx == first_target_idx and o_pos < t_pos:
                    return False, o_name, "approver_only"
            for tok in re.findall(r"(?<![가-힣])([가-힣]{2,4})(?![가-힣])", before_target):
                tnorm = settings.normalize_person_name(tok)
                if tnorm and tnorm != target_norm and _is_duty_person_name_candidate(tok, all_known):
                    return False, tnorm, "approver_only"

    # 3-C) 관리자(교장/교감) 결재권자 오인식 3중 방어!
    # 신청자 이름이 OCR에서 누락되거나 오인식(예: 홍길동->몸길동)되어 우측 결재자 위치의 관리자 이름만 남은 경우 차단
    if is_admin and len(target_seg_indices) == 1:
        # 방어 1: 교장(principal)의 경우 교내 교직원 명단의 타인이 행 어디에든 등장하면 본인은 결재자임
        if user_role == "principal":
            for _, _, o_name, is_known in found_other_names:
                if is_known:
                    return False, o_name, "approver_only"

        # 방어 2: 우측 결재자 슬롯 패턴
        # 날짜/기간이 본인 이름보다 앞쪽 셀에 있고, 본인 이름이 마지막 셀이거나 바로 뒤에 결재상태('완결','대기','진행','전결' 등)가 오는 경우
        date_in_prior = any(
            re.search(r"(?:20\d{2}|\d{2})[-./년]\s*\d{1,2}[-./월]\s*\d{1,2}", segments[i])
            for i in range(0, first_target_idx)
        )
        if not date_in_prior and 0 <= first_target_idx < len(segments):
            t_pos2 = segments[first_target_idx].find(target_norm)
            if t_pos2 > 0 and re.search(r"(?:20\d{2}|\d{2})[-./년]\s*\d{1,2}[-./월]\s*\d{1,2}", segments[first_target_idx][:t_pos2]):
                date_in_prior = True

        next_is_status = False
        if first_target_idx == len(segments) - 1:
            next_is_status = True
        elif first_target_idx + 1 < len(segments):
            nxt_compact = re.sub(r"\s+", "", segments[first_target_idx + 1])
            if nxt_compact in _APPROVAL_STATUS_WORDS or any(nxt_compact.startswith(st) for st in ("결재대기", "결재완결", "결재진행", "진행중", "완결", "전결", "대결")):
                next_is_status = True
        # 같은 셀 안에서 '최상진 완결'처럼 바로 뒤에 결재상태가 붙은 경우
        if not next_is_status and 0 <= first_target_idx < len(segments):
            tail_after = segments[first_target_idx][segments[first_target_idx].find(target_norm) + len(target_norm):].strip()
            tail_compact = re.sub(r"\s+", "", tail_after)
            if tail_compact and any(tail_compact == st or tail_compact.startswith(st) for st in _APPROVAL_STATUS_WORDS):
                next_is_status = True

        if date_in_prior and next_is_status:
            return False, "", "approver_only"

        # 방어 3: OCR이 타인 성씨를 오인식(예: 홍길동 -> 몸길동)하여 본인 앞에 미확인 3글자 단독 한글 셀이 남은 경우
        if first_target_idx >= 2:
            for i in range(0, first_target_idx):
                seg_i = segments[i].strip()
                if re.match(r"^[가-힣]{3}$", seg_i):
                    if (
                        seg_i not in EXCLUDE_KOREAN_WORDS
                        and seg_i not in _DUTY_NON_PERSON_WORDS
                        and not any(sub in seg_i for sub in EXCLUDE_SUBSTRINGS)
                        and not seg_i.endswith(_DUTY_PLACE_SUFFIXES)
                    ):
                        return False, seg_i, "approver_only"

    return True, target_norm, "matched"


def _detect_duty_type(text: str) -> tuple:
    """
    텍스트에서 복무 유형(출장/연가 등)을 엄격하게 판별합니다.
    - 초과근무, 기결취소·반려·회수, 검색필터 UI, 여비·출장비·회계·공문 안내는 최우선 제외합니다.
    - 사이드바 메뉴('개인출장관리' 등)나 비복무 복합어 안의 '출장'/'연가'에 오반응하지 않도록 제거 후 검사합니다.
    반환값: (duty_type: 'trip' | 'leave' | '', raw_label: str)
    """
    if not text:
        return "", ""

    # 1) 초과근무 / 취소·반려 / 검색필터 / 여비·회계·공문 안내 최우선 차단
    if _is_non_duty_excluded_text(text):
        return "", ""

    # 2) 사이드바 메뉴·헤더·비복무 복합어 제거 후 본문만 검사
    sanitized_text = text
    for noise in _DUTY_MENU_AND_NOISE_TERMS:
        if noise in sanitized_text:
            sanitized_text = sanitized_text.replace(noise, " ")
    sanitized_compact = re.sub(r"\s+", "", sanitized_text)
    if not sanitized_compact:
        return "", ""

    # 3) 명확한 출장 계열 키워드 ('관내출장', '관외출장', '국내출장', '국외출장', '출장신청')
    for kw in _TRIP_SPECIFIC_KEYWORDS:
        if kw in sanitized_compact:
            return "trip", kw

    # 4) 명확한 연가·조퇴·외출·지각·병가·공가·특별휴가 계열 키워드
    for kw in _LEAVE_SPECIFIC_KEYWORDS:
        if kw in sanitized_compact:
            return "leave", kw

    # 일반 공문·안내문 키워드 존재 여부 및 명시적 시간/기간 존재 여부
    has_notice_word = any(k in sanitized_compact for k in ("계획", "안내", "공문", "제출", "홍보", "통지", "알림", "실시", "추진"))
    has_time_hint = bool(re.search(r"\d{1,2}\s*[:;시]\s*\d{2}|\d{1,2}\s*시", sanitized_text))
    has_tilde_range = bool(re.search(r"(?:20\d{2}|\d{2})[-./년]\s*\d{1,2}[-./월]\s*\d{1,2}.*[~∼〜～].*(?:20\d{2}|\d{2})[-./년]\s*\d{1,2}[-./월]\s*\d{1,2}", sanitized_text))

    # 5) 일반 '출장' / '휴가' 키워드 (공문/계획서 제목 속 일반 단어 오인식 방지)
    if "출장" in sanitized_compact:
        is_standalone_trip = bool(re.search(r"(?:^|[\s|\[\(\/])출장(?:$|[\s|\]\)\/])", sanitized_text))
        if not has_notice_word or is_standalone_trip or has_time_hint:
            return "trip", "출장"

    if "휴가" in sanitized_compact:
        is_standalone_vac = bool(re.search(r"(?:^|[\s|\[\(\/])휴가(?:$|[\s|\]\)\/])", sanitized_text))
        if not has_notice_word or is_standalone_vac or has_time_hint:
            return "leave", "휴가"

    # 6) 관내 / 관외 단독 표기 (반드시 명시적 시간 또는 ~ 날짜범위가 있고, 안내/계획/지도 공문이 아닐 때만)
    if not has_notice_word and (has_time_hint or has_tilde_range):
        if not any(k in sanitized_compact for k in ("안전지도", "생활지도", "현장점검", "실태조사")):
            for kw in _TRIP_SUB_KEYWORDS:
                if re.search(rf"(?:^|[\s|\[\(\/]){kw}(?:$|[\s|\]\)\/])", sanitized_text):
                    return "trip", f"{kw}출장"

    # 7) 근무상황신청 명시 표기만 허용 (단순 '근무상황'은 메뉴·제목 오인식 방지를 위해 제외)
    for kw in _DUTY_FALLBACK_KEYWORDS:
        if kw in sanitized_compact:
            return "leave", kw

    return "", ""


def _normalize_ymd(y_str: str, m_str: str, d_str: str) -> str:
    try:
        y = int(y_str)
        if y < 100:
            y += 2000
        m = int(m_str)
        d = int(d_str)
        if not (2000 <= y <= 2099 and 1 <= m <= 12 and 1 <= d <= 31):
            return ""
        # 유효한 달력 날짜인지 검증
        datetime(y, m, d)
        return f"{y:04d}-{m:02d}-{d:02d}"
    except Exception:
        return ""


def _normalize_hm(h_str: str, m_str: str) -> str:
    try:
        h = int(h_str)
        m = int(m_str)
        if not (0 <= h <= 23 and 0 <= m <= 59):
            return ""
        return f"{h:02d}:{m:02d}"
    except Exception:
        return ""


def _default_duty_times(text: str, start_ymd: str, end_ymd: str) -> tuple:
    """
    명시적인 시:분 시간이 없을 때의 기본 시작/종료 시간과 반일(오전/오후) 명시 여부를 반환합니다.
    반환값: (start_hm, end_hm, has_explicit_half_day: bool)
    """
    compact = re.sub(r"\s+", "", text or "")
    if start_ymd == end_ymd:
        if "오전" in compact and "오후" not in compact:
            return "08:30", "12:30", True
        if "오후" in compact and "오전" not in compact:
            return "12:30", "16:30", True
    return "08:30", "16:30", False


def _normalize_duty_text_for_time(text: str) -> str:
    """
    나이스 복무 텍스트(OCR / UIA / 클립보드)에서 날짜·시간 인식에 방해가 되는
    전각 기호 및 OCR 숫자 오인식(O->0, I/l->1)을 보정합니다.
    """
    if not text:
        return ""
    s = (
        text.replace("：", ":")
        .replace("；", ":")
        .replace("～", "~")
        .replace("∼", "~")
        .replace("〜", "~")
        .replace("－", "-")
        .replace("–", "-")
        .replace("—", "-")
        .replace("．", ".")
    )
    # 숫자 인접 O/o -> 0, I/l -> 1 보정 (예: 09:OO -> 09:00, O8:30 -> 08:30, I4:00 -> 14:00)
    s = re.sub(r"(?<=\d)[Oo](?=\d|:|\.|시|\s|~|-|\||$)", "0", s)
    s = re.sub(r"(?<=[:.\s~|(-])[Oo](?=\d)", "0", s)
    s = re.sub(r"(?<=\d)[Il](?=\d|:|\.|시|\s|~|-|\||$)", "1", s)
    s = re.sub(r"(?<=[:.\s~|(-])[Il](?=\d)", "1", s)
    return s


def _parse_ampm_hm(ampm: str, h_str: str, m_str: str) -> str:
    try:
        h = int(h_str)
        m = int(m_str) if m_str else 0
        ap = (ampm or "").strip().lower()
        if ap in ("오후", "pm"):
            if 1 <= h <= 11:
                h += 12
        elif ap in ("오전", "am"):
            if h == 12:
                h = 0
        if h == 24 and m == 0:
            return "23:59"
        if not (0 <= h <= 23 and 0 <= m <= 59):
            return ""
        return f"{h:02d}:{m:02d}"
    except Exception:
        return ""


def _is_range_sep_between(text: str, pos_a: int, pos_b: int) -> bool:
    if pos_b < pos_a:
        return False
    between = text[pos_a:pos_b]
    return bool(re.search(r"[~\-ㅡ一]|부터|에서", between))


def _extract_duty_period_from_line(line: str) -> tuple:
    """
    한 행(또는 병합된 2줄 셀)의 텍스트에서 복무 시작/종료 일시('YYYY-MM-DD HH:MM', 'YYYY-MM-DD HH:MM')를
    시간까지 정확하게 추출합니다.

    지원 형식:
      - 2026.12.03. 14:00 ~ 2026.12.03. 16:30 (마침표, 요일, 괄호, 파이프(|) 포함)
      - 2026.12.03 | 14:00 | ~ | 2026.12.03 | 16:30
      - 2026.12.03 | 2026.12.03 | 13:30 | 16:30 (시작일|종료일|시작시간|종료시간 분리 컬럼)
      - 2026.12.03 ~ 2026.12.04 | 교육지원청 | 09:00 ~ 17:00 (기간/시간 사이 타 컬럼 존재)
      - 2026.12.03 (14:00~16:30) / 2026.12.03 14시 ~ 16시 30분 / 오후 2시 ~ 오후 4시 30분
      - 2026.12.03 14.00 ~ 2026.12.03 16.30 (OCR 콜론->마침표 오인식)
      - 2026.12.03 | 1330 | 1630 (OCR 콜론 탈락 4자리 시간)
      - 2026.12.03 14:00 ~ | 2시간 30분 (시작시간 + 소요시간으로 종료시간 계산)
      - 반일연가(오전/오후), 조퇴(시작시간~16:30), 지각(08:30~도착시간)

    반환값: (start_dt_str, end_dt_str, has_explicit_range: bool, has_explicit_time: bool)
    """
    if not line:
        return "", "", False, False

    norm_line = _normalize_duty_text_for_time(line)

    # 1) 모든 유효 날짜 토큰 추출 (뒤에 마침표 '.' 및 '(요일)' 허용, OCR 점 탈락 '2026.1203' 보정 포함)
    date_pat = re.compile(
        r"(?<!\d)(?:(20\d{2}|\d{2})\s*[-./년]\s*(\d{1,2})\s*[-./월]\s*(\d{1,2})|(20\d{2})\s*[-./]\s*(\d{2})(\d{2}))\s*일?\.?(?:\s*\([월화수목금토일]\))?"
    )
    dates = []
    masked_chars = list(norm_line)
    for m in date_pat.finditer(norm_line):
        y_s = m.group(1) or m.group(4)
        mo_s = m.group(2) or m.group(5)
        d_s = m.group(3) or m.group(6)
        ymd = _normalize_ymd(y_s, mo_s, d_s)
        if not ymd:
            continue
        prefix = norm_line[max(0, m.start() - 14):m.start()]
        is_draft = any(k in prefix for k in ("기안일", "상신일", "결재일", "등록일", "작성일", "신청일"))
        dates.append({
            "start": m.start(),
            "end": m.end(),
            "ymd": ymd,
            "is_draft": is_draft,
        })
        # 날짜 영역을 공백으로 마스킹하여 날짜 내부의 '12.03'이나 '2026'이 시간으로 오인식되지 않게 차단
        for idx in range(m.start(), m.end()):
            masked_chars[idx] = " "

    if not dates:
        return "", "", False, False

    masked_line = "".join(masked_chars)

    # 2) 날짜가 마스킹된 문자열에서 모든 명시적 시간 토큰 추출
    times = []
    used_spans = []

    def _span_overlaps(s_idx: int, e_idx: int) -> bool:
        return any(not (e_idx <= us or s_idx >= ue) for us, ue in used_spans)

    # 2a) 콜론/세미콜론/마침표 형식 시간 (예: 14:00, 9:30, 오후 1:30, 14.00)
    hm_colon_pat = re.compile(
        r"(?:(오전|오후|AM|PM|am|pm)\s*)?(?<![\d.])(\d{1,2})\s*([:;.]\s*)(\d{2})(?![\d.])\s*(분)?"
    )
    for m in hm_colon_pat.finditer(masked_line):
        if _span_overlaps(m.start(), m.end()):
            continue
        sep = m.group(3).strip()
        tail = masked_line[m.end():m.end() + 4]
        # 마침표('.') 구분자는 금액/거리/일수(예: 12.50km, 3.50시간, 1.00일)와 혼동되지 않도록 검증
        if sep == ".":
            if re.match(r"^\s*(?:원|km|m|%|일|시간|회|명|건)", tail, re.IGNORECASE):
                continue
        hm = _parse_ampm_hm(m.group(1), m.group(2), m.group(4))
        if not hm:
            continue
        times.append({
            "start": m.start(),
            "end": m.end(),
            "hm": hm,
            "kind": "colon",
        })
        used_spans.append((m.start(), m.end()))

    # 2b) 한글 '시' / '시 분' 형식 시간 (예: 14시, 14시 30분, 오후 2시, 오후 2시 30분)
    # 주의: '3시간'처럼 '시' 뒤에 '간'이 붙는 소요시간은 (?!간)으로 확실히 제외!
    hm_kor_pat = re.compile(
        r"(?:(오전|오후|AM|PM|am|pm)\s*)?(?<!\d)(\d{1,2})\s*시(?!간)(?:\s*(\d{1,2})\s*분)?"
    )
    for m in hm_kor_pat.finditer(masked_line):
        if _span_overlaps(m.start(), m.end()):
            continue
        hm = _parse_ampm_hm(m.group(1), m.group(2), m.group(3) or "00")
        if not hm:
            continue
        times.append({
            "start": m.start(),
            "end": m.end(),
            "hm": hm,
            "kind": "kor",
        })
        used_spans.append((m.start(), m.end()))

    # 2c) OCR이 콜론(':')을 누락시켜 4자리 숫자로 읽은 경우 보조 추출 (예: 1330 ~ 1630 또는 | 1330 | 1630)
    if len(times) < 2:
        hm_compact_pat = re.compile(r"(?<![\d.])(\d{2})(\d{2})(?![\d.])")
        compact_cands = []
        for m in hm_compact_pat.finditer(masked_line):
            if _span_overlaps(m.start(), m.end()):
                continue
            tail = masked_line[m.end():m.end() + 4]
            if re.match(r"^\s*(?:원|년|호|번|km|m|%|명|건|교시)", tail, re.IGNORECASE):
                continue
            hh, mm = int(m.group(1)), int(m.group(2))
            val4 = hh * 100 + mm
            if 1900 <= val4 <= 2099:
                continue
            if 7 <= hh <= 19 and mm in (0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55):
                compact_cands.append({
                    "start": m.start(),
                    "end": m.end(),
                    "hm": f"{hh:02d}:{mm:02d}",
                    "kind": "compact4",
                })
        # 4자리 보정은 2개 이상 쌍으로 존재하거나 기존 시간 1개와 짝을 이룰 때만 채택
        if len(times) + len(compact_cands) >= 2:
            times.extend(compact_cands)

    times.sort(key=lambda t: t["start"])
    non_draft_dates = [d for d in dates if not d["is_draft"]]
    avail_dates = non_draft_dates if non_draft_dates else dates

    # 3) 날짜 토큰과 시간 토큰의 위치 관계를 분석하여 최적의 시작/종료 일시 매칭
    if len(times) >= 2:
        # 3-1) 각 시간 바로 앞에 짝지어진 날짜(date + time 쌍) 찾기
        dt_pairs = []
        for t in times:
            best_d = None
            for d in dates:
                gap = t["start"] - d["end"]
                if 0 <= gap <= 24:
                    # 날짜와 시간 사이에 다른 숫자나 다른 날짜가 끼어 있지 않아야 함
                    between = norm_line[d["end"]:t["start"]]
                    if not re.search(r"\d", between):
                        best_d = d
            if best_d is not None:
                dt_pairs.append({"d": best_d, "t": t})

        # 3-1a) 범위 구분자(~, -, 부터)로 직접 연결된 (date1+time1) ~ (date2+time2) 최우선!
        if len(dt_pairs) >= 2:
            for i in range(len(dt_pairs) - 1):
                p1, p2 = dt_pairs[i], dt_pairs[i + 1]
                st = f"{p1['d']['ymd']} {p1['t']['hm']}"
                ed = f"{p2['d']['ymd']} {p2['t']['hm']}"
                if ed > st and _is_range_sep_between(norm_line, p1["t"]["end"], p2["d"]["start"]):
                    diff_days = (datetime.strptime(p2["d"]["ymd"], "%Y-%m-%d") - datetime.strptime(p1["d"]["ymd"], "%Y-%m-%d")).days
                    if 0 <= diff_days <= 60:
                        return st, ed, True, True

            # 3-1b) 구분자 없이 컬럼으로 나뉜 (date1 | time1 | date2 | time2)
            for i in range(len(dt_pairs) - 1):
                p1, p2 = dt_pairs[i], dt_pairs[i + 1]
                if p1["d"]["is_draft"] or p2["d"]["is_draft"]:
                    continue
                st = f"{p1['d']['ymd']} {p1['t']['hm']}"
                ed = f"{p2['d']['ymd']} {p2['t']['hm']}"
                if ed > st:
                    diff_days = (datetime.strptime(p2["d"]["ymd"], "%Y-%m-%d") - datetime.strptime(p1["d"]["ymd"], "%Y-%m-%d")).days
                    if 0 <= diff_days <= 60:
                        return st, ed, True, True

        # 3-2) 시간 쌍(t1, t2) 선택: 범위 구분자(~, -)로 연결된 시간 쌍을 최우선 선택
        chosen_t1, chosen_t2 = None, None
        for i in range(len(times) - 1):
            t1, t2 = times[i], times[i + 1]
            if _is_range_sep_between(norm_line, t1["end"], t2["start"]):
                chosen_t1, chosen_t2 = t1, t2
                break
        if chosen_t1 is None:
            # 범위 구분자가 없으면 첫 번째 유효한 (t1, t2) 쌍 사용
            chosen_t1, chosen_t2 = times[0], times[1]

        # 3-3) 시작일/종료일 두 날짜(date1 ~ date2 또는 date1 | date2)와 시간 쌍(t1, t2) 결합
        if len(avail_dates) >= 2:
            # 범위 구분자(~, -)로 연결된 날짜 쌍을 최우선 선택
            chosen_d1, chosen_d2 = None, None
            for i in range(len(avail_dates) - 1):
                d1, d2 = avail_dates[i], avail_dates[i + 1]
                if d2["ymd"] >= d1["ymd"]:
                    diff_days = (datetime.strptime(d2["ymd"], "%Y-%m-%d") - datetime.strptime(d1["ymd"], "%Y-%m-%d")).days
                    if 0 <= diff_days <= 60 and _is_range_sep_between(norm_line, d1["end"], d2["start"]):
                        chosen_d1, chosen_d2 = d1, d2
                        break
            if chosen_d1 is None:
                for i in range(len(avail_dates) - 1):
                    d1, d2 = avail_dates[i], avail_dates[i + 1]
                    if d2["ymd"] >= d1["ymd"]:
                        diff_days = (datetime.strptime(d2["ymd"], "%Y-%m-%d") - datetime.strptime(d1["ymd"], "%Y-%m-%d")).days
                        if 0 <= diff_days <= 60 and (d2["start"] - d1["end"]) <= 35:
                            chosen_d1, chosen_d2 = d1, d2
                            break
            if chosen_d1 is not None:
                st = f"{chosen_d1['ymd']} {chosen_t1['hm']}"
                ed = f"{chosen_d2['ymd']} {chosen_t2['hm']}"
                if ed > st:
                    return st, ed, True, True

        # 3-4) 단일 날짜 + 두 시간 (예: 2026.12.03 14:00 ~ 16:30, 2026.12.03 | 14:00 | 16:30)
        # 시간 바로 앞(또는 가장 가까운) 날짜 선택
        preceding = [d for d in avail_dates if d["end"] <= chosen_t1["start"]]
        chosen_d = preceding[-1] if preceding else min(avail_dates, key=lambda d: abs(d["start"] - chosen_t1["start"]))
        st = f"{chosen_d['ymd']} {chosen_t1['hm']}"
        ed = f"{chosen_d['ymd']} {chosen_t2['hm']}"
        if ed > st:
            return st, ed, True, True

    # 4) 명시적 시간이 1개만 추출된 경우: 소요시간(예: 2시간 30분) 또는 조퇴/지각 기준으로 종료/시작 시간 계산
    if len(times) == 1:
        t1 = times[0]
        preceding = [d for d in avail_dates if d["end"] <= t1["start"]]
        chosen_d = preceding[-1] if preceding else min(avail_dates, key=lambda d: abs(d["start"] - t1["start"]))

        dur_m = re.search(r"(\d{1,2})\s*시간(?:\s*(\d{1,2})\s*분)?", masked_line)
        if not dur_m:
            dur_m = re.search(r"(?<![:\d])(\d{1,2})\s*분", masked_line)
            if dur_m:
                dur_mins = int(dur_m.group(1))
            else:
                dur_mins = 0
        else:
            dur_mins = int(dur_m.group(1)) * 60 + (int(dur_m.group(2)) if dur_m.group(2) else 0)

        if 10 <= dur_mins <= 600:
            try:
                st_obj = datetime.strptime(f"{chosen_d['ymd']} {t1['hm']}", "%Y-%m-%d %H:%M")
                ed_obj = st_obj + timedelta(minutes=dur_mins)
                return st_obj.strftime("%Y-%m-%d %H:%M"), ed_obj.strftime("%Y-%m-%d %H:%M"), True, True
            except Exception:
                pass

        compact = re.sub(r"\s+", "", norm_line)
        if "조퇴" in compact and t1["hm"] < "16:30":
            return f"{chosen_d['ymd']} {t1['hm']}", f"{chosen_d['ymd']} 16:30", True, True
        if "지각" in compact and t1["hm"] > "08:30":
            return f"{chosen_d['ymd']} 08:30", f"{chosen_d['ymd']} {t1['hm']}", True, True

    # 5) 시간 표기가 전혀 없는 경우: 날짜 범위(date1 ~ date2 또는 인접 두 날짜)
    if len(avail_dates) >= 2:
        for i in range(len(avail_dates) - 1):
            d1, d2 = avail_dates[i], avail_dates[i + 1]
            if d2["ymd"] >= d1["ymd"]:
                diff_days = (datetime.strptime(d2["ymd"], "%Y-%m-%d") - datetime.strptime(d1["ymd"], "%Y-%m-%d")).days
                if 0 <= diff_days <= 60 and (_is_range_sep_between(norm_line, d1["end"], d2["start"]) or (d2["start"] - d1["end"]) <= 20):
                    t1_def, t2_def, has_half = _default_duty_times(norm_line, d1["ymd"], d2["ymd"])
                    return f"{d1['ymd']} {t1_def}", f"{d2['ymd']} {t2_def}", True, has_half

    # 6) 단일 날짜만 존재
    chosen_d = avail_dates[0]
    t1_def, t2_def, has_half = _default_duty_times(norm_line, chosen_d["ymd"], chosen_d["ymd"])
    return f"{chosen_d['ymd']} {t1_def}", f"{chosen_d['ymd']} {t2_def}", False, has_half


def _has_full_day_marker(text: str) -> bool:
    if not text:
        return False
    compact = re.sub(r"\s+", "", text)
    if any(k in compact for k in ("종일", "전일", "1일0시간", "연가(1일)")):
        return True
    # '1일', '2일' 등 1일 이상 일수가 있고 0일이 아닌 경우
    if re.search(r"(?<!\d)[1-9]\d?\s*일(?!\s*[1-9]\d?\s*시간)", text):
        # 날짜의 '03일'과 혼동하지 않도록 앞이 '월'이 아닌지 확인
        if not re.search(r"\d{1,2}\s*월\s*\d{1,2}\s*일", text):
            return True
    return False


def parse_neis_duty_text(text: str, ocr_rows_meta: list = None) -> list:
    """
    4세대 나이스 복무(출장·연가·조퇴·외출·병가·공가·특별휴가 등) 텍스트에서
    일정 목록을 추출합니다.
    - 같은 날짜/유형에 대해 '시간이 명시된(has_explicit_time=True)' 결과를
      기본값(08:30~16:30)보다 항상 우선 선택합니다.
    반환값: [{
        "type": "trip"|"leave",
        "raw_label": str,
        "start": "YYYY-MM-DD HH:MM",
        "end": "YYYY-MM-DD HH:MM",
        "has_explicit_time": bool,
        "has_explicit_range": bool,
        "is_full_day_explicit": bool,
        "raw_line": str
    }, ...]
    """
    candidates = []
    candidate_lines = []

    if ocr_rows_meta:
        for rmeta in ocr_rows_meta:
            row_txt = "  |  ".join(s.get("text", "") for s in rmeta.get("segments", []) if s.get("text", "").strip())
            if row_txt.strip():
                candidate_lines.append(row_txt.strip())

    if text:
        raw_lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        # 여러 줄로 분리된 단일 레코드(2줄 기간 셀, eXBuilder6 줄바꿈 복사 등) 병합본을 함께 평가
        if 2 <= len(raw_lines) <= 10:
            joined_all = "  |  ".join(raw_lines)
            if joined_all not in candidate_lines:
                candidate_lines.append(joined_all)
        for ln_s in raw_lines:
            if ln_s not in candidate_lines:
                candidate_lines.append(ln_s)

    for line in candidate_lines:
        dtype, raw_label = _detect_duty_type(line)
        if not dtype:
            continue
        start_dt, end_dt, has_range, has_time = _extract_duty_period_from_line(line)
        if not start_dt or not end_dt:
            continue
        candidates.append({
            "type": dtype,
            "raw_label": raw_label,
            "start": start_dt,
            "end": end_dt,
            "has_explicit_time": bool(has_time),
            "has_explicit_range": bool(has_range),
            "is_full_day_explicit": _has_full_day_marker(line),
            "raw_line": line,
        })

    if not candidates:
        return []

    # 명시적 시간이 있는 항목을 최우선 정렬 (08:30~16:30 기본 폴백보다 항상 우선!)
    candidates.sort(
        key=lambda c: (
            1 if c["has_explicit_time"] else 0,
            1 if c["has_explicit_range"] else 0,
        ),
        reverse=True
    )

    # 동일 (type, start_date)에 대해 명시적 시간이 있는 결과가 이미 있으면, 같은 날짜의 시간 미인식(08:30~16:30) 폴백은 버림
    explicit_dates = {(c["type"], c["start"][:10]) for c in candidates if c["has_explicit_time"]}
    results = []
    seen_keys = set()
    for c in candidates:
        if not c["has_explicit_time"] and (c["type"], c["start"][:10]) in explicit_dates:
            continue
        key = (c["type"], c["start"], c["end"])
        if key in seen_keys:
            continue
        seen_keys.add(key)
        results.append(c)

    return results


def parse_clipboard_duty_html_and_text(html_str: str, plain_text: str) -> tuple:
    """
    클립보드(Ctrl+C)에 복사된 나이스 출장/연가 HTML 테이블 또는 일반 텍스트에서 복무 일정을 추출합니다.
    반환값: (formatted_text, parsed_items, partial_period)
    """
    rows_meta = []
    formatted_lines = []

    if html_str and ("<tr" in html_str.lower() or "<td" in html_str.lower()):
        tr_matches = re.findall(r"<tr[^>]*>(.*?)</tr>", html_str, flags=re.IGNORECASE | re.DOTALL)
        for r_idx, tr_html in enumerate(tr_matches):
            td_matches = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr_html, flags=re.IGNORECASE | re.DOTALL)
            if not td_matches:
                continue
            segments = []
            for c_idx, td_inner in enumerate(td_matches):
                clean_cell = re.sub(r"<[^>]+>", " ", td_inner)
                clean_cell = (
                    clean_cell.replace("&nbsp;", " ")
                    .replace("&lt;", "<")
                    .replace("&gt;", ">")
                    .replace("&amp;", "&")
                    .replace("&quot;", '"')
                )
                clean_cell = re.sub(r"\s+", " ", clean_cell).strip()
                if clean_cell:
                    x_pos = c_idx * 220
                    segments.append({"x": x_pos, "right": x_pos + 180, "w": 180, "text": clean_cell})
            if segments:
                formatted_lines.append("  |  ".join(s["text"] for s in segments))
                rows_meta.append({"cy": r_idx * 36.0, "segments": segments})

    formatted_text = "\n".join(formatted_lines) if formatted_lines else (plain_text or "")
    parsed_html = parse_neis_duty_text(formatted_text, ocr_rows_meta=rows_meta if rows_meta else None)
    parsed_plain = parse_neis_duty_text(plain_text, ocr_rows_meta=None) if plain_text else []

    # 둘 다 있으면 명시적 시간(has_explicit_time)이 더 많이 추출된 쪽 선택
    html_time_cnt = sum(1 for p in parsed_html if p.get("has_explicit_time"))
    plain_time_cnt = sum(1 for p in parsed_plain if p.get("has_explicit_time"))
    if plain_time_cnt > html_time_cnt or (not parsed_html and parsed_plain):
        parsed = parsed_plain
    else:
        parsed = parsed_html

    partial_period = None
    if not parsed:
        probe = plain_text or formatted_text
        if not _is_non_duty_excluded_text(probe):
            st, ed, has_range, has_time = _extract_duty_period_from_line("  |  ".join(probe.splitlines()[:6]))
            if st and ed and has_time:
                partial_period = {
                    "start": st,
                    "end": ed,
                    "has_explicit_time": bool(has_time),
                    "has_explicit_range": bool(has_range),
                    "raw_line": probe,
                }

    return formatted_text, parsed, partial_period


def _build_merged_duty_row_meta(ocr_rows_meta: list, img_height: int) -> list:
    """
    나이스 복무(출장·연가) 행에서 기간/시간 셀이 2줄로 줄바꿈된 경우
    (예: 1줄 '2026.12.03 14:00 ~', 2줄 '2026.12.03 16:30' 또는 1줄 '2026.12.03 ~ 2026.12.03', 2줄 '14:00 ~ 16:30')
    클릭 중심(center_y) 행의 서브 라인들을 X좌표 컬럼별로 안전하게 병합합니다.
    - 단, 서로 다른 두 복무 행(예: 윗줄 연가 + 아랫줄 출장)은 절대 합치지 않도록 방어합니다.
    """
    if not ocr_rows_meta:
        return []

    center_y = (img_height / 2.0) if img_height > 0 else 50.0
    max_dist = (img_height * 0.42) if img_height > 0 else 48.0
    anchor_row = min(ocr_rows_meta, key=lambda r: abs(r.get("cy", center_y) - center_y))
    anchor_cy = anchor_row.get("cy", center_y)

    candidate_rows = [
        r for r in ocr_rows_meta
        if abs(r.get("cy", center_y) - center_y) <= max_dist
        and abs(r.get("cy", anchor_cy) - anchor_cy) <= (img_height * 0.38 if img_height > 0 else 44.0)
    ]
    if not candidate_rows:
        candidate_rows = [anchor_row]

    candidate_rows.sort(key=lambda r: r.get("cy", 0))

    # 서로 다른 행의 복무 구분 키워드가 두 줄에 각각 존재하면(예: 1줄 '연가', 2줄 '출장'), 앵커 행과 같은 쪽만 유지
    if len(candidate_rows) >= 2:
        duty_rows = []
        for r in candidate_rows:
            rtxt = " ".join(s.get("text", "") for s in r.get("segments", []))
            dt, _ = _detect_duty_type(rtxt)
            if dt:
                duty_rows.append(r)
        if len(duty_rows) >= 2:
            # 앵커에 가장 가까운 복무 행 1개만 남기고, 다른 복무 키워드를 가진 인접 행은 제외
            nearest_duty = min(duty_rows, key=lambda r: abs(r.get("cy", center_y) - center_y))
            candidate_rows = [
                r for r in candidate_rows
                if (r is nearest_duty) or (not _detect_duty_type(" ".join(s.get("text", "") for s in r.get("segments", [])))[0])
            ]

    time_range_re = re.compile(r"\d{1,2}\s*[:;시.]\s*\d{2}\s*분?\s*(?:~|-|∼|〜|～|부터)\s*\d{1,2}\s*[:;시.]\s*\d{2}")
    end_sep_re = re.compile(r"(?:~|-|∼|〜|～|부터)\s*$")
    start_sep_re = re.compile(r"^\s*(?:~|-|∼|〜|～)")

    merged_cols = []
    for r in candidate_rows:
        for seg in r.get("segments", []):
            sx = seg["x"]
            sright = seg["right"]
            stxt = seg["text"].strip()
            if not stxt:
                continue

            placed = False
            for col in merged_cols:
                overlap = min(col["right"], sright) - max(col["x"], sx)
                min_w = max(1, min(col["right"] - col["x"], sright - sx))
                if overlap >= -30 and (overlap >= min_w * 0.18 or abs(col["x"] - sx) <= 55):
                    # 둘 다 이미 완전한 시간범위를 갖고 있다면 서로 다른 행이므로 병합 금지
                    if time_range_re.search(col["text"]) and time_range_re.search(stxt):
                        continue
                    # 2줄 기간 셀('2026.12.03 14:00 ~' + '2026.12.03 16:30' 또는 날짜줄 + 시간줄)은 허용!
                    if end_sep_re.search(col["text"]) or start_sep_re.search(stxt) or not time_range_re.search(col["text"]):
                        col["text"] = col["text"] + " " + stxt
                        col["x"] = min(col["x"], sx)
                        col["right"] = max(col["right"], sright)
                        col["w"] = col["right"] - col["x"]
                        placed = True
                        break

            if not placed:
                merged_cols.append({
                    "x": sx,
                    "right": sright,
                    "w": sright - sx,
                    "text": stxt
                })

    merged_cols.sort(key=lambda c: c["x"])
    if not merged_cols:
        return []
    return [{
        "cy": center_y,
        "segments": merged_cols
    }]


def extract_single_duty_row_from_image(image_path: str) -> tuple:
    """
    캡처된 단일 행 밴드 이미지에서 클릭 중심(center_y) 행의 복무(출장·연가 등) 일정을 추출합니다.
    - 1줄 파싱에서 '시간(has_explicit_time)'이 없는 경우 바로 반환하지 않고,
      2줄 병합(_build_merged_duty_row_meta)까지 확인하여 시간 정보가 포함된 결과를 최우선 반환합니다!
    반환값: (band_text, parsed_items, partial_period, band_meta)
    """
    if not image_path or not os.path.exists(image_path):
        return "", [], None, []

    try:
        words, img_h, _ = run_windows_ocr_raw_words(image_path)
        if not words:
            return "", [], None, []

        band_text, band_meta = group_ocr_words_into_table_rows(words)
        center_y = (img_h / 2.0) if img_h > 0 else 50.0
        center_tol = (img_h * 0.30) if img_h > 0 else 30.0

        fallback_result = None

        # 1) 클릭 Y 중심 가장 가까운 단일 서브라인 검사
        merged_meta_cache = _build_merged_duty_row_meta(band_meta, img_h)
        merged_str_cache = (
            "  |  ".join(s.get("text", "") for s in merged_meta_cache[0].get("segments", []))
            if merged_meta_cache else ""
        )

        sorted_meta = sorted(band_meta, key=lambda r: abs(r.get("cy", center_y) - center_y))
        for rmeta in sorted_meta:
            if abs(rmeta.get("cy", center_y) - center_y) > center_tol:
                continue
            row_str = "  |  ".join(s.get("text", "") for s in rmeta.get("segments", []))
            cand = parse_neis_duty_text(row_str, ocr_rows_meta=[rmeta])
            if cand:
                if cand[0].get("has_explicit_time"):
                    # 세로 중앙 정렬된 기안자/신청자 컬럼이 2줄 병합 행(merged_str_cache)에 있을 수 있으므로 함께 보관
                    item0 = dict(cand[0])
                    if merged_str_cache:
                        item0["owner_check_text"] = merged_str_cache
                    return (merged_str_cache or row_str), [item0], None, (merged_meta_cache or [rmeta])
                if fallback_result is None:
                    item0 = dict(cand[0])
                    if merged_str_cache:
                        item0["owner_check_text"] = merged_str_cache
                    fallback_result = ((merged_str_cache or row_str), [item0], None, (merged_meta_cache or [rmeta]))

        # 2) 2줄로 줄바꿈된 셀(기간/시간이 2줄로 나뉜 경우 등) 병합 후 파싱
        merged_meta = merged_meta_cache
        if merged_meta:
            merged_str = merged_str_cache
            cand_merged = parse_neis_duty_text(merged_str, ocr_rows_meta=merged_meta)
            if cand_merged:
                if cand_merged[0].get("has_explicit_time"):
                    item0 = dict(cand_merged[0])
                    item0["owner_check_text"] = merged_str
                    return merged_str, [item0], None, merged_meta
                if fallback_result is None or (
                    cand_merged[0].get("has_explicit_range") and not fallback_result[1][0].get("has_explicit_range")
                ):
                    item0 = dict(cand_merged[0])
                    item0["owner_check_text"] = merged_str
                    fallback_result = (merged_str, [item0], None, merged_meta)

            # 키워드는 안 보이지만 명확한 시간 범위가 행에 있는 경우 (단, 검색필터/비복무 행은 원천 제외)
            if fallback_result is None and not _is_non_duty_excluded_text(merged_str):
                st, ed, has_range, has_time = _extract_duty_period_from_line(merged_str)
                if st and ed and has_time:
                    return merged_str, [], {
                        "start": st,
                        "end": ed,
                        "has_explicit_time": bool(has_time),
                        "has_explicit_range": bool(has_range),
                        "raw_line": merged_str,
                    }, merged_meta

        if fallback_result is not None:
            return fallback_result

        return band_text, [], None, band_meta
    finally:
        if image_path and os.path.exists(image_path):
            try:
                os.remove(image_path)
            except Exception:
                pass


def extract_duty_at_screen_point(screen_x: int, screen_y: int, pre_captured_band_path: str = "") -> dict:
    """
    마우스로 클릭한 화면 좌표 (screen_x, screen_y)에서 4세대 나이스 복무(출장·연가 등) 행 데이터를 자동 추출합니다.
    - 클릭 즉시 캡처된 행 밴드 정밀 OCR과 Windows UI Automation(DOM 텍스트 + 테이블 컬럼 헤더 X좌표)을
      병렬로 실행하여, 지연 시간 없이 정확한 신청자/결재자 구분 및 시간 추출을 동시에 보장합니다.
    - UIA 또는 OCR 어느 쪽에서라도 비복무(초과근무/기결취소/반려/검색필터/여비 등)로 판별되면 즉시 제외합니다.
    """
    band_path = pre_captured_band_path or capture_row_band_at_cursor()

    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_ocr = pool.submit(extract_single_duty_row_from_image, band_path)
        fut_uia = pool.submit(extract_uia_row_with_headers_at_point, screen_x, screen_y)
        band_text, band_parsed, partial_period, band_meta = fut_ocr.result()
        uia_text, uia_meta, header_cols = fut_uia.result()

    empty_res = {
        "raw_text": "\n".join(filter(None, [uia_text, band_text])),
        "parsed_items": [],
        "partial_period": None,
        "rows_meta": (uia_meta or []) + (band_meta or []),
        "uia_text": uia_text,
        "uia_meta": uia_meta,
        "header_cols": header_cols,
        "band_text": band_text,
    }

    # UIA DOM 또는 OCR에서 명확한 비복무/취소/반려/초과근무/검색UI가 확인되면 즉시 차단
    if (uia_text and _is_non_duty_excluded_text(uia_text)) or (band_text and _is_non_duty_excluded_text(band_text)):
        return empty_res

    uia_parsed = []
    if uia_text:
        uia_parsed = parse_neis_duty_text(uia_text, ocr_rows_meta=uia_meta)
        if not partial_period:
            st, ed, has_range, has_time = _extract_duty_period_from_line(uia_text)
            if st and ed and has_time:
                partial_period = {
                    "start": st,
                    "end": ed,
                    "has_explicit_time": bool(has_time),
                    "has_explicit_range": bool(has_range),
                    "raw_line": uia_text,
                }

    def _pack_result(raw_t, items, p_period, r_meta):
        return {
            "raw_text": raw_t,
            "parsed_items": items,
            "partial_period": p_period,
            "rows_meta": r_meta,
            "uia_text": uia_text,
            "uia_meta": uia_meta,
            "header_cols": header_cols,
            "band_text": band_text,
        }

    # 1) UIA DOM에서 명시적 시간까지 완벽히 읽은 경우 최우선 반환 (OCR 오인식 0%)
    if uia_parsed and uia_parsed[0].get("has_explicit_time"):
        item0 = dict(uia_parsed[0])
        item0["owner_check_text"] = uia_text
        return _pack_result(uia_text, [item0], None, uia_meta)

    # 2) OCR에서 명시적 시간까지 읽은 경우 반환 (단, uia_text/uia_meta/header_cols 함께 전달하여 교차 소유자 검증 수행!)
    if band_parsed and band_parsed[0].get("has_explicit_time"):
        return _pack_result(band_text, band_parsed, None, band_meta)

    combined_text = "\n".join(filter(None, [uia_text, band_text]))
    combined_meta = (uia_meta or []) + (band_meta or [])

    # 3) UIA와 OCR을 합쳤을 때 비로소 유형+시간이 완성되는 경우
    comb_parsed = parse_neis_duty_text(combined_text, ocr_rows_meta=None) if combined_text else []
    if comb_parsed and comb_parsed[0].get("has_explicit_time"):
        return _pack_result(combined_text, [comb_parsed[0]], None, combined_meta)

    # 현재까지 확보된 최선의 후보 (시간 미인식 상태)
    best_item = None
    for cand_list in (uia_parsed, band_parsed, comb_parsed):
        if cand_list:
            cand0 = cand_list[0]
            if best_item is None or (
                cand0.get("has_explicit_range") and not best_item.get("has_explicit_range")
            ):
                best_item = cand0

    # 4) 복무(출장·연가) 행임은 확인되었는데 아직 시간(has_explicit_time)을 못 찾은 경우:
    #    상세 폼/팝업의 레이블('출장기간', '복무기간', '기간', '일시' 등)에서 정확한 시간 보완 조회
    if best_item and not best_item.get("has_explicit_time") and not best_item.get("is_full_day_explicit"):
        if best_item["start"][:10] == best_item["end"][:10]:
            time.sleep(0.22)
            detail_lines = extract_uia_detail_duty_from_point(screen_x, screen_y)
            if detail_lines and not _is_non_duty_excluded_text(detail_lines):
                for dln in detail_lines.splitlines():
                    st, ed, has_range, has_time = _extract_duty_period_from_line(dln)
                    if st and ed and has_time:
                        upgraded = dict(best_item)
                        upgraded["start"] = st
                        upgraded["end"] = ed
                        upgraded["has_explicit_time"] = True
                        upgraded["has_explicit_range"] = bool(has_range)
                        upgraded["raw_line"] = f"{best_item.get('raw_line', '')} | {dln}".strip(" |")
                        return _pack_result(f"{combined_text}\n{dln}".strip(), [upgraded], None, combined_meta)

    if best_item:
        return _pack_result(combined_text, [best_item], None, combined_meta)

    return _pack_result(combined_text, [], partial_period, combined_meta)
