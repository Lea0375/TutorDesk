"""Sandro's fee statements (TD-21/TD-28) and fee notices (TD-29), with the money
figures taken from the Billing service instead of the website's own tables.

Each class keeps the exact shape of the store it replaces, so Sandro's pages,
statement builder, notice wording and translations are unchanged:
  BillingStatementStore.statement_data(...)  same rows as StatementStore
  BillingNoticeStore.fee_balances(...)        same rows as NoticeStore
Names, contacts, students and classes still come from the website's records.

Used only when BILLING_URL is configured (see statement_routes / notice_routes).
If Billing cannot answer, BillingUnavailable (an OSError) is raised: the statement
page then shows "Statement unavailable" (TC-6.4), never older figures.
"""
from datetime import date
from decimal import Decimal
from uuid import UUID

from flask import g

from .billing_client import billing_get, family_path
from .notice_store import NoticeStore
from .statement_store import StatementStore


def _day(value):
    return date.fromisoformat(str(value)[:10])


class BillingStatementStore(StatementStore):
    def statement_data(self, family_id, start, end):
        from .service_client import configured,call
        if configured('ACADEMIC'):
            profile=call('ACADEMIC','/v1/families/family_profile',{'args':[family_id]})
            family=profile['family'] if profile else None
        else:
            with self.connect() as conn:
                family = conn.execute('''SELECT id,parent_name,phone,email,preferred_language::text AS preferred_language
                    FROM families WHERE center_id=%s AND id=%s''', (self.center_id, family_id)).fetchone()
        if family is None:
            return None                      # another center's family, or none: Not found
        data = billing_get(g.staff, family_path(family_id, 'statement'),
                           {'from': start.isoformat(), 'to': end.isoformat()})
        rows = data.get('installments', [])
        students, classes = self._names({r['student_id'] for r in rows}, {r['enrollment_id'] for r in rows})
        installments = [dict(installment_id=r['installment_id'], currency=r['currency'],
                             amount=Decimal(r['amount']), due_date=_day(r['due_date']),
                             allocated=Decimal(r['allocated']), remaining=Decimal(r['remaining']),
                             is_overdue=bool(r['is_overdue']), seq_no=r['seq_no'],
                             student=students.get(str(r['student_id']), '—'),
                             class_name=classes.get(str(r['enrollment_id']), '—'))
                        for r in rows]
        allocations = [dict(installment_id=a['installment_id'], currency=a['currency'], amount=Decimal(a['amount']),
                            received_on=_day(a['received_on']), channel=a['channel'], reference=a.get('reference'))
                       for a in data.get('allocations', [])]
        earlier = [dict(currency=e['currency'], remaining=Decimal(e['remaining']), overdue=Decimal(e['overdue']))
                   for e in data.get('earlier', [])]
        return {'family': family, 'installments': installments, 'allocations': allocations, 'earlier': earlier}

    def _names(self, student_ids, enrollment_ids):
        from .service_client import configured,call
        if configured('ACADEMIC'):
            return call('ACADEMIC','/v1/directory/names',{'args':[student_ids,enrollment_ids]})
        if not student_ids and not enrollment_ids:
            return {}, {}
        with self.connect() as conn:
            students = conn.execute('''SELECT id, first_name||' '||last_name AS name FROM students
                WHERE center_id=%s AND id=ANY(%s)''', (self.center_id, [UUID(str(i)) for i in student_ids])).fetchall()
            classes = conn.execute('''SELECT e.id, c.name FROM enrollments e
                JOIN classes c ON c.center_id=e.center_id AND c.id=e.class_id
                WHERE e.center_id=%s AND e.id=ANY(%s)''', (self.center_id, [UUID(str(i)) for i in enrollment_ids])).fetchall()
        return ({str(r['id']): r['name'] for r in students}, {str(r['id']): r['name'] for r in classes})


class BillingNoticeStore(NoticeStore):
    def fee_balances(self, family_id):
        data = billing_get(g.staff, family_path(family_id, 'balance'))
        return [dict(currency=code, remaining=Decimal(v['outstanding']), overdue=Decimal(v['overdue']))
                for code, v in sorted(data.get('currencies', {}).items()) if Decimal(v['outstanding']) > 0]
