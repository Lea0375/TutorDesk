"""TD-29 parent notice rules. No Flask or database needed.

- A notice is written in the family's stored language only (FR-16).
- No contact or no language: blocked, naming the missing field (EX-7.1 / TC-7.2).
- Missing template for that language: blocked, never substituted (EX-7.2 / TC-7.3).
- Status is Draft or Sent. Sent is set by staff; TutorDesk never claims delivery (L3).
"""
from decimal import Decimal
from . import notice_templates
from .family_profile import notice_problems
from .statement import CURRENCIES, format_date, format_money

KINDS = ('fee', 'lesson')
STATUSES = ('draft', 'sent')
MAX_BODY = 4000
ROLES_BY_KIND = {'fee': ('owner_manager', 'billing_staff'),
                 'lesson': ('owner_manager', 'attendance_staff')}


class NoticeBlocked(Exception):
    """Carries translation keys (with values) explaining why the notice cannot go ahead."""
    def __init__(self, reasons):
        super().__init__(reasons)
        self.reasons = reasons            # list of (key, values)


def template_for(kind, language):
    template = notice_templates.TEMPLATES.get(kind, {}).get(language)
    if not template or not template.get('body') or not template.get('line'):
        return None
    return template


def blocking_reasons(family, kind, language=None):
    """Everything that stops this notice. Checked when preparing and again when marking Sent."""
    reasons = [(key, {}) for key in notice_problems(family)]
    language = language or family.get('preferred_language')
    if language and template_for(kind, language) is None:
        reasons.append(('notice.missing_template', {'language_code': language}))
    return reasons


def fee_lines(balances, template):
    """balances: rows with currency, remaining, overdue (whole account, not one period)."""
    lines = []
    for code in CURRENCIES:
        row = next((b for b in balances if b['currency'] == code), None)
        if row is None or Decimal(str(row['remaining'])) <= 0:
            continue
        overdue = Decimal(str(row['overdue']))
        values = {'amount': format_money(row['remaining'], code), 'overdue': format_money(overdue, code)}
        lines.append((template['line_overdue'] if overdue > 0 and 'line_overdue' in template
                      else template['line']).format(**values))
    return lines


def lesson_lines(lessons, template):
    """lessons: rows with student, class_name, local_start (a datetime in the center's time zone)."""
    return [template['line'].format(student=row['student'], class_name=row['class_name'],
                                    date=format_date(row['local_start']), time=row['local_start'].strftime('%H:%M'))
            for row in lessons]


def compose(kind, family, center_name, data):
    """Returns (language, body). Raises NoticeBlocked; never falls back to another language."""
    reasons = blocking_reasons(family, kind)
    if reasons:
        raise NoticeBlocked(reasons)
    language = family['preferred_language']
    template = template_for(kind, language)
    lines = fee_lines(data, template) if kind == 'fee' else lesson_lines(data, template)
    if not lines:
        raise NoticeBlocked([('notice.nothing_owed' if kind == 'fee' else 'notice.no_lessons', {})])
    body = template['body'].format(parent=family['parent_name'], center=center_name, lines='\n'.join(lines))
    return language, body


def clean_body(raw):
    body = (raw or '').replace('\r\n', '\n').strip()
    if not body or len(body) > MAX_BODY:
        return None
    return body
