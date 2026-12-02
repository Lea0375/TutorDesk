"""Sandro's notice pages (TD-29) with the notice log kept by the Documents service.

DocumentsNoticeStore keeps the exact shape of NoticeStore, so notice_routes, the
templates, the wording rules and the translations are unchanged. What moves:
  notices / notice / create_draft / mark_sent   -> the Documents service (it owns the log)
What stays in the website for now:
  family, upcoming_lessons                       -> the website's records (Academic data)
  fee_balances                                   -> the Billing service, when BILLING_URL is set
"""
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import g

from .billing_client import BillingNotFound, billing_configured
from .billing_stores import BillingNoticeStore
from .documents_client import documents_get, documents_post
from .notice_store import NoticeStore

CENTER_TIME = ZoneInfo('Asia/Beirut')       # A3: dates are shown in the center's time zone


def _notice(row):
    """Documents' JSON -> the row shape the templates already use (dates as datetimes)."""
    row = dict(row)
    for key in ('created_at', 'sent_at'):
        if row.get(key):
            row[key] = datetime.fromisoformat(row[key]).astimezone(CENTER_TIME)
    return row


class _DocumentsNotices:
    def notices(self, family_id):
        return [_notice(n) for n in documents_get(g.staff, f'/families/{family_id}/notices')['notices']]

    def notice(self, family_id, notice_id):
        try:
            return _notice(documents_get(g.staff, f'/families/{family_id}/notices/{notice_id}'))
        except BillingNotFound:
            return None

    def create_draft(self, family, kind, language, body, staff_id):
        # Recipient is copied from the saved family profile, never from the form (as before).
        saved = documents_post(g.staff, f"/families/{family['id']}/notices", {
            'kind': kind, 'language': language, 'body': body, 'recipient_name': family['parent_name'],
            'recipient_phone': family['phone'] or None, 'recipient_email': family['email'] or None})
        return saved['id']

    def mark_sent(self, family_id, notice_id, staff_id):
        try:
            return documents_post(g.staff, f'/families/{family_id}/notices/{notice_id}/sent')['result']
        except BillingNotFound:
            return None


class DocumentsNoticeStore(_DocumentsNotices, NoticeStore):
    """Notice log in Documents; fee figures from the website's own tables."""


class DocumentsBillingNoticeStore(_DocumentsNotices, BillingNoticeStore):
    """Notice log in Documents; fee figures from the Billing service."""


def documents_notice_store(url, center_id):
    store = DocumentsBillingNoticeStore if billing_configured() else DocumentsNoticeStore
    return store(url, center_id)
