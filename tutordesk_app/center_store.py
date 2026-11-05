"""TD-5: allowlisted, center-bound business queries. Never accept a browser center."""
from uuid import UUID
from psycopg import sql
import psycopg
from psycopg.rows import dict_row

# Identifiers are fixed in code. User input supplies bound values, never SQL names.
RESOURCES = {
    'families': ('families',('id','parent_name','phone','email','preferred_language')),
    'students': ('students',('id','family_id','first_name','last_name','date_of_birth')),
    'classes': ('classes',('id','name','subject','level','bac_track','max_enrollment','weekday','start_time','end_time','start_date','end_date')),
    'occurrences': ('class_occurrences',('id','class_id','starts_at','ends_at','status')),
    'enrollments': ('enrollments',('id','class_id','student_id','tuition_currency','tuition_amount','status','enrolled_on','ended_on')),
    'attendance': ('attendance',('id','occurrence_id','student_id','status','recorded_at')),
    'makeups': ('makeups',('id','student_id','missed_attendance_id','makeup_occurrence_id','status')),
    'tuition-plans': ('tuition_plans',('id','enrollment_id','currency','agreed_amount','period_start','period_end')),
    'installments': ('installments',('id','tuition_plan_id','currency','amount','due_date')),
    'payments': ('payments',('id','family_id','currency','amount','channel','received_on','reference')),
    'allocations': ('payment_allocations',('id','payment_id','installment_id','currency','amount')),
}
FINANCIAL = {'tuition-plans','installments','payments','allocations'}
EDIT_FIELDS = {
    'families': {'parent_name','phone','email','preferred_language'},
    'students': {'first_name','last_name'},
    'classes': {'max_enrollment'},
}


class CenterRepository:
    def __init__(self, url, center_id):
        self.url=url
        self._center_id=UUID(str(center_id))

    @property
    def center_id(self):
        return self._center_id

    def connect(self):
        return psycopg.connect(self.url,row_factory=dict_row,connect_timeout=5)

    @staticmethod
    def identifiers(resource):
        if resource not in RESOURCES:
            raise LookupError('Unknown resource.')
        table,columns=RESOURCES[resource]
        return sql.Identifier(table),sql.SQL(', ').join(sql.Identifier(c) for c in columns)

    def list_records(self, resource, after=None, limit=100):
        table,fields=self.identifiers(resource)
        # Fetch one extra row to produce pagination without disclosing other centers.
        clause=sql.SQL(' AND id > %s') if after else sql.SQL('')
        params=[self.center_id]+([after] if after else [])+[limit+1]
        with self.connect() as conn:
            rows=conn.execute(sql.SQL('SELECT {} FROM {} WHERE center_id=%s{} ORDER BY id LIMIT %s')
                              .format(fields,table,clause),params).fetchall()
        return {'items':rows[:limit],'next_cursor':str(rows[limit-1]['id']) if len(rows)>limit else None}

    def get_record(self, resource, identity):
        table,fields=self.identifiers(resource)
        with self.connect() as conn:
            return conn.execute(sql.SQL('SELECT {} FROM {} WHERE center_id=%s AND id=%s').format(fields,table),
                                (self.center_id,identity)).fetchone()

    def update_record(self, resource, identity, values):
        if resource not in EDIT_FIELDS or not values or not set(values)<=EDIT_FIELDS[resource]:
            raise ValueError('Unsupported fields.')
        table,fields=self.identifiers(resource)
        names=sorted(values)
        assignments=sql.SQL(', ').join(sql.SQL('{}=%s').format(sql.Identifier(n)) for n in names)
        with self.connect() as conn:
            return conn.execute(sql.SQL('UPDATE {} SET {} WHERE center_id=%s AND id=%s RETURNING {}')
                .format(table,assignments,fields),[values[n] for n in names]+[self.center_id,identity]).fetchone()

    def availability(self):
        with self.connect() as conn:
            # Function AND outer filter are scoped. Works with either TD-8 result shape.
            return conn.execute('''SELECT a.center_id,a.class_id,a.occurrence_id,a.class_name,a.starts_at,
                    o.status,c.max_enrollment,c.weekday,c.start_time,c.end_time,a.confirmed_enrollments,a.confirmed_makeups,a.available_places,
                    ctr.timezone
                FROM get_occurrence_availability(%s) a
                JOIN class_occurrences o ON o.center_id=a.center_id AND o.id=a.occurrence_id
                JOIN classes c ON c.center_id=o.center_id AND c.id=o.class_id
                JOIN centers ctr ON ctr.id=a.center_id
                WHERE a.center_id=%s ORDER BY a.starts_at,a.occurrence_id''',(self.center_id,self.center_id)).fetchall()

    def enroll(self, fields):
        # The target lookup and the SQL function independently enforce the same center.
        with self.connect() as conn:
            destination=conn.execute('SELECT id FROM class_occurrences WHERE center_id=%s AND id=%s',
                                     (self.center_id,fields['occurrence_id'])).fetchone()
            if destination is None:
                raise LookupError('Not found.')
            return conn.execute('''SELECT create_student_enrollment(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) AS id''',
                (self.center_id,fields['occurrence_id'],fields['first_name'],fields['last_name'],fields['parent_name'],
                 fields['phone'],fields['email'],fields['tuition_amount'],fields['currency'],fields['language'])).fetchone()['id']

    def enrollment_receipt(self, identity):
        with self.connect() as conn:
            return conn.execute('''SELECT e.id,s.first_name,s.last_name,f.parent_name,f.phone,f.email,
                    c.name AS class_name,c.weekday,c.start_time,c.end_time,e.enrolled_on,
                    e.tuition_amount,e.tuition_currency
                FROM enrollments e
                JOIN students s ON s.center_id=e.center_id AND s.id=e.student_id
                JOIN families f ON f.center_id=s.center_id AND f.id=s.family_id
                JOIN classes c ON c.center_id=e.center_id AND c.id=e.class_id
                WHERE e.center_id=%s AND e.id=%s''',(self.center_id,identity)).fetchone()

    def billing(self):
        with self.connect() as conn:
            return conn.execute('''SELECT f.id,f.parent_name,
                coalesce(sum(CASE WHEN b.currency='USD' THEN b.remaining ELSE 0 END),0) AS usd_remaining,
                coalesce(sum(CASE WHEN b.currency='LBP' THEN b.remaining ELSE 0 END),0) AS lbp_remaining,
                coalesce(sum(CASE WHEN b.currency='USD' AND b.is_overdue THEN b.remaining ELSE 0 END),0) AS usd_overdue,
                coalesce(sum(CASE WHEN b.currency='LBP' AND b.is_overdue THEN b.remaining ELSE 0 END),0) AS lbp_overdue
                FROM families f LEFT JOIN installment_balances b
                  ON b.center_id=f.center_id AND b.family_id=f.id
                WHERE f.center_id=%s GROUP BY f.id,f.parent_name ORDER BY f.parent_name,f.id''',
                (self.center_id,)).fetchall()

    def family_billing(self, identity):
        with self.connect() as conn:
            family=conn.execute('''SELECT id,parent_name,phone,email FROM families
                WHERE center_id=%s AND id=%s''',(self.center_id,identity)).fetchone()
            if family is None:return None
            installments=conn.execute('''SELECT b.installment_id,b.currency,b.amount,b.due_date,b.allocated,b.remaining,b.is_overdue,
                    s.first_name,s.last_name,c.name AS class_name
                FROM installment_balances b
                JOIN students s ON s.center_id=b.center_id AND s.id=b.student_id
                JOIN tuition_plans tp ON tp.center_id=b.center_id AND tp.id=b.tuition_plan_id
                JOIN enrollments e ON e.center_id=tp.center_id AND e.id=tp.enrollment_id
                JOIN classes c ON c.center_id=e.center_id AND c.id=e.class_id
                WHERE b.center_id=%s AND b.family_id=%s
                ORDER BY b.due_date,s.first_name,c.name,b.installment_id''',(self.center_id,identity)).fetchall()
            return {'family':family,'installments':installments}
