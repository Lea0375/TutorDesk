from uuid import UUID
from psycopg.rows import dict_row
from ..database import connect


class Directory:
    def __init__(self,url,center_id):self.url,self.center_id=url,center_id

    def names(self,student_ids,enrollment_ids):
        with connect(self.url,row_factory=dict_row,connect_timeout=3) as conn:
            students=conn.execute('''SELECT id, first_name||' '||last_name AS name FROM students
                WHERE center_id=%s AND id=ANY(%s)''',
                (self.center_id,[UUID(str(i)) for i in student_ids])).fetchall()
            classes=conn.execute('''SELECT e.id,c.name FROM enrollments e
                JOIN classes c ON c.center_id=e.center_id AND c.id=e.class_id
                WHERE e.center_id=%s AND e.id=ANY(%s)''',
                (self.center_id,[UUID(str(i)) for i in enrollment_ids])).fetchall()
        return {str(r['id']):r['name'] for r in students},{str(r['id']):r['name'] for r in classes}
