"""Local TD-8 display until the team's application is available. Not a login server."""
import os
from datetime import datetime
from html import escape
from http.server import BaseHTTPRequestHandler, HTTPServer
from uuid import UUID
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import dict_row


def render(rows):
    body = []
    for row in rows:
        status = str(row['status'])
        label = ('Cancelled' if status == 'cancelled' else
                 'Held' if status == 'held' else
                 'Full' if row['is_full'] else f"{row['available_places']} available")
        if row['is_overbooked']:
            label += ' (over capacity — review bookings)'
        start = row['starts_at'].astimezone(ZoneInfo('Asia/Beirut')).strftime('%d %b %Y, %H:%M')
        values = [row['class_name'], start, row['capacity'],
                  row['confirmed_enrollments'], row['confirmed_makeups'], label]
        body.append('<tr>' + ''.join(f'<td>{escape(str(v))}</td>' for v in values) + '</tr>')
    if not body:
        body.append('<tr><td colspan="6">No class sessions found for this center.</td></tr>')
    return '''<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>TutorDesk — TD-8</title><style>
body{font:16px system-ui;margin:40px auto;padding:0 20px;max-width:1100px;color:#272238;background:#faf8ff}
h1{color:#654296}table{width:100%;border-collapse:collapse;background:white}
th,td{text-align:left;padding:14px;border-bottom:1px solid #ddd}th{background:#eee7f8}
a{color:#654296} .scroll{overflow:auto}</style><h1>TutorDesk · Available places</h1>
<p>Local TD-8 preview · Times shown in Beirut time · <a href="/">Refresh availability</a></p>
<p>Available places = capacity − confirmed enrollments − booked makeups.</p>
<div class="scroll"><table><thead><tr><th>Class</th><th>Session</th><th>Capacity</th>
<th>Enrollments</th><th>Makeups</th><th>Availability</th></tr></thead><tbody>''' + ''.join(body) + '''</tbody></table></div>
<p>Availability may change. Confirmation must recheck capacity (TD-10).</p></html>'''


def main():
    database_url = os.environ.get('DATABASE_URL')
    center = UUID(os.environ['TD8_CENTER_ID'])
    if not database_url:
        raise SystemExit('Set DATABASE_URL before starting the preview.')

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != '/':
                self.send_error(404)
                return
            try:
                with psycopg.connect(database_url, row_factory=dict_row) as conn:
                    with conn.cursor() as cur:
                        cur.execute('SELECT * FROM get_occurrence_availability(%s)', (center,))
                        page = render(cur.fetchall())
            except psycopg.Error:
                self.send_error(503, 'Database unavailable. Check connection and migrations, then refresh.')
                return
            data = page.encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(data)

    print('TD-8 local preview: http://127.0.0.1:8008 (Ctrl+C to stop)', flush=True)
    HTTPServer(('127.0.0.1', 8008), Handler).serve_forever()


if __name__ == '__main__':
    main()
