"""TD-9 data operations, reusable from the team's future web framework."""
from decimal import Decimal, InvalidOperation
from uuid import UUID


class FormError(ValueError):
    def __init__(self, field, message):
        super().__init__(message)
        self.field = field


def parse_form(form):
    values = {key: str(form.get(key, '')).strip() for key in (
        'first_name', 'last_name', 'parent_name', 'phone', 'email',
        'occurrence_id', 'tuition_amount', 'currency', 'language')}
    for key, label in [('first_name','Student first name'), ('last_name','Student last name'),
                       ('parent_name','Parent name')]:
        if not values[key]:
            raise FormError(key, f'{label} is required.')
    if not values['phone'] and not values['email']:
        raise FormError('parent_contact', 'Parent contact is required: enter a phone number or email.')
    try:
        values['occurrence_id'] = UUID(values['occurrence_id'])
    except ValueError:
        raise FormError('occurrence_id', 'Choose a class session.') from None
    if values['currency'] not in ('USD','LBP'):
        raise FormError('currency','Choose USD or LBP.')
    if values['language'] not in ('en','fr','ar'):
        raise FormError('language','Choose a preferred language.')
    try:
        amount = Decimal(values['tuition_amount'])
        places = 2 if values['currency'] == 'USD' else 0
        valid = (amount.is_finite() and 0 < amount < Decimal('10000000000000000')
                 and amount == amount.quantize(Decimal(1).scaleb(-places)))
    except InvalidOperation:
        valid = False
    if not valid:
        raise FormError('tuition_amount','Agreed tuition must be positive: USD allows 2 decimals; LBP allows none.')
    values['tuition_amount'] = amount
    return values


def save_enrollment(conn, center_id, form):
    """Caller commits on success and rolls back on any error. No partial writes."""
    v = parse_form(form)
    with conn.cursor() as cur:
        cur.execute('''SELECT create_student_enrollment(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) AS id''',
                    (center_id,v['occurrence_id'],v['first_name'],v['last_name'],v['parent_name'],
                     v['phone'],v['email'],v['tuition_amount'],v['currency'],v['language']))
        return cur.fetchone()['id']


def list_sessions(conn, center_id):
    with conn.cursor() as cur:
        cur.execute('''SELECT o.id, c.name, c.weekday, c.start_time, c.end_time,
                o.starts_at, ctr.timezone, a.available_places
            FROM class_occurrences o
            JOIN classes c ON c.center_id=o.center_id AND c.id=o.class_id
            JOIN centers ctr ON ctr.id=o.center_id
            JOIN get_occurrence_availability(%s) a ON a.occurrence_id=o.id
            WHERE o.center_id=%s AND o.status='scheduled'
            ORDER BY o.starts_at, o.id''', (center_id,center_id))
        return cur.fetchall()


def get_enrollment(conn, center_id, enrollment_id):
    with conn.cursor() as cur:
        cur.execute('''SELECT e.id, s.first_name,s.last_name,f.parent_name,f.phone,f.email,
                f.preferred_language,c.name,c.weekday,c.start_time,c.end_time,
                e.enrolled_on,e.tuition_amount,e.tuition_currency
            FROM enrollments e
            JOIN students s ON s.center_id=e.center_id AND s.id=e.student_id
            JOIN families f ON f.center_id=s.center_id AND f.id=s.family_id
            JOIN classes c ON c.center_id=e.center_id AND c.id=e.class_id
            WHERE e.center_id=%s AND e.id=%s''',(center_id,enrollment_id))
        return cur.fetchone()
