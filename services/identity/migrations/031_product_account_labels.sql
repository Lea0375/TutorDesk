
UPDATE staff s SET full_name=CASE c.login_name WHEN 'demo.attendance' THEN 'Rana Saliba' ELSE 'Karim Mansour' END
FROM staff_credentials c WHERE c.staff_id=s.id AND c.center_id=s.center_id
AND ((c.login_name='demo.attendance' AND s.full_name='Demo Attendance Staff') OR (c.login_name='demo.billing' AND s.full_name='Demo Billing Staff'));
UPDATE staff s SET email='attendance.staff@tutordesk.test' WHERE s.email='demo.attendance@tutordesk.test' AND NOT EXISTS(SELECT 1 FROM staff other WHERE other.center_id=s.center_id AND other.email='attendance.staff@tutordesk.test');
UPDATE staff s SET email='billing.staff@tutordesk.test' WHERE s.email='demo.billing@tutordesk.test' AND NOT EXISTS(SELECT 1 FROM staff other WHERE other.center_id=s.center_id AND other.email='billing.staff@tutordesk.test');
UPDATE staff_credentials c SET login_name='attendance.staff' WHERE login_name='demo.attendance' AND NOT EXISTS(SELECT 1 FROM staff_credentials WHERE login_name='attendance.staff');
UPDATE staff_credentials c SET login_name='billing.staff' WHERE login_name='demo.billing' AND NOT EXISTS(SELECT 1 FROM staff_credentials WHERE login_name='billing.staff');
UPDATE family_accounts SET login_name='family.portal' WHERE login_name='demo.parent' AND NOT EXISTS(SELECT 1 FROM family_accounts WHERE login_name='family.portal');
UPDATE centers SET name=replace(name,' · Reference Demo','') WHERE name LIKE '% · Reference Demo';

UPDATE family_directory SET parent_name='Nadine Saad' WHERE parent_name='Demo Test Family';
