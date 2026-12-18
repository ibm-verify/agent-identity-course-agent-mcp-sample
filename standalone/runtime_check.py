# Copyright IBM Corp. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""Optional browser-assisted live OAuth checks; no course enrollment or token files."""
import argparse
import asyncio
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from types import SimpleNamespace
from urllib.parse import urlsplit, parse_qs
import httpx

from config import settings, deployment
if deployment != 'standalone':
    raise SystemExit('Set IAI_DEPLOYMENT=standalone')
from standalone import oauth
from rar_builder import build_agent_authorization_details
from token_utils import verify_id_token


def browser_callback(url):
    redirect = urlsplit(settings.subject_redirect_uri)
    if redirect.scheme != 'http' or redirect.hostname not in ('localhost','127.0.0.1') or not redirect.port:
        raise RuntimeError('Live checker requires an HTTP loopback redirect URI with a port')
    result = {}
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args): pass
        def do_GET(self):
            parsed=urlsplit(self.path)
            if parsed.path != redirect.path:
                self.send_error(404); return
            result.update({k:v[0] for k,v in parse_qs(parsed.query).items()})
            self.send_response(200); self.send_header('Content-Type','text/plain'); self.end_headers()
            self.wfile.write(b'Authorization callback received. Return to the terminal.')
    with HTTPServer(('127.0.0.1',redirect.port),Handler) as server:
        server.timeout=180
        print('Open this URL in a browser and sign in with the approved user:\n'+url,flush=True)
        server.handle_request()
    if not result.get('code') or not result.get('state'):
        raise RuntimeError('No successful authorization callback; confirm entitlement and redirect URI')
    return result


async def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--positive-only", action="store_true", help="Check permitted operations only; no enrollment writes")
    args=parser.parse_args()
    request=SimpleNamespace(session={})
    cb=browser_callback(oauth.build_login_url(request))
    human=await oauth.exchange_auth_code(request,cb['code'],cb['state'])
    ids=verify_id_token(human['id_token'],request.session['oauth_nonce'])
    subject=human['access_token']
    await oauth.validate_human_session(subject,ids)
    print('PASS: human JWT and delegation')
    name=oauth.canonical_username(ids['sub'], ids.get('preferred_username') or ids.get('email') or ids['sub'])
    actor=(await oauth.get_actor_token())['access_token']
    print('PASS: actor JWT identity')
    from mcp_client import call_mcp_tool
    import os
    for action,course in [('list_available_courses','ALL'),('enroll_course','SEC-301'),('list_enrolled_courses','ALL'),('delete_course_history','ALL')]:
        if args.positive_only and action=='delete_course_history': continue
        rar=[build_agent_authorization_details(settings.agent_id,name,action,settings.mcp_server_name,'mcp-tool',course,name,action,settings.downstream_system)]
        result=await oauth.token_exchange(subject,actor,rar)
        token=result['access_token']; claims=await asyncio.to_thread(oauth.verify_mcp_token,token)
        if claims['sub']!=ids['sub'] or oauth.exact_details(claims['authorization_details'])!=oauth.exact_details(rar):
            raise PermissionError('Delegated subject or authorization details mismatch')
        print('PASS:',action, 'scope='+','.join(sorted(oauth.scopes(claims['scope']))))
        if action != 'enroll_course':
            out=await call_mcp_tool(delegated_token=token,tool_name=action,course_id=course,requested_subject=name,logged_in_subject=name)
            status=out.get('http_status')
            if (action=='delete_course_history' and status!=403) or (action!='delete_course_history' and status!=200): raise RuntimeError('Unexpected MCP result: '+str(status))
            print('PASS: MCP',action,status)
    if args.positive_only:
        print('PASS: UC2 positive OAuth/MCP checks. Validate enrollment in the UI.')
        return
    rar=[build_agent_authorization_details(settings.agent_id,name,'list_available_courses',settings.mcp_server_name,'mcp-tool','ALL',name,'list_available_courses',settings.downstream_system)]
    base={'grant_type':oauth.EXCHANGE,'subject_token':subject,'subject_token_type':os.environ['IAI_SUBJECT_TOKEN_TYPE'],'actor_token':actor,'actor_token_type':oauth.ACCESS_TYPE,'requested_token_type':oauth.ACCESS_TYPE,'scope':'mcp.tools.invoke course.read','audience':settings.mcp_audience,'authorization_details':json.dumps(rar)}
    async with httpx.AsyncClient(verify=oauth.TLS,timeout=30) as c:
        for label,change in [('expanded scope',{'scope':'mcp.tools.invoke course.read course.enroll'}),('delete scope',{'scope':'mcp.tools.invoke course.delete'}),('missing actor',{'actor_token':None}),('wrong audience',{'audience':'other'})]:
            r=await c.post(oauth.TOKEN_ENDPOINT,auth=(settings.sts_client_id,settings.sts_client_secret),data={k:v for k,v in {**base,**change}.items() if v is not None})
            if r.status_code not in (400,403) or r.json().get('access_token') or r.json().get('error')=='invalid_client': raise RuntimeError('Unexpected negative result: '+label)
            print('PASS:',label,r.status_code)
    print('PASS: UC2 live OAuth/MCP checks. Run enrollment and suspension in UI.')

if __name__=='__main__':
    try: asyncio.run(main())
    except Exception as exc: raise SystemExit(f'Live check stopped: {type(exc).__name__}: {exc}')
