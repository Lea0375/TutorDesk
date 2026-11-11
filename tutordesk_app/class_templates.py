"""TD-7: Lebanese Baccalaureate track and exam-period templates (FR-2, F3, UC-2 step 1).

A template is a starting point, not a class: it pre-fills the Bac track, level,
exam period and a suggested name. Maya still enters the schedule and capacity
herself (UC-2 step 2), and create_class() in the database checks everything.

The four track codes are exactly the TD-3 `bac_track` enum values;
tests/test_class_postgres.py fails if the two ever drift apart.
"""
from .i18n import translate

# Order shown on screen. Codes = TD-3 bac_track enum.
TRACKS = ('general_sciences', 'life_sciences', 'sociology_economics', 'literature_humanities')

# Exam-period settings offered by every template. The stored value is the code;
# screens show the translated label. Proposed list: Product Owner confirms (TD-2).
EXAM_PERIODS = ('first_session', 'second_session')

DEFAULT_LEVEL = 'Grade 12'
DEFAULT_EXAM_PERIOD = 'first_session'

TRACK_LABEL_KEYS = {
    'general_sciences': 'track.general_sciences',
    'life_sciences': 'track.life_sciences',
    'sociology_economics': 'track.sociology_economics',
    'literature_humanities': 'track.literature_humanities',
}
EXAM_LABEL_KEYS = {
    'first_session': 'exam.first_session',
    'second_session': 'exam.second_session',
}


def track_label(code):
    key = TRACK_LABEL_KEYS.get(code)
    return translate(key) if key else (code or '')


def exam_label(value):
    """Translated label for a known exam-period code; older free-text values are shown as typed."""
    key = EXAM_LABEL_KEYS.get(value)
    return translate(key) if key else (value or '')


def template_values(track):
    """Form values a template pre-fills. Unknown code -> None (blank class)."""
    if track not in TRACKS:
        return None
    return {
        'name': translate('class.template_name', track=track_label(track)),
        'level': DEFAULT_LEVEL,
        'bac_track': track,
        'exam_period': DEFAULT_EXAM_PERIOD,
    }

# Weekday 0 = Sunday, as in the TD-3 classes table.
DAY_KEYS = ('day.sunday', 'day.monday', 'day.tuesday', 'day.wednesday',
            'day.thursday', 'day.friday', 'day.saturday')


def day_label(weekday):
    try:
        return translate(DAY_KEYS[int(weekday)])
    except (TypeError, ValueError, IndexError):
        return ''
