"""Local TD-9 enrollment form; production sign-in/roles belong to TD-4/TD-5."""
import hmac
import os
import secrets
from html import escape
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit
from uuid import UUID
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import dict_row
from service import FormError, get_enrollment, list_sessions, save_enrollment

DAYS = ('Sunday','Monday','Tuesday','Wednesday','Thursday','Friday','Saturday')


def e(value):
    return escape(str(value), quote=True)


def layout(body):
    return '''<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>TutorDesk · Enrollment</title>
<style>body{font:16px system-ui;max-width:850px;margin:36px auto;padding:0 20px;background:#faf8ff;color:#282036}
h1,h2{color:#654296}form,.card{background:#fff;border:1px solid #ddd;border-radius:12px;padding:24px}
label{display:block;margin:16px 0 5px}input,select,button{font:inherit;padding:10px;box-sizing:border-box;max-width:100%}
input,select{width:100%}button{background:#654296;color:white;border:0;border-radius:6px;cursor:pointer;margin-top:22px}
fieldset{border:1px solid #ddd;margin-top:20px}.error{background:#ffe9e9;padding:14px;color:#8c1717}
a{color:#654296}dt{font-weight:bold;margin-top:12px}dd{margin-left:0}</style>
<h1>TutorDesk · Enrollment</h1><p>TD-9 local preview</p>''' + body + '</html>'


def form_page(sessions, token, values=None, error=None):
    v = values or {}
    options = ['<option value="">Choose class and first session</option>']
    for row in sessions:
        selected = ' selected' if str(v.get('occurrence_id')) == str(row['id']) else ''
        start = row['starts_at'].astimezone(ZoneInfo(row['timezone'])).strftime('%d %b %Y %H:%M')
        label = (f"{row['name']} · {DAYS[row['weekday']]} {row['start_time']:%H:%M}–{row['end_time']:%H:%M}"
                 f" · first session {start} · {row['available_places']} places")
        disabled = ' disabled' if row['available_places'] <= 0 else ''
        options.append(f'<option value="{e(row["id"])}"{selected}{disabled}>{e(label)}</option>')
    message = f'<p class="error" role="alert">{e(error.field)}: {e(error)}</p>' if error else ''
    body = message + f'<form method="post" action="/enroll"><input type="hidden" name="csrf" value="{e(token)}">'
    for name, label in [('first_name','Student first name'),('last_name','Student last name'),('parent_name','Parent name')]:
        body += f'<label for="{name}">{label} *</label><input id="{name}" name="{name}" value="{e(v.get(name,""))}" required>'
    body += '<fieldset><legend>Parent contact — phone or email required</legend>'
    for name, kind, label in [('phone','tel','Parent phone'),('email','email','Parent email')]:
        body += f'<label for="{name}">{label}</label><input id="{name}" name="{name}" type="{kind}" value="{e(v.get(name,""))}">'
    body += '</fieldset><label for="occurrence_id">Class, schedule and first session *</label>'
    body += '<select id="occurrence_id" name="occurrence_id" required>'+''.join(options)+'</select>'
    body += '<p>The schedule comes from the selected class. Enrollment begins on the selected session date.</p>'
    body += f'<label for="tuition_amount">Agreed tuition amount *</label><input id="tuition_amount" name="tuition_amount" inputmode="decimal" value="{e(v.get("tuition_amount",""))}" required>'
    for name, label, choices in [('currency','Currency',[('USD','USD'),('LBP','LBP')]),
                                 ('language','Preferred family language',[('en','English'),('fr','French'),('ar','Arabic')])]:
        body += f'<label for="{name}">{label} *</label><select id="{name}" name="{name}" required>'
        for value, title in choices:
            selected = ' selected' if v.get(name, choices[0][0]) == value else ''
            body += f'<option value="{value}"{selected}>{title}</option>'
        body += '</select>'
    body += '<button type="submit">Confirm enrollment</button></form><p><a href="/">Refresh available places</a></p>'
    return layout(body)


def receipt_page(row):
    items = [('Enrollment reference',row['id']),('Student',f"{row['first_name']} {row['last_name']}"),
             ('Parent',row['parent_name']),('Parent phone',row['phone'] or '—'),('Parent email',row['email'] or '—'),
             ('Preferred language',row['preferred_language']),('Class',row['name']),
             ('Schedule',f"{DAYS[row['weekday']]} {row['start_time']:%H:%M}–{row['end_time']:%H:%M}"),
             ('Enrollment starts',row['enrolled_on']),('Agreed tuition',f"{row['tuition_amount']} {row['tuition_currency']}")]
    return layout('<div class="card"><h2>Enrollment saved</h2><dl>'+''.join(
        f'<dt>{e(k)}</dt><dd>{e(v)}</dd>' for k,v in items)+
        '</dl></div><p><a href="/">Back to enrollment and updated availability</a></p>')


def make_handler(database_url, center_id):
    token = secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        # Avoid logging URLs containing enrollment references.
        def log_message(self, *_):
            pass

        def page(self, code, html):
            data = html.encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type','text/html; charset=utf-8')
            self.send_header('Content-Length',str(len(data)))
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.end_headers()
            self.wfile.write(data)

        def connect(self):
            return psycopg.connect(database_url, row_factory=dict_row)

        def do_GET(self):
            url = urlsplit(self.path)
            if url.path not in ('/','/enrollment'):
                self.send_error(404)
                return
            try:
                with self.connect() as conn:
                    if url.path == '/':
                        self.page(200,form_page(list_sessions(conn,center_id),token))
                    else:
                        try:
                            identity=UUID(parse_qs(url.query).get('id',[''])[0])
                        except ValueError:
                            self.send_error(404)
                            return
                        row=get_enrollment(conn,center_id,identity)
                        if row is None:
                            self.send_error(404)
                            return
                        self.page(200,receipt_page(row))
            except psycopg.Error:
                self.send_error(503,'Database unavailable. Check migrations and connection.')

        def do_POST(self):
            if self.path != '/enroll':
                self.send_error(404)
                return
            try:
                length=int(self.headers.get('Content-Length','0'))
                if length <= 0 or length > 16384:
                    raise ValueError
                if self.headers.get_content_type() != 'application/x-www-form-urlencoded':
                    raise ValueError
                fields=parse_qs(self.rfile.read(length).decode('utf-8'),keep_blank_values=True)
            except (ValueError,UnicodeError):
                self.send_error(400)
                return
            values={k:v[0] for k,v in fields.items()}
            if not hmac.compare_digest(values.get('csrf',''),token):
                self.send_error(403,'Refresh the enrollment form and try again.')
                return
            try:
                # Connection context commits all linked writes or rolls them all back.
                with self.connect() as conn:
                    identity=save_enrollment(conn,center_id,values)
            except FormError as exc:
                self.show_error(values,exc)
                return
            except psycopg.errors.CheckViolation as exc:
                self.show_error(values,FormError(exc.diag.column_name or 'enrollment',
                    exc.diag.message_primary or 'Enrollment could not be saved.'))
                return
            except psycopg.Error:
                self.page(503,layout('<p class="error">Save could not be confirmed. Check the enrollment records before submitting again.</p><a href="/">Return to form</a>'))
                return
            # Redirect after success: browser refresh does not resubmit the form.
            # Lost responses and double-click protection are the later TD-17 task.
            self.send_response(303)
            self.send_header('Location',f'/enrollment?id={identity}')
            self.send_header('Content-Length','0')
            self.end_headers()

        def show_error(self,values,error):
            try:
                with self.connect() as conn:
                    self.page(422,form_page(list_sessions(conn,center_id),token,values,error))
            except psycopg.Error:
                self.send_error(503,'Database unavailable. Refresh when the connection is restored.')

    return Handler


def main():
    database_url=os.environ['DATABASE_URL']
    center_id=UUID(os.environ['TD9_CENTER_ID'])
    server=HTTPServer(('127.0.0.1',8009),make_handler(database_url,center_id))
    print('TD-9 local enrollment form: http://127.0.0.1:8009 (Ctrl+C to stop)',flush=True)
    server.serve_forever()


if __name__=='__main__':
    main()
