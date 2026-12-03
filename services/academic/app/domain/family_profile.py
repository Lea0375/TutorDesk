"""TD-13 family profile rules (FR-15, EX-7.1, A4). No database or Flask needed.

- A family keeps a parent name, contact (phone and/or email) and a preferred
  language of Arabic, French or English.
- The preferred language may be left unset; it is never chosen silently (A4).
- A profile without a preferred language, or without any contact, is
  "incomplete for notices": notices can be drafted but not reviewed or sent.
"""
import re

LANGUAGES = ('ar', 'fr', 'en')                 # TD-3 language_code enum
PHONE = re.compile(r'^[0-9+\-() ]{1,32}$')
EMAIL = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')


class ProfileError(ValueError):
    """Carries a translation key so the message is shown in the interface language."""
    def __init__(self, field, message_key):
        super().__init__(message_key)
        self.field = field
        self.message_key = message_key


def notice_problems(family):
    """Translation keys explaining why notices are blocked; empty list = ready."""
    problems = []
    if family.get('preferred_language') not in LANGUAGES:
        problems.append('family.reason.language')
    if not (family.get('phone') or '').strip() and not (family.get('email') or '').strip():
        problems.append('family.reason.contact')
    return problems


def is_notice_ready(family):
    return not notice_problems(family)


def parse_profile_form(form):
    """Validate the edit form. Returns values ready for the database or raises ProfileError."""
    values = {key: str(form.get(key, '')).strip() for key in
              ('parent_name', 'phone', 'email', 'preferred_language')}
    if not values['parent_name'] or len(values['parent_name']) > 200:
        raise ProfileError('parent_name', 'error.parent_name_required')
    if values['phone']:
        digits = sum(ch.isdigit() for ch in values['phone'])
        if not PHONE.fullmatch(values['phone']) or digits < 6:
            raise ProfileError('phone', 'error.phone_invalid')
    if values['email'] and (len(values['email']) > 254 or not EMAIL.fullmatch(values['email'])):
        raise ProfileError('email', 'error.email_invalid')
    if not values['phone'] and not values['email']:
        raise ProfileError('phone', 'error.contact_required')
    if values['preferred_language'] == '':
        values['preferred_language'] = None   # "Not set": stored as NULL, flagged incomplete
    elif values['preferred_language'] not in LANGUAGES:
        raise ProfileError('preferred_language', 'error.language_invalid')
    values['phone'] = values['phone'] or None
    values['email'] = values['email'] or None
    return values
