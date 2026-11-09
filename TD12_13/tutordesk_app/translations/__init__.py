"""TD-12 translation catalogs. Python modules, so the package build includes them automatically."""
from .ar import TEXT as AR
from .en import TEXT as EN
from .fr import TEXT as FR

CATALOGS = {'en': EN, 'fr': FR, 'ar': AR}
