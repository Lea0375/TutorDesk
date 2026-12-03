"""Owner-only lifecycle operations. All identifiers and fields are allowlisted."""
from datetime import date, time
from uuid import UUID, uuid4
import psycopg
from ..database import connect
from psycopg import sql
from psycopg.rows import dict_row

TABLES = {'classes':'name','families':'parent_name','students':'first_name'}

class ManagementStore:
    def __init__(self,url,center_id):self.url,self.center_id=url,UUID(str(center_id))
    def connect(self):return connect(self.url,row_factory=dict_row,connect_timeout=5)
    @staticmethod
    def student_fields(values):
        first,last=str(values.get('first_name','')).strip(),str(values.get('last_name','')).strip()
        if not first or not last or max(len(first),len(last))>200:raise ValueError('First and last name are required (maximum 200 characters).')
        born=str(values.get('date_of_birth','')).strip()
        try:born=date.fromisoformat(born) if born else None
        except ValueError:raise ValueError('Enter a valid date of birth.') from None
        if born and born>date.today():raise ValueError('Date of birth cannot be in the future.')
        return first,last,born

    def create_family(self,identity,values):
        from .family_profile import parse_profile_form
        values=parse_profile_form(values)
        identity=UUID(str(identity))
        with self.connect() as conn:
            conn.execute('''INSERT INTO families(id,center_id,parent_name,phone,email,preferred_language)
                VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(id) DO NOTHING''',
                (identity,self.center_id,values['parent_name'],values['phone'],values['email'],values['preferred_language']))
            row=conn.execute('SELECT * FROM families WHERE center_id=%s AND id=%s',(self.center_id,identity)).fetchone()
            if not row or row['archived_at'] or any(row[k]!=v for k,v in values.items()):
                raise ValueError('This submission was already used. Open Add family again for a new record.')
        return identity

    def create_student(self,family,identity,values):
        first,last,born=self.student_fields(values)
        family,identity=UUID(str(family)),UUID(str(identity))
        with self.connect() as conn:
            if not conn.execute('SELECT id FROM families WHERE center_id=%s AND id=%s AND archived_at IS NULL FOR SHARE',(self.center_id,family)).fetchone():
                raise ValueError('Choose an active family in this center before adding a child.')
            conn.execute('''INSERT INTO students(id,center_id,family_id,first_name,last_name,date_of_birth)
                VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(id) DO NOTHING''',(identity,self.center_id,family,first,last,born))
            row=conn.execute('SELECT * FROM students WHERE center_id=%s AND id=%s',(self.center_id,identity)).fetchone()
            if not row or row['archived_at'] or (row['family_id'],row['first_name'],row['last_name'],row['date_of_birth'])!=(family,first,last,born):
                raise ValueError('This submission was already used. Open Add child again for a new record.')
        return identity

    def enroll_existing(self,student,values):
        from .enrollment_inputs import parse_form
        student=UUID(str(student))
        submission=UUID(str(values.get('submission_id','')))
        with self.connect() as conn:
            conn.execute("SELECT td17_lock_submission(%s,'enrollment',%s)",(self.center_id,submission))
            saved=conn.execute('SELECT id,student_id FROM enrollments WHERE center_id=%s AND submission_id=%s',(self.center_id,submission)).fetchone()
            if saved:
                if saved['student_id']!=student:raise ValueError('This submission belongs to another student. Reopen the form.')
                return saved['id']
            child=conn.execute('''SELECT s.first_name,s.last_name,f.parent_name,f.phone,f.email
                FROM students s JOIN families f ON f.center_id=s.center_id AND f.id=s.family_id
                WHERE s.center_id=%s AND s.id=%s AND s.archived_at IS NULL AND f.archived_at IS NULL''',(self.center_id,student)).fetchone()
            if not child:raise ValueError('Restore the student and family before enrolling.')
            fields=parse_form(dict(values,**child))
            lesson=conn.execute('''SELECT o.class_id,(o.starts_at AT TIME ZONE ct.timezone)::date AS day
                FROM class_occurrences o JOIN classes c ON c.center_id=o.center_id AND c.id=o.class_id
                JOIN center_settings ct ON ct.id=o.center_id WHERE o.center_id=%s AND o.id=%s
                AND o.status='scheduled' AND o.starts_at>=now() AND c.archived_at IS NULL FOR UPDATE OF c''',
                (self.center_id,fields['occurrence_id'])).fetchone()
            if not lesson:raise ValueError('Choose an upcoming scheduled lesson in this center.')
            # The same TD-10 triggers serialize and validate the last available place.
            return conn.execute('''INSERT INTO enrollments(center_id,submission_id,class_id,student_id,
                tuition_currency,tuition_amount,enrolled_on) VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id''',
                (self.center_id,submission,lesson['class_id'],student,fields['currency'],fields['tuition_amount'],lesson['day'])).fetchone()['id']

    def records(self,kind,archived=False,query='',page=1):
        if kind not in TABLES or not isinstance(page,int) or page<1 or len(query)>200:raise ValueError('Invalid record search.')
        with self.connect() as conn:
            return conn.execute(sql.SQL('SELECT * FROM {} WHERE center_id=%s AND (archived_at IS NOT NULL)=%s AND {} ILIKE %s ORDER BY {},id LIMIT 21 OFFSET %s')
                .format(sql.Identifier(kind),sql.Identifier(TABLES[kind]),sql.Identifier(TABLES[kind])),(self.center_id,archived,'%'+query+'%',(page-1)*20)).fetchall()
    def record(self,kind,identity):
        if kind not in TABLES:raise ValueError('Unknown record type.')
        with self.connect() as conn:
            return conn.execute(sql.SQL('SELECT * FROM {} WHERE center_id=%s AND id=%s').format(sql.Identifier(kind)),(self.center_id,identity)).fetchone()
    def lifecycle(self,kind,identity,action):
        if kind not in TABLES or action not in ('archive','restore','delete'):raise ValueError('Invalid action.')
        with self.connect() as conn:
            row=conn.execute(sql.SQL('SELECT * FROM {} WHERE center_id=%s AND id=%s FOR UPDATE').format(sql.Identifier(kind)),(self.center_id,identity)).fetchone()
            if not row:raise LookupError
            if action=='delete':
                # FK constraints provide the final concurrency-safe guard. Occurrences
                # generated for an unused class may be removed, never actual history.
                if kind=='classes':
                    if conn.execute("SELECT 1 FROM enrollments WHERE center_id=%s AND class_id=%s LIMIT 1",(self.center_id,identity)).fetchone():raise ValueError('This class has enrollment history. Archive it instead.')
                    if conn.execute("SELECT 1 FROM class_occurrences o WHERE o.center_id=%s AND o.class_id=%s AND (o.status<>'scheduled' OR EXISTS(SELECT 1 FROM attendance a WHERE a.center_id=o.center_id AND a.occurrence_id=o.id) OR EXISTS(SELECT 1 FROM makeups m WHERE m.center_id=o.center_id AND m.makeup_occurrence_id=o.id)) LIMIT 1",(self.center_id,identity)).fetchone():raise ValueError('This class has lesson history. Archive it instead.')
                    conn.execute('DELETE FROM class_occurrences WHERE center_id=%s AND class_id=%s',(self.center_id,identity))
                # Family/student FK references must never be cascaded away.
                conn.execute(sql.SQL('DELETE FROM {} WHERE center_id=%s AND id=%s').format(sql.Identifier(kind)),(self.center_id,identity))
            else:
                if action=='archive':
                    if kind=='classes':
                        active=conn.execute("SELECT 1 FROM enrollments WHERE center_id=%s AND class_id=%s AND status='confirmed' LIMIT 1",(self.center_id,identity)).fetchone()
                    elif kind=='students':
                        active=conn.execute("SELECT 1 FROM enrollments WHERE center_id=%s AND student_id=%s AND status='confirmed' LIMIT 1",(self.center_id,identity)).fetchone()
                    else:
                        active=conn.execute("SELECT 1 FROM enrollments e JOIN students s ON s.center_id=e.center_id AND s.id=e.student_id WHERE e.center_id=%s AND s.family_id=%s AND e.status='confirmed' LIMIT 1",(self.center_id,identity)).fetchone()
                    if active:raise ValueError('End active enrollments before archiving. Attendance and billing history will be retained.')
                if action=='archive':
                    if kind=='classes':
                        booked=conn.execute("SELECT 1 FROM makeups m JOIN class_occurrences o ON o.center_id=m.center_id AND o.id=m.makeup_occurrence_id WHERE m.center_id=%s AND o.class_id=%s AND m.status='booked' LIMIT 1",(self.center_id,identity)).fetchone()
                    else:
                        clause='s.id' if kind=='students' else 's.family_id'
                        booked=conn.execute(sql.SQL("SELECT 1 FROM makeups m JOIN students s ON s.center_id=m.center_id AND s.id=m.student_id WHERE m.center_id=%s AND {}=%s AND m.status='booked' LIMIT 1").format(sql.SQL(clause)),(self.center_id,identity)).fetchone()
                    if booked:raise ValueError('Cancel booked makeup lessons before archiving.')
                value=None if action=='restore' else 'now' 
                conn.execute(sql.SQL('UPDATE {} SET archived_at={} WHERE center_id=%s AND id=%s').format(sql.Identifier(kind),sql.SQL('NULL' if value is None else 'now()')),(self.center_id,identity))
    def save_student(self,identity,values):
        first,last=values.get('first_name','').strip(),values.get('last_name','').strip()
        if not first or not last or max(len(first),len(last))>200:raise ValueError('First and last name are required (maximum 200 characters).')
        born=values.get('date_of_birth','').strip()
        try:born=date.fromisoformat(born) if born else None
        except ValueError:raise ValueError('Enter a valid date of birth.') from None
        if born and born>date.today():raise ValueError('Date of birth cannot be in the future.')
        with self.connect() as conn:
            if not conn.execute('UPDATE students SET first_name=%s,last_name=%s,date_of_birth=%s WHERE center_id=%s AND id=%s RETURNING id',(first,last,born,self.center_id,identity)).fetchone():raise LookupError
    def save_class(self,identity,values):
        from .class_store import FORM_FIELDS, ClassStore
        fields={key:str(values.get(key,'')).strip() for key in FORM_FIELDS}
        try:
            cap=int(fields['max_enrollment']);day=int(fields['weekday'])
            start,end=time.fromisoformat(fields['start_time']),time.fromisoformat(fields['end_time'])
            first=date.fromisoformat(fields['start_date']);last=date.fromisoformat(fields['end_date']) if fields['end_date'] else None
        except (ValueError,TypeError):raise ValueError('Enter valid capacity, day, dates and times.') from None
        if not fields['name'] or len(fields['name'])>200 or any(len(fields[k])>120 for k in ('subject','level','exam_period')):raise ValueError('Check class name, subject and level.')
        if not 1<=cap<=10000 or day not in range(7) or end<=start or (last and last<first):raise ValueError('Check capacity and schedule. End must be after start.')
        if fields['bac_track'] not in ('','general_sciences','life_sciences','sociology_economics','literature_humanities'):raise ValueError('Choose a valid Bac track.')
        with self.connect() as conn:
            row=conn.execute('SELECT * FROM classes WHERE center_id=%s AND id=%s FOR UPDATE',(self.center_id,identity)).fetchone()
            if not row:raise LookupError
            schedule=(day,start,end,first,last)
            changed=schedule!=tuple(row[k] for k in ('weekday','start_time','end_time','start_date','end_date'))
            classification=(fields['subject'] or None,fields['level'] or None,fields['bac_track'] or None)
            if classification!=tuple(str(row[k]) if row[k] is not None else None for k in ('subject','level','bac_track')):
                linked=conn.execute("""SELECT 1 FROM makeups m LEFT JOIN class_occurrences destination ON destination.center_id=m.center_id AND destination.id=m.makeup_occurrence_id LEFT JOIN attendance a ON a.center_id=m.center_id AND a.id=m.missed_attendance_id LEFT JOIN class_occurrences missed ON missed.center_id=a.center_id AND missed.id=a.occurrence_id WHERE m.center_id=%s AND m.status IN ('booked','completed') AND (destination.class_id=%s OR missed.class_id=%s) LIMIT 1""",(self.center_id,identity,identity)).fetchone()
                if linked:raise ValueError('Existing makeups depend on this subject, level and track. Create a new class to change them.')
            if changed:
                if conn.execute('SELECT 1 FROM enrollments WHERE center_id=%s AND class_id=%s LIMIT 1',(self.center_id,identity)).fetchone():raise ValueError('This class has enrollment history. Keep its schedule; create a new class for a different schedule.')
                # RESTRICT constraints also protect attendance and makeup references.
                conn.execute('DELETE FROM class_occurrences WHERE center_id=%s AND class_id=%s AND status=\'scheduled\'',(self.center_id,identity))
                if conn.execute('SELECT 1 FROM class_occurrences WHERE center_id=%s AND class_id=%s LIMIT 1',(self.center_id,identity)).fetchone():raise ValueError('Recorded lessons prevent changing this schedule.')
            conn.execute('''UPDATE classes SET name=%s,subject=%s,level=%s,bac_track=%s,exam_period=%s,max_enrollment=%s,weekday=%s,start_time=%s,end_time=%s,start_date=%s,end_date=%s WHERE center_id=%s AND id=%s''',(fields['name'],fields['subject'] or None,fields['level'] or None,fields['bac_track'] or None,fields['exam_period'] or None,cap,day,start,end,first,last,self.center_id,identity))
            if changed:ClassStore(self.url,self.center_id)._schedule_sessions(conn,identity)
    def enrollments(self,student):
        with self.connect() as conn:
            return conn.execute('''SELECT e.*,c.name AS class_name FROM enrollments e JOIN classes c ON c.center_id=e.center_id AND c.id=e.class_id WHERE e.center_id=%s AND e.student_id=%s ORDER BY e.created_at DESC''',(self.center_id,student)).fetchall()
    def set_enrollment(self,identity,status):
        if status not in ('confirmed','withdrawn','completed'):raise ValueError('Invalid enrollment status.')
        with self.connect() as conn:
            row=conn.execute('SELECT * FROM enrollments WHERE center_id=%s AND id=%s FOR UPDATE',(self.center_id,identity)).fetchone()
            if not row:raise LookupError
            if status=='confirmed':
                if conn.execute('''SELECT 1 FROM students s JOIN families f ON f.center_id=s.center_id AND f.id=s.family_id JOIN classes c ON c.center_id=s.center_id AND c.id=%s WHERE s.center_id=%s AND s.id=%s AND (s.archived_at IS NOT NULL OR f.archived_at IS NOT NULL OR c.archived_at IS NOT NULL)''',(row['class_id'],self.center_id,row['student_id'])).fetchone():raise ValueError('Restore the student, family and class before reactivating enrollment.')
            conn.execute("UPDATE enrollments SET status=%s,ended_on=CASE WHEN %s='confirmed' THEN NULL ELSE greatest(enrolled_on,(now() AT TIME ZONE 'Asia/Beirut')::date) END WHERE center_id=%s AND id=%s",(status,status,self.center_id,identity))
            # Booking/capacity triggers serialize and validate any reactivation.

    def makeups(self,student):
        with self.connect() as conn:
            return conn.execute("SELECT m.id,m.status,c.name AS class_name,o.starts_at,ct.timezone FROM makeups m JOIN center_settings ct ON ct.id=m.center_id LEFT JOIN class_occurrences o ON o.center_id=m.center_id AND o.id=m.makeup_occurrence_id LEFT JOIN classes c ON c.center_id=o.center_id AND c.id=o.class_id WHERE m.center_id=%s AND m.student_id=%s AND m.status IN ('pending','booked') ORDER BY o.starts_at,m.id",(self.center_id,student)).fetchall()
    def cancel_makeup(self,identity):
        with self.connect() as conn:
            if not conn.execute("UPDATE makeups SET status='cancelled' WHERE center_id=%s AND id=%s AND status IN ('pending','booked') RETURNING id",(self.center_id,identity)).fetchone():raise LookupError

    def ensure_center(self,name):
        with self.connect() as conn:
            conn.execute('INSERT INTO center_settings(id,name) VALUES(%s,%s) ON CONFLICT(id) DO NOTHING',(self.center_id,name))
