"""TD-6 and TD-7 class screens (Michael).

Registered on TD-5's `center` blueprint, so these routes inherit its
before_request hook: sign-in required, center taken only from the server
session, browser center claims rejected, and CSRF checked on POST.

  /classes/manage            all classes of this center
  /classes/new               create a class; ?template=<track> pre-fills TD-7 values
  /classes/<id>/details      the saved values (TC-2.1 "retains those values")
"""
from uuid import UUID, uuid4
from flask import jsonify, abort, current_app, g, redirect, render_template, request, url_for
from .center_routes import bp, require_roles
from .class_store import FORM_FIELDS, ClassFormError, ClassStore
from .class_templates import EXAM_PERIODS, TRACKS, day_label, exam_label, template_values, track_label

# UC-2 precondition: "Maya has class-management permission".
MANAGE_ROLES = ('owner_manager',)

# Database error code -> message key. All keys exist in en.py, fr.py and ar.py.
ERROR_KEYS = {
    'required': 'class.error.required',
    'not_an_integer': 'class.error.not_an_integer',
    'must_be_positive': 'class.error.must_be_positive',
    'too_large': 'class.error.too_large',
    'invalid': 'class.error.invalid',
    'before_start': 'class.error.before_start',
    'not_found': 'class.error.not_found',
}


def store():
    factory = current_app.config.get('CLASS_STORE_FACTORY', ClassStore)
    return factory(current_app.config['DATABASE_URL'], g.staff['center_id'])


def can_manage():
    return g.staff['access_role'] in MANAGE_ROLES


def form_page(values, errors, submission_id, template, code=200):
    return render_template('class_form.html', values=values, errors=errors,
                           error_keys=ERROR_KEYS, submission_id=submission_id, template=template,
                           tracks=TRACKS, exam_periods=EXAM_PERIODS,
                           track_label=track_label, exam_label=exam_label, day_label=day_label), code


@bp.get('/classes/manage')
def class_list():
    return render_template('class_list.html', classes=store().list_classes(), can_manage=can_manage(),
                           track_label=track_label, exam_label=exam_label, day_label=day_label)


@bp.route('/classes/new', methods=['GET', 'POST'])
def new_class():
    require_roles(*MANAGE_ROLES)
    if request.method == 'GET':
        template = request.args.get('template', '')
        values = dict.fromkeys(FORM_FIELDS, '')
        values.update(template_values(template) or {})
        return form_page(values, {}, uuid4(), template if template in TRACKS else '')

    values = {key: request.form.get(key, '').strip() for key in FORM_FIELDS}
    template = request.form.get('template', '')
    try:
        # Same id on every retry of this form, so a lost reply never makes a duplicate (EX-2.3).
        submission_id = UUID(request.form.get('submission_id', ''))
    except ValueError:
        if request.headers.get('X-TD17-Async') == '1':
            return jsonify(state='rejected', error='Invalid submission ID. Reopen the form.'), 422
        return form_page(values, {'form': 'invalid'}, uuid4(), template, 422)
    try:
        saved, created = store().create_class(submission_id, values)
    except ClassFormError as exc:
        # Nothing was saved. Keep the same submission id for the corrected retry.
        if request.headers.get('X-TD17-Async') == '1':
            return jsonify(state='rejected', error='Check these fields: ' + ', '.join(exc.fields), fields=exc.fields), 422
        return form_page(values, exc.fields, submission_id, template, 422)
    if request.headers.get('X-TD17-Async') == '1':
        return jsonify(state='saved', url=url_for('center.class_detail', identity=saved['id']))
    return redirect(url_for('center.class_detail', identity=saved['id'],
                            saved='1' if created else 'again'))


@bp.get('/classes/<uuid:identity>/details')
def class_detail(identity):
    row = store().get_class(identity)
    if row is None:
        abort(404)
    return render_template('class_detail.html', item=row, saved=request.args.get('saved', ''),
                           track_label=track_label, exam_label=exam_label, day_label=day_label)
