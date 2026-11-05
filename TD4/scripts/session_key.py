"""Create a private persistent development cookie key; never print it."""
import fcntl
import os
from pathlib import Path
import secrets
from dotenv import dotenv_values


def ensure_session_key(root):
    configured = os.environ.get('TUTORDESK_SECRET_KEY')
    if configured:
        if len(configured) < 32:
            raise ValueError('TUTORDESK_SECRET_KEY must be at least 32 random characters.')
        return
    path=Path(root)/'.env'
    fd=os.open(path,os.O_RDWR|os.O_CREAT,0o600)
    with os.fdopen(fd,'r+') as handle:
        fcntl.flock(handle,fcntl.LOCK_EX)
        stored=dotenv_values(stream=handle).get('TUTORDESK_SECRET_KEY')
        if stored:
            if len(stored)<32:
                raise ValueError('The configured session key is too short. Replace it with a random key of at least 32 characters.')
            os.environ['TUTORDESK_SECRET_KEY']=stored
        else:
            key=secrets.token_urlsafe(48)
            handle.seek(0,os.SEEK_END)
            handle.write('\nTUTORDESK_SECRET_KEY='+key+'\n')
            handle.flush()
            os.fchmod(handle.fileno(),0o600)
            os.environ['TUTORDESK_SECRET_KEY']=key
