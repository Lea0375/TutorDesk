"""TD-10 concurrent acceptance tests for real PostgreSQL (not SQLite/PGlite).

Run after migrations 001, one TD-8 migration, 003 and 004:
    DATABASE_URL=... python3 -m unittest discover -s td10 -p 'test_*.py' -v
Each test uses a unique synthetic center and removes only that center's data.
"""
import os
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg


class CapacityConcurrencyTests(unittest.TestCase):
    def setUp(self):
        self.dsn=os.environ.get('DATABASE_URL')
        if not self.dsn:
            self.fail('Set DATABASE_URL to a disposable PostgreSQL test database with migrations 001–004 installed.')
        self.center,self.family,self.target,self.source,self.occ,self.source_occ=[uuid4() for _ in range(6)]
        self.students=[uuid4() for _ in range(21)]
        self.absences=[uuid4(),uuid4()]
        self.tag='td10-'+uuid4().hex
        with psycopg.connect(self.dsn) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM pg_trigger WHERE tgname='td10_enrollment_lock'").fetchone()[0],1,
                             'Apply migration 004 before running this suite.')
            conn.execute('INSERT INTO centers(id,name) VALUES(%s,%s)',(self.center,self.tag))
            # Register cleanup as soon as the setup transaction commits.
            with conn.cursor() as cur:
                cur.execute('INSERT INTO families(id,center_id,parent_name,phone) VALUES(%s,%s,%s,%s)',
                            (self.family,self.center,'Test Parent','70000000'))
                cur.executemany('INSERT INTO students(id,center_id,family_id,first_name,last_name) VALUES(%s,%s,%s,%s,%s)',
                                [(s,self.center,self.family,'Existing '+str(n),'Student') for n,s in enumerate(self.students)])
                cur.executemany('''INSERT INTO classes(id,center_id,name,max_enrollment,weekday,start_time,end_time,start_date)
                    VALUES(%s,%s,%s,20,4,'16:00','17:00','2026-10-01')''',
                    [(self.target,self.center,'Target'),(self.source,self.center,'Source')])
                cur.executemany('''INSERT INTO class_occurrences(id,center_id,class_id,starts_at,ends_at)
                    VALUES(%s,%s,%s,%s,%s)''',
                    [(self.occ,self.center,self.target,'2026-11-05 16:00+02','2026-11-05 17:00+02'),
                     (self.source_occ,self.center,self.source,'2026-10-29 16:00+02','2026-10-29 17:00+02')])
                cur.executemany('''INSERT INTO enrollments(center_id,class_id,student_id,tuition_amount,tuition_currency,enrolled_on)
                    VALUES(%s,%s,%s,100,'USD','2026-10-01')''',
                    [(self.center,self.target,s) for s in self.students[:19]])
                cur.executemany('''INSERT INTO attendance(id,center_id,occurrence_id,student_id,status)
                    VALUES(%s,%s,%s,%s,'absent')''',
                    [(a,self.center,self.source_occ,s) for a,s in zip(self.absences,self.students[19:])])
        self.addCleanup(self.cleanup_fixture)

    def cleanup_fixture(self):
        with psycopg.connect(self.dsn) as conn:
            # Fixed table names; the only parameter is this test's random center UUID.
            for table in ('makeups','attendance','enrollments','students','families','class_occurrences','classes','centers'):
                column='id' if table=='centers' else 'center_id'
                conn.execute(f'DELETE FROM {table} WHERE {column}=%s',(self.center,))

    def enroll(self,label):
        def action(conn):
            conn.execute('''SELECT create_student_enrollment(%s,%s,%s,'Student','Test Parent','71123456','',100,'USD','en')''',
                         (self.center,self.occ,label)).fetchone()
        return action

    def makeup(self,index):
        def action(conn):
            conn.execute('''INSERT INTO makeups(center_id,student_id,missed_attendance_id,makeup_occurrence_id,status)
                VALUES(%s,%s,%s,%s,'booked')''',
                (self.center,self.students[19+index],self.absences[index],self.occ))
        return action

    def reduce_capacity(self,conn):
        conn.execute('UPDATE classes SET max_enrollment=19 WHERE center_id=%s AND id=%s',(self.center,self.target))

    def race(self,left,right):
        """Hold the common class lock until BOTH confirmations are waiting.

        This proves overlapping transactions rather than hoping thread scheduling
        happens to overlap them. Timeouts make deadlocks fail the test.
        """
        names=[self.tag+'-a',self.tag+'-b']
        barrier=threading.Barrier(3,timeout=10)

        def worker(index,action):
            try:
                with psycopg.connect(self.dsn,application_name=names[index],connect_timeout=5) as conn:
                    conn.execute('SET TRANSACTION ISOLATION LEVEL READ COMMITTED')
                    conn.execute("SET LOCAL lock_timeout='15s'")
                    conn.execute("SET LOCAL statement_timeout='20s'")
                    barrier.wait()
                    action(conn)
                return 'saved'
            except psycopg.errors.CheckViolation as exc:
                if exc.diag.constraint_name=='td10_capacity_limit' and 'full' in exc.diag.message_primary.lower():
                    return 'full'
                raise

        with psycopg.connect(self.dsn) as blocker, psycopg.connect(self.dsn,autocommit=True) as monitor:
            blocker.execute('SELECT id FROM classes WHERE center_id=%s AND id=%s FOR UPDATE',(self.center,self.target))
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures=[pool.submit(worker,0,left),pool.submit(worker,1,right)]
                try:
                    barrier.wait()
                    deadline=time.monotonic()+10
                    both_waiting=False
                    while time.monotonic()<deadline:
                        waiting=monitor.execute('''SELECT count(*) FROM pg_stat_activity
                            WHERE application_name=ANY(%s) AND wait_event_type='Lock' ''',(names,)).fetchone()[0]
                        if waiting==2:
                            both_waiting=True
                            break
                        if any(f.done() for f in futures):
                            break
                        threading.Event().wait(0.03)
                finally:
                    # Always release the blocker, including on assertion/setup failure.
                    blocker.rollback()
                results=[f.result(timeout=25) for f in futures]
                self.assertTrue(both_waiting,'Both confirmations must overlap and wait on a database lock.')
                self.assertCountEqual(results,['saved','full'])
        return results

    def counts(self):
        with psycopg.connect(self.dsn) as conn:
            capacity=conn.execute('SELECT max_enrollment FROM classes WHERE center_id=%s AND id=%s',
                                  (self.center,self.target)).fetchone()[0]
            enrollments=conn.execute("SELECT count(*) FROM enrollments WHERE center_id=%s AND class_id=%s AND status='confirmed'",
                                    (self.center,self.target)).fetchone()[0]
            makeups=conn.execute("SELECT count(*) FROM makeups WHERE center_id=%s AND makeup_occurrence_id=%s AND status='booked'",
                                (self.center,self.occ)).fetchone()[0]
            return capacity,enrollments,makeups

    def test_two_managers_compete_for_last_enrollment_place(self):
        self.race(self.enroll('Manager A'),self.enroll('Manager B'))
        self.assertEqual(self.counts(),(20,20,0))
        with psycopg.connect(self.dsn) as conn:
            # Original family + successful new enrollment only; loser leaves no orphan rows.
            self.assertEqual(conn.execute('SELECT count(*) FROM families WHERE center_id=%s',(self.center,)).fetchone()[0],2)
            self.assertEqual(conn.execute('SELECT count(*) FROM students WHERE center_id=%s',(self.center,)).fetchone()[0],22)

    def test_two_makeups_compete_for_last_place(self):
        self.race(self.makeup(0),self.makeup(1))
        self.assertEqual(self.counts(),(20,19,1))

    def test_enrollment_and_makeup_share_one_capacity_lock(self):
        self.race(self.enroll('Manager A'),self.makeup(0))
        capacity,enrollments,makeups=self.counts()
        self.assertEqual(enrollments+makeups,capacity)
        self.assertIn((enrollments,makeups),((20,0),(19,1)))

    def test_capacity_change_competes_with_enrollment(self):
        self.race(self.enroll('Manager A'),self.reduce_capacity)
        capacity,enrollments,makeups=self.counts()
        self.assertIn((capacity,enrollments,makeups),((20,20,0),(19,19,0)))

    def test_capacity_change_competes_with_makeup(self):
        self.race(self.makeup(0),self.reduce_capacity)
        self.assertIn(self.counts(),((20,19,1),(19,19,0)))

    def test_18_bookings_reject_capacity_17_and_keep_20(self):
        with psycopg.connect(self.dsn) as conn:
            conn.execute('DELETE FROM enrollments WHERE center_id=%s AND class_id=%s AND student_id=%s',
                         (self.center,self.target,self.students[18]))
        with self.assertRaises(psycopg.errors.CheckViolation):
            with psycopg.connect(self.dsn) as conn:
                conn.execute('UPDATE classes SET max_enrollment=17 WHERE center_id=%s AND id=%s',(self.center,self.target))
        self.assertEqual(self.counts(),(20,18,0))


if __name__=='__main__':
    unittest.main()
