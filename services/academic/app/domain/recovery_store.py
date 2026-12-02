from uuid import UUID
import psycopg
from ..database import connect
from psycopg.rows import dict_row


class RecoveryStore:
    def __init__(self, url, center_id):
        self.url = url
        self.center_id = UUID(str(center_id))

    def reconcile(self, kind, submission):
        with connect(self.url, row_factory=dict_row, connect_timeout=5) as conn:
            return conn.execute('SELECT * FROM td17_reconcile_submission(%s,%s,%s)',
                                (self.center_id, kind, submission)).fetchone()
