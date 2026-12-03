"""Shared, deterministic navigation. Never infer identity from a URL or browser history."""
from flask import g, request, url_for


def init_ui(app):
    @app.context_processor
    def navigation():
        endpoint = request.endpoint or ''
        staff = getattr(g, 'staff', None)
        family = getattr(g, 'family', None)
        section = 'workspace'
        if endpoint.startswith('center.'):
            if 'attendance' in endpoint or endpoint in ('center.roster','center.student_history','center.practice_roster'): section = 'attendance'
            elif 'class' in endpoint: section = 'classes'
            elif 'enrollment' in endpoint: section = 'enrollment'
            elif 'makeup' in endpoint: section = 'makeups'
            elif 'billing' in endpoint: section = 'billing'
            else: section = 'families'
        elif endpoint == 'auth.staff': section = 'staff'
        if endpoint=='center.manage_records': section='classes' if request.view_args.get('kind')=='classes' else 'families'
        roots = {'workspace': 'auth.workspace', 'classes': 'center.classes',
                 'families': 'center.families', 'enrollment': 'center.enrollment',
                 'attendance': 'center.attendance', 'makeups': 'center.makeups', 'billing': 'center.billing', 'staff': 'auth.staff'}
        parent = 'auth.workspace'
        parent_key = 'nav.workspace'
        if endpoint in ('center.class_list', 'center.new_class', 'center.class_detail'):
            parent = 'center.classes' if endpoint == 'center.class_list' else 'center.class_list'
            parent_key = 'nav.classes' if endpoint == 'center.class_list' else 'class.list_title'
        elif endpoint == 'center.enrollment_receipt':
            parent, parent_key = 'center.enrollment', 'nav.enrollment'
        elif endpoint == 'center.makeup_booking':
            parent, parent_key = 'center.makeups', 'nav.makeups'
        elif section == 'billing' and endpoint != 'center.billing':
            parent, parent_key = 'center.billing', 'nav.billing'
        elif section == 'families' and endpoint != 'center.families':
            parent, parent_key = 'center.families', 'nav.families'
        if section == 'attendance' and endpoint != 'center.attendance':
            parent, parent_key = 'center.attendance', 'nav.attendance'
        if endpoint == 'center.class_sessions':
            parent, parent_key = 'center.classes', 'nav.classes'
        name = ((staff.get('full_name') or '').strip().split() or [''])[0] if staff else ''
        return dict(ui_section=section, ui_first_name=name,
                    ui_searchable=endpoint in {'center.class_list', 'center.families', 'auth.staff', 'center.makeups', 'center.billing', 'center.billing_overdue'},
                    ui_parent_url=url_for(parent) if staff else None,
                    ui_parent_key=parent_key, ui_root_endpoint=roots[section])

    # Account information comes only from the authenticated session. There is no
    # role picker or arbitrary center-switch endpoint.
    from flask import Blueprint, abort, render_template
    bp = Blueprint('ui', __name__)

    @bp.before_request
    def signed_in():
        if not getattr(g, 'staff', None) and not getattr(g, 'family', None):
            abort(401)

    @bp.after_request
    def private(response):
        response.headers['Cache-Control'] = 'no-store'
        return response

    @bp.get('/account')
    def account():
        return render_template('session_account.html')

    @bp.get('/help')
    def help_page():
        return render_template('session_help.html')

    app.register_blueprint(bp)
