"""Print a sign-in token for local testing, until the Identity service issues real ones.

Usage: python scripts/dev_token.py <center_id> [role]   (role: owner, manager, billing, attendance)
Needs TUTORDESK_JWT_SECRET, the same one the service uses.
"""
import os
import sys
import time
import uuid

import jwt

center = sys.argv[1] if len(sys.argv) > 1 else sys.exit(__doc__)
role = sys.argv[2] if len(sys.argv) > 2 else 'billing'
secret = os.environ.get('TUTORDESK_JWT_SECRET') or sys.exit('Missing TUTORDESK_JWT_SECRET')
now = int(time.time())
print(jwt.encode({'sub': str(uuid.uuid4()), 'center_id': center, 'role': role,
                  'iss': 'tutordesk-identity', 'iat': now, 'exp': now + 8 * 3600},
                 secret, algorithm='HS256'))
