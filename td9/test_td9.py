import unittest
from datetime import datetime, date, time, timezone
from decimal import Decimal
from uuid import uuid4
from service import FormError, parse_form
from demo import form_page, receipt_page


class EnrollmentTests(unittest.TestCase):
    def form(self, **changes):
        v=dict(first_name=' New ',last_name=' Student ',parent_name=' Parent ',phone='71123456',
               email='',occurrence_id=str(uuid4()),tuition_amount='100.50',currency='USD',language='en')
        v.update(changes)
        return v

    def test_valid_form_uses_exact_decimal(self):
        v=parse_form(self.form())
        self.assertEqual(v['tuition_amount'],Decimal('100.50'))
        self.assertEqual(v['first_name'],'New')

    def test_parent_contact_error_names_field(self):
        with self.assertRaises(FormError) as error:
            parse_form(self.form(phone=' ',email=''))
        self.assertEqual(error.exception.field,'parent_contact')
        self.assertIn('Parent contact',str(error.exception))

    def test_either_phone_or_email_suffices(self):
        parse_form(self.form(phone='',email='parent@example.test'))
        parse_form(self.form(email=''))

    def test_invalid_and_nonfinite_fees(self):
        for amount in ('','garbage','0','-1','10.505','NaN','Infinity','1E100'):
            with self.subTest(amount=amount), self.assertRaises(FormError) as error:
                parse_form(self.form(tuition_amount=amount))
            self.assertEqual(error.exception.field,'tuition_amount')
        with self.assertRaises(FormError):
            parse_form(self.form(currency='LBP',tuition_amount='9000.5'))
        parse_form(self.form(currency='LBP',tuition_amount='9000'))

    def test_missing_fields_and_bad_choices(self):
        for field,value in [('first_name',''),('last_name',''),('parent_name',''),
                            ('occurrence_id','not-uuid'),('currency','EUR'),('language','xx')]:
            with self.subTest(field=field), self.assertRaises(FormError) as error:
                parse_form(self.form(**{field:value}))
            self.assertEqual(error.exception.field,field)

    def test_form_preserves_values_and_escapes_html(self):
        page=form_page([], 'token', self.form(first_name='<script>'),FormError('parent_contact','Contact required'))
        self.assertIn('&lt;script&gt;',page)
        self.assertNotIn('<script>',page)
        self.assertIn('Contact required',page)
        self.assertIn('name="csrf" value="token"',page)

    def test_schedule_and_availability_in_choices(self):
        row=dict(id=uuid4(),name='Math',weekday=4,start_time=time(16),end_time=time(17),
                 starts_at=datetime(2026,11,5,14,tzinfo=timezone.utc),timezone='Asia/Beirut',available_places=1)
        page=form_page([row],'token')
        self.assertIn('Thursday 16:00–17:00',page)
        self.assertIn('1 places',page)
        row['available_places']=0
        self.assertIn(' disabled',form_page([row],'token'))

    def test_receipt_shows_linked_details(self):
        row=dict(id=uuid4(),first_name='New',last_name='Student',parent_name='Parent',phone='71123456',email=None,
                 preferred_language='en',name='Math',weekday=4,start_time=time(16),end_time=time(17),
                 enrolled_on=date(2026,11,5),tuition_amount=Decimal('100.50'),tuition_currency='USD')
        page=receipt_page(row)
        for text in ('New Student','Parent','71123456','Math','Thursday 16:00–17:00','100.50 USD'):
            self.assertIn(text,page)


if __name__=='__main__':
    unittest.main()
