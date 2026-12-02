"""Sign-in token check. The Identity service issues the token (HS256, shared secret)."""
from functools import wraps
import uuid

from flask import current_app, g, request
import jwt


def require_role(*roles):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            header = request.headers.get('Authorization', '')
            if not header.startswith('Bearer '):
                return {'error': 'sign-in required'}, 401
            try:
                claims = jwt.decode(header[7:], current_app.config['JWT_SECRET'], algorithms=['HS256'],
                                    options={'require': ['exp', 'sub', 'center_id', 'role']})
                g.center_id = uuid.UUID(claims['center_id'])
                g.family_id = uuid.UUID(claims['family_id']) if claims.get('role') == 'family' else None
            except (jwt.PyJWTError, ValueError, TypeError, KeyError):
                return {'error': 'sign-in required'}, 401
            if claims['role'] not in roles:
                return {'error': 'your role cannot do this'}, 403
            g.staff_id = str(claims['sub'])
            g.role = claims['role']
            return view(*args, **kwargs)
        return wrapped
    return decorator

