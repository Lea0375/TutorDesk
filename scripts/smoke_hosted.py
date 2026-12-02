"""TD-31: verify hosted staff + family sign-in and the billing-service connection.

Uses dedicated demo accounts supplied privately via environment variables. Prints
only check results, never credentials, tokens, form bodies or response contents.
"""
import argparse
from http.cookiejar import CookieJar
from html.parser import HTMLParser
import os
from urllib.parse import urlencode, urlsplit
from urllib.request import build_opener, HTTPCookieProcessor, Request


class CSRFParser(HTMLParser):
    token=None
    def handle_starttag(self,tag,attrs):
        values=dict(attrs)
        if tag=='input' and values.get('name')=='csrf':self.token=values.get('value')


def verify(base,username,password,family=False):
    opener=build_opener(HTTPCookieProcessor(CookieJar()))
    login='/family/login' if family else '/login'
    def fetch(path,data=None):
        with opener.open(Request(base+path,data=urlencode(data).encode() if data else None),timeout=30) as response:
            return response.status,response.geturl(),response.read().decode()
    status,_,_=fetch('/health/ready');assert status==200,'Database readiness failed'
    _,_,html=fetch(login);parser=CSRFParser();parser.feed(html);assert parser.token,'Sign-in form missing'
    _,destination,html=fetch(login,dict(csrf=parser.token,username=username,password=password))
    target='/family/' if family else '/workspace'
    assert urlsplit(destination).path==target,'Demo sign-in failed'
    if not family:
        status,_,html=fetch('/billing')
        assert status==200 and 'data-billing-unavailable' not in html,'Billing connection failed'
        status,_,_=fetch('/classes');assert status==200,'Classes unavailable'
    else:
        assert 'data-child=' in html,'Family demo has no child records'
    _,_,html=fetch(target);parser=CSRFParser();parser.feed(html)
    assert parser.token,'Sign-out form missing'
    fetch('/family/logout' if family else '/logout',{'csrf':parser.token})
    _,destination,_=fetch(target)
    assert urlsplit(destination).path==login,'Sign-out did not close access'


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('url');args=p.parse_args()
    base=args.url.rstrip('/');parsed=urlsplit(base)
    if parsed.scheme!='https' or parsed.username or parsed.password or parsed.query or parsed.fragment:
        p.error('Use an HTTPS base URL without credentials or query parameters.')
    password=os.getenv('TUTORDESK_DEMO_PASSWORD','')
    staff=os.getenv('DEMO_STAFF_LOGIN','jounieh.staff1@demo.tutordesk.test')
    parent=os.getenv('DEMO_FAMILY_LOGIN','jounieh.family1@demo.tutordesk.test')
    if not password:p.error('Set TUTORDESK_DEMO_PASSWORD privately.')
    try:
        verify(base,staff,password)
        print('PASS: hosted manager sign-in, database, classes, billing and sign-out')
        verify(base,parent,password,True)
        print('PASS: hosted family sign-in, children and sign-out')
    except Exception:
        raise SystemExit('Hosted smoke check failed. Inspect host logs privately; no response data or credentials were printed.') from None


if __name__=='__main__':main()
