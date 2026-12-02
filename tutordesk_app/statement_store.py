"""TD-21 statement queries. Every query is bound to the signed-in center (TD-5 rule).
Balances come from TD-3's installment_balances view, so they match the billing pages."""
from uuid import UUID
import psycopg
from psycopg.rows import dict_row


class StatementStore:
    def __init__(self, url, center_id):
        self.url = url
        self._center_id = UUID(str(center_id))

    @property
    def center_id(self):
        return self._center_id

    def connect(self):
        return psycopg.connect(self.url, row_factory=dict_row, connect_timeout=5)

    def center_today(self):
        from .service_client import configured,call
        if configured('ACADEMIC'):
            return call('ACADEMIC','/v1/statements/center_today',{})
        with self.connect() as conn:
            return conn.execute('''SELECT name,timezone,(now() AT TIME ZONE timezone)::date AS today
                FROM centers WHERE id=%s''', (self.center_id,)).fetchone()

    def statement_data(self, family_id, start, end):
        """Everything one statement needs, read in one transaction so the numbers agree."""
        with self.connect() as conn:
            conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
            conn.read_only = True
            with conn.transaction():
                family = conn.execute('''SELECT id,parent_name,phone,email,preferred_language::text AS preferred_language
                    FROM families WHERE center_id=%s AND id=%s''', (self.center_id, family_id)).fetchone()
                if family is None:
                    return None
                installments = conn.execute('''SELECT b.installment_id,b.currency::text AS currency,b.amount,b.due_date,
                        b.allocated,b.remaining,b.is_overdue,i.seq_no,
                        s.first_name||' '||s.last_name AS student,c.name AS class_name
                    FROM installment_balances b
                    JOIN installments i ON i.center_id=b.center_id AND i.id=b.installment_id
                    JOIN students s ON s.center_id=b.center_id AND s.id=b.student_id
                    JOIN tuition_plans tp ON tp.center_id=i.center_id AND tp.id=i.tuition_plan_id
                    JOIN enrollments e ON e.center_id=tp.center_id AND e.id=tp.enrollment_id
                    JOIN classes c ON c.center_id=e.center_id AND c.id=e.class_id
                    WHERE b.center_id=%s AND b.family_id=%s AND b.due_date BETWEEN %s AND %s
                    ORDER BY b.due_date,b.installment_id''', (self.center_id, family_id, start, end)).fetchall()
                ids = [row['installment_id'] for row in installments]
                allocations = conn.execute('''SELECT pa.installment_id,pa.currency::text AS currency,pa.amount,
                        p.received_on,p.channel::text AS channel,p.reference
                    FROM payment_allocations pa
                    JOIN payments p ON p.center_id=pa.center_id AND p.id=pa.payment_id
                    WHERE pa.center_id=%s AND pa.installment_id=ANY(%s)
                    ORDER BY p.received_on,pa.id''', (self.center_id, ids)).fetchall() if ids else []
                earlier = conn.execute('''SELECT currency::text AS currency,sum(remaining) AS remaining,
                        sum(CASE WHEN is_overdue THEN remaining ELSE 0 END) AS overdue
                    FROM installment_balances
                    WHERE center_id=%s AND family_id=%s AND due_date<%s AND remaining>0
                    GROUP BY currency''', (self.center_id, family_id, start)).fetchall()
                return {'family': family, 'installments': installments, 'allocations': allocations,
                        'earlier': earlier}
