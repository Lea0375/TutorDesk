"""TD-9 data operations, reusable from the team's future web framework."""
from decimal import Decimal, InvalidOperation
from uuid import UUID, uuid4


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
    try:
        values['submission_id'] = UUID(str(form['submission_id'])) if form.get('submission_id') else uuid4()
    except ValueError:
        raise FormError('submission_id', 'Invalid submission ID. Reopen the form.') from None
    return values

