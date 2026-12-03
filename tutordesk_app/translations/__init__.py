"""TD-12 translation catalogs. Python modules, so the package build includes them automatically.

Each language is the shared file (ar/en/fr.py) plus Sandro's billing_*.py file for
TD-21/28/29/39. A key may live in only one of the two files (tests/test_translations.py).
"""
from .ar import TEXT as AR
from .en import TEXT as EN
from .fr import TEXT as FR
from .billing_ar import TEXT as BILLING_AR
from .billing_en import TEXT as BILLING_EN
from .billing_fr import TEXT as BILLING_FR
from .overdue_ar import TEXT as OVERDUE_AR
from .overdue_en import TEXT as OVERDUE_EN
from .overdue_fr import TEXT as OVERDUE_FR
from .plan_ar import TEXT as PLAN_AR
from .plan_en import TEXT as PLAN_EN
from .plan_fr import TEXT as PLAN_FR

PARTS = {'en': (EN, BILLING_EN), 'fr': (FR, BILLING_FR), 'ar': (AR, BILLING_AR)}
# Lea's TD-24 text sits in its own overdue_*.py files (tests/test_overdue.py checks it never repeats a key).
OVERDUE = {'en': OVERDUE_EN, 'fr': OVERDUE_FR, 'ar': OVERDUE_AR}
PLAN = {'en': PLAN_EN, 'fr': PLAN_FR, 'ar': PLAN_AR}
CATALOGS = {code: {**shared, **billing, **OVERDUE[code], **PLAN[code]} for code, (shared, billing) in PARTS.items()}

from .ui_en import TEXT as UI_EN
from .ui_fr import TEXT as UI_FR
from .ui_ar import TEXT as UI_AR
UI = {"en": UI_EN, "fr": UI_FR, "ar": UI_AR}
for _code in CATALOGS:
    CATALOGS[_code].update(UI[_code])

from .access_en import TEXT as ACCESS_EN
from .access_fr import TEXT as ACCESS_FR
from .access_ar import TEXT as ACCESS_AR
for _code, _text in {'en':ACCESS_EN,'fr':ACCESS_FR,'ar':ACCESS_AR}.items():
    CATALOGS[_code].update(_text)

for _code, _copy in {
    'en': {'ui.account_scope': 'Your account determines your center and permissions. To use another center, sign out and use an account assigned to it. Ask your manager for access or a password reset.', 'ui.signin_user': 'Email or username'},
    'fr': {'ui.account_scope': 'Votre compte détermine votre centre et vos droits. Pour accéder à un autre centre, déconnectez-vous et utilisez un compte qui lui est associé. Contactez votre responsable pour obtenir un accès ou réinitialiser votre mot de passe.', 'ui.signin_user': 'E-mail ou identifiant'},
    'ar': {'ui.account_scope': 'يحدد حسابك المركز والصلاحيات. لاستخدام مركز آخر، سجّل الخروج واستخدم حسابًا تابعًا له. تواصل مع المدير للحصول على صلاحية الدخول أو إعادة تعيين كلمة المرور.', 'ui.signin_user': 'البريد الإلكتروني أو اسم المستخدم'},
}.items():
    CATALOGS[_code].update(_copy)
