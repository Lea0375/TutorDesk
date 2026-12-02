"""Validate account provisioning against Academic over HTTP, never its tables."""
import json
import os
import time
from urllib.request import Request,urlopen
from urllib.error import URLError, HTTPError
import jwt
import psycopg
from .wire import pack,unpack


def family_profile(actor,identity,secret):
    base=os.environ.get('ACADEMIC_URL','').rstrip('/')
    if not base:raise psycopg.OperationalError('Academic is not configured')
    token=jwt.encode({'sub':str(actor['id']),'center_id':str(actor['center_id']),
                      'role':'manager','exp':int(time.time())+60},secret,algorithm='HS256')
    req=Request(base+'/v1/families/family_profile',data=json.dumps({'args':pack([identity])}).encode(),
                headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'},method='POST')
    try:
        with urlopen(req,timeout=4) as response:
            return unpack(json.load(response)['result'])
    except (URLError,HTTPError,ValueError,KeyError):
        raise psycopg.OperationalError('Academic is unavailable') from None
