
UPDATE families SET parent_name='Nadine Saad' WHERE parent_name='Demo Test Family' AND email='demo.parent@tutordesk.test';
UPDATE families SET email='nadine.saad@tutordesk.test' WHERE email='demo.parent@tutordesk.test';
UPDATE students SET first_name='Lina',last_name='Saad' WHERE first_name='Demo' AND last_name='Student';
UPDATE classes SET name=coalesce(nullif(btrim(regexp_replace(name,'^Demo[[:space:]]*[-:·]?[[:space:]]*','','i')),''),'New class') WHERE name ~* '^Demo([[:space:]]|[-:·]|$)';

UPDATE center_settings SET name=replace(name,' · Reference Demo','') WHERE name LIKE '% · Reference Demo';
