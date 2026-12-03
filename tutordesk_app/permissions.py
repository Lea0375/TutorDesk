"""TD-22: an explicit allowlist for every staff business endpoint.

Blueprint hooks enforce center identity and CSRF separately. This guard runs before
repositories are constructed, so unauthorized users cannot trigger service calls.
New business endpoints must be reviewed here; tests fail when a route is unlisted.
"""
from flask import abort, g, request
from .center_store import FINANCIAL

OWNER=('owner_manager',)
ACADEMIC=('owner_manager','attendance_staff')
BILLING=('owner_manager','billing_staff')
ALL=('owner_manager','attendance_staff','billing_staff')
POLICY={
    'center.enroll_existing':OWNER,'center.create_family':OWNER,'center.create_student':OWNER,
    'center.cancel_makeup':OWNER,'center.manage_records':OWNER,'center.lifecycle':OWNER,'center.edit_class':OWNER,'center.edit_student':OWNER,'center.enrollment_status':OWNER,
    'center.search':ALL,'center.records':ALL,'center.record':ALL,'center.edit_record':OWNER,
    'center.billing':BILLING,'center.family_billing':BILLING,
    'center.class_sessions':ALL,'center.classes':ALL,'center.live_places':ALL,
    'center.enrollment':ACADEMIC,'center.enrollment_receipt':ACADEMIC,
    'center.families':ALL,'center.family_profile':ALL,'center.edit_family':ACADEMIC,
    'center.class_list':ALL,'center.new_class':OWNER,'center.class_detail':ALL,
    'center.attendance':ACADEMIC,'center.roster':ACADEMIC,
    'center.student_history':ACADEMIC,'center.practice_roster':OWNER,
    'center.makeups':ACADEMIC,'center.makeup_booking':ACADEMIC,
    'center.reconcile_submission':ACADEMIC,
    'center.billing_overdue':BILLING,'center.billing_overdue_details':BILLING,
    'center.billing_plan':BILLING,'center.save_billing_plan':BILLING,
    'center.family_statement':BILLING,
    'center.family_notices':ALL,'center.new_notice':ALL,
    'center.notice_detail':ALL,'center.mark_notice_sent':ALL,
}


def enforce_permissions():
    if request.blueprint!='center':
        return
    staff=getattr(g,'staff',None)
    if not staff:
        # Preserve anonymous sign-in behavior in the center hook. Families receive
        # an explicit denial instead of being offered a staff authentication page.
        if getattr(g,'family',None):
            abort(403)
        return
    allowed=POLICY.get(request.endpoint,())
    if request.view_args and request.view_args.get('resource') in FINANCIAL:
        allowed=BILLING if request.method in ('GET','HEAD') else OWNER
    if request.endpoint=='center.reconcile_submission' and request.view_args.get('kind')=='class':
        allowed=OWNER
    if staff['access_role'] not in allowed:
        abort(403)


def init_permissions(app):
    app.before_request(enforce_permissions)
