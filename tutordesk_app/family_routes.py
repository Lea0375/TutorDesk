"""TD-13 family profile pages.

Registered on TD-5's `center` blueprint, so these routes inherit its
before_request hook: sign-in required, center taken only from the server
session, browser center claims rejected, and CSRF checked on POST.
"""
import psycopg
from flask import abort, current_app, g, redirect, render_template, request, url_for
from .center_routes import bp, require_roles
from .family_profile import LANGUAGES, ProfileError, is_notice_ready, notice_problems, parse_profile_form
from .family_store import FamilyStore

# Who may change a family profile. Front-desk enrollment (owner_manager,
# attendance_staff) already creates families, so the same roles may edit them.
# Billing staff can view. Ralph confirms the final matrix in TD-22.
EDIT_ROLES = ('owner_manager', 'attendance_staff')


def store():
    # The center comes from the session TD-4 resolved on the server (g.staff).
    factory = current_app.config.get('FAMILY_STORE_FACTORY', FamilyStore)
    return factory(current_app.config['DATABASE_URL'], g.staff['center_id'])


def can_edit():
    return g.staff['access_role'] in EDIT_ROLES


@bp.get('/families')
def families():
    rows = store().families_overview()
    for row in rows:
        row['notice_ready'] = is_notice_ready(row)
    incomplete = sum(not row['notice_ready'] for row in rows)
    return render_template('families.html', families=rows, incomplete=incomplete)


@bp.get('/families/<uuid:identity>')
def family_profile(identity):
    details = store().family_profile(identity)
    if details is None:
        abort(404)
    return render_template('family_profile.html', problems=notice_problems(details['family']),
                           saved=request.args.get('saved') == '1', can_edit=can_edit(), **details)


@bp.route('/families/<uuid:identity>/edit', methods=['GET', 'POST'])
def edit_family(identity):
    require_roles(*EDIT_ROLES)
    families_db = store()
    details = families_db.family_profile(identity)
    if details is None:
        abort(404)
    family = details['family']
    values = {key: family.get(key) or '' for key in ('parent_name', 'phone', 'email', 'preferred_language')}
    error = None
    if request.method == 'POST':
        values = {key: request.form.get(key, '') for key in values}
        try:
            row = families_db.save_family_profile(identity, parse_profile_form(values))
            if row is None:
                abort(404)
            return redirect(url_for('center.family_profile', identity=identity, saved='1'))
        except ProfileError as exc:
            error = exc.message_key
        except (psycopg.errors.CheckViolation, psycopg.errors.InvalidTextRepresentation, psycopg.IntegrityError):
            error = 'error.not_saved'
    return render_template('family_edit.html', family=family, values=values, error=error,
                           languages=LANGUAGES), 422 if error else 200


# TD-21/TD-28 statement and TD-29 notices: more pages on the same center blueprint,
# switched on here so no other module needs to change.
from . import statement_routes  # noqa: E402,F401
from . import notice_routes  # noqa: E402,F401
