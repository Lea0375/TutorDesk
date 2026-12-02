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
