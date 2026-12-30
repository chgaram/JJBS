from datetime import datetime

STYLE_SHEET = """
/* Global Styling for Light Theme */
QWidget {
    color: #0F172A;
    font-family: 'Malgun Gothic', 'Segoe UI', 'Outfit', 'Inter', sans-serif;
    font-size: 12px;
}

/* Glassmorphic Main Widget Container */
#MainWidget {
    background-color: rgba(255, 255, 255, 0.94);
    border: 1px solid rgba(15, 23, 42, 0.16);
    border-radius: 16px;
}

/* Dialog Containers */
#RoleDialog, #SettingsDialog, #ExtractDialog {
    background-color: rgb(248, 250, 252);
    border: 1px solid rgba(0, 0, 0, 0.18);
    border-radius: 16px;
}

#ScheduleDialog, #ScheduleManagerDialog {
    background-color: rgba(255, 255, 255, 0.92);
    border: 1px solid rgba(0, 0, 0, 0.15);
    border-radius: 16px;
}

/* Drag Handle / Title bar */
#TitleBar {
    background-color: rgba(15, 23, 42, 0.04);
    border-top-left-radius: 15px;
    border-top-right-radius: 15px;
    border-bottom: 1px solid rgba(0, 0, 0, 0.08);
}

#TitleLabel {
    font-weight: bold;
    font-size: 12px;
    color: #334155;
}

/* Headings */
QLabel#HeaderLabel {
    font-size: 16px;
    font-weight: bold;
    color: #0F172A;
    margin-bottom: 4px;
}

QLabel#SectionLabel {
    font-size: 11px;
    font-weight: bold;
    color: #475569;
}

/* Status Cards & List Items */
QFrame#PeerRow {
    background-color: rgba(0, 0, 0, 0.025);
    border: 1px solid rgba(0, 0, 0, 0.06);
    border-radius: 8px;
}

QFrame#PeerRow:hover {
    background-color: rgba(0, 0, 0, 0.05);
    border: 1px solid rgba(0, 0, 0, 0.1);
}

/* Input Fields */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QTextEdit, QDateTimeEdit {
    background-color: #FFFFFF;
    border: 1px solid rgba(0, 0, 0, 0.15);
    border-radius: 7px;
    padding: 5px 10px;
    color: #0F172A;
}

QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QTextEdit:focus, QDateTimeEdit:focus {
    border: 1px solid #3B82F6;
    background-color: #FFFFFF;
}

QComboBox::drop-down, QDateTimeEdit::drop-down {
    border: none;
    width: 18px;
}

QComboBox QAbstractItemView {
    background-color: #FFFFFF;
    border: 1px solid rgba(0, 0, 0, 0.15);
    selection-background-color: #3B82F6;
    selection-color: #FFFFFF;
    color: #0F172A;
}

/* Buttons */
QPushButton {
    background-color: rgba(0, 0, 0, 0.05);
    border: 1px solid rgba(0, 0, 0, 0.08);
    border-radius: 7px;
    padding: 6px 12px;
    font-weight: 600;
    color: #0F172A;
}

QPushButton:hover {
    background-color: rgba(0, 0, 0, 0.1);
    border: 1px solid rgba(0, 0, 0, 0.15);
}

QPushButton:pressed {
    background-color: rgba(0, 0, 0, 0.15);
}

/* Action / Control Buttons */
QPushButton#PrimaryBtn {
    background-color: #3B82F6;
    border: 1px solid #2563EB;
    color: #FFFFFF;
}

QPushButton#PrimaryBtn:hover {
    background-color: #2563EB;
}

QPushButton#SuccessBtn {
    background-color: #16A34A;
    border: 1px solid #15803D;
    color: #FFFFFF;
}

QPushButton#SuccessBtn:hover {
    background-color: #15803D;
}

QPushButton#DangerBtn {
    background-color: #EF4444;
    border: 1px solid #DC2626;
    color: #FFFFFF;
}

QPushButton#DangerBtn:hover {
    background-color: #DC2626;
}

/* Progress Bar */
QProgressBar {
    border: 1px solid rgba(0, 0, 0, 0.1);
    border-radius: 6px;
    background-color: #F1F5F9;
    text-align: center;
    font-size: 10px;
    font-weight: bold;
    color: #0F172A;
    height: 16px;
}

QProgressBar::chunk {
    background-color: #3B82F6;
    border-radius: 5px;
}

/* Table Widget */
QTableWidget {
    background-color: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 8px;
    gridline-color: #F1F5F9;
    font-size: 11px;
    color: #0F172A;
}

QHeaderView::section {
    background-color: #F8FAFC;
    color: #475569;
    font-weight: bold;
    font-size: 11px;
    border: none;
    border-bottom: 1px solid #E2E8F0;
    padding: 4px 6px;
}

/* Sleek opacity slider */
QSlider::groove:horizontal {
    border: 1px solid rgba(0,0,0,0.08);
    height: 4px;
    background: rgba(0,0,0,0.1);
    border-radius: 2px;
}
QSlider::sub-page:horizontal {
    background: #3B82F6;
    border-radius: 2px;
}
QSlider::handle:horizontal {
    background: #FFFFFF;
    border: 1px solid rgba(0,0,0,0.25);
    width: 12px;
    height: 12px;
    margin-top: -4px;
    border-radius: 6px;
}
QSlider::handle:horizontal:hover {
    background: #3B82F6;
}

/* Custom Scrollbars */
QScrollBar:vertical {
    border: none;
    background: transparent;
    width: 6px;
    margin: 0px 0px 0px 0px;
}
QScrollBar::handle:vertical {
    background: rgba(0, 0, 0, 0.15);
    min-height: 20px;
    border-radius: 3px;
}
QScrollBar::handle:vertical:hover {
    background: rgba(0, 0, 0, 0.3);
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    border: none;
    background: none;
}
"""

STATUS_COLORS = {
    "present": "#22C55E",
    "busy": "#EAB308",
    "trip": "#3B82F6",
    "absent": "#EF4444",
    "leave": "#D946EF"
}

STATUS_LABELS = {
    "present": "재석",
    "busy": "업무중",
    "trip": "출장",
    "absent": "부재",
    "leave": "연가"
}

DRAFT_COLORS = {
    "none": "rgba(0, 0, 0, 0.05)",
    "submitted": "#EF4444",
    "reviewed": "#EAB308",
    "approved": "#22C55E"
}

DRAFT_LABELS = {
    "none": "기안 없음",
    "submitted": "기안상신",
    "reviewed": "검토완료",
    "approved": "결재완료"
}


def get_active_schedule_text(schedules: list) -> str:
    try:
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
        for s in schedules or []:
            if isinstance(s, dict):
                st = s.get("start", "")
                ed = s.get("end", "")
                if st <= now_str < ed:
                    st_short = st.split(" ")[1] if " " in st else st[5:]
                    ed_short = ed.split(" ")[1] if " " in ed else ed[5:]
                    return f"⏰ {st[5:]} ~ {ed[5:]}"
    except Exception:
        pass
    return ""
