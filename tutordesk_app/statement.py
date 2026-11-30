"""TD-21 fee statement rules (FR-13, EX-6.2, A2). No Flask or database needed.

A statement covers the installments due in a chosen period: each installment with
the payments allocated to it and what remains, plus subtotals per currency.
USD and LBP are always totaled separately; nothing is ever converted (A2).
"""
from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal

CURRENCIES = ('USD', 'LBP')                  # display order
DECIMALS = {'USD': 2, 'LBP': 0}              # TD-3 money_scale_ok
MAX_PERIOD_DAYS = 366


def format_money(amount, currency):
    """'USD 1,234.50' / 'LBP 1,000,000'. Western digits in every language (TN-5)."""
    places = DECIMALS[currency]
    value = Decimal(str(amount)).quantize(Decimal(1).scaleb(-places))
    return f'{currency} {value:,.{places}f}'


def isolate(text):
    """Unicode first-strong isolate: keeps a number or date intact inside Arabic text."""
    return '\u2068' + str(text) + '\u2069'


def format_date(value):
    return value.strftime('%d/%m/%Y')


def default_period(today):
    """First day of last month to last day of next month: shows what was just due and what comes next."""
    first_this = today.replace(day=1)
    start = (first_this - timedelta(days=1)).replace(day=1)
    year, month = (today.year + (today.month == 12), today.month % 12 + 1)
    return start, date(year, month, monthrange(year, month)[1])


def parse_period(raw_start, raw_end, today):
    """Returns (start, end, valid). Invalid or missing input falls back to the default period."""
    if not raw_start and not raw_end:
        return (*default_period(today), True)
    try:
        start, end = date.fromisoformat(raw_start or ''), date.fromisoformat(raw_end or '')
    except ValueError:
        return (*default_period(today), False)
    if end < start or (end - start).days > MAX_PERIOD_DAYS:
        return (*default_period(today), False)
    return start, end, True


def build_statement(installments, allocations, earlier_unpaid):
    """
    installments: rows with installment_id, student, class_name, seq_no, currency, amount,
                  due_date, allocated, remaining, is_overdue (installments due in the period).
    allocations:  rows with installment_id, currency, amount, received_on, channel, reference.
    earlier_unpaid: rows with currency, remaining, overdue (installments due before the period).
    """
    by_installment = {}
    for row in allocations:
        by_installment.setdefault(row['installment_id'], []).append(dict(row))
    lines = []
    totals = {}
    for row in sorted(installments, key=lambda r: (r['due_date'], r['currency'], r['student'], r['seq_no'])):
        line = dict(row)
        line['payments'] = sorted(by_installment.get(row['installment_id'], []), key=lambda p: p['received_on'])
        if sum((Decimal(str(p['amount'])) for p in line['payments']), Decimal(0)) != Decimal(str(row['allocated'])):
            raise ValueError('Allocated payments do not match the installment balance.')
        lines.append(line)
        bucket = totals.setdefault(row['currency'], _empty())
        bucket['billed'] += Decimal(str(row['amount']))
        bucket['paid'] += Decimal(str(row['allocated']))
        bucket['remaining'] += Decimal(str(row['remaining']))
        if row['is_overdue']:
            bucket['overdue'] += Decimal(str(row['remaining']))
    for row in earlier_unpaid:
        bucket = totals.setdefault(row['currency'], _empty())
        bucket['earlier'] += Decimal(str(row['remaining']))
        bucket['overdue'] += Decimal(str(row['overdue']))
    for bucket in totals.values():
        bucket['total_due'] = bucket['remaining'] + bucket['earlier']
    subtotals = [dict(currency=code, **totals[code]) for code in CURRENCIES if code in totals]
    return {'lines': lines, 'subtotals': subtotals,
            'nothing_due': all(s['total_due'] == 0 for s in subtotals)}


def _empty():
    zero = Decimal(0)
    return {'billed': zero, 'paid': zero, 'remaining': zero, 'earlier': zero, 'overdue': zero}
