# Copyright IBM Corp. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""Offline regression tests; no IAI, Verify or live MCP token endpoint is contacted."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import ssl
import subprocess
import sys
import tempfile
import unittest
import importlib.util

ROOT = Path(__file__).resolve().parents[2]

class Regression(unittest.TestCase):
    def test_shared_files_unchanged(self):
        manifest = json.loads((ROOT/'standalone/tests/shared-sha256.json').read_text())
        for file, digest in manifest.items():
            self.assertEqual(hashlib.sha256((ROOT/file).read_bytes()).hexdigest(), digest, file)

    def test_scope_and_case_readback(self):
        from standalone.prepare import read_scopes, same_rule_source
        scopes = {'mcp.tools.invoke','course.read','course.enroll'}
        self.assertEqual(read_scopes({'scope':'mcp.tools.invoke course.read course.enroll'}), scopes)
        self.assertEqual(read_scopes({'scopes':list(scopes)}), scopes)
        with self.assertRaises(RuntimeError):
            read_scopes({'scope':'course.read','scopes':['course.enroll']})
        def rule(uid,label,body='outputData.decision="deny";'):
            return 'var expected = '+json.dumps({'users':{uid:label},'agent':'agent'})+';\n'+body
        self.assertTrue(same_rule_source(rule('human','Scott'),rule('human','scott')))
        self.assertFalse(same_rule_source(rule('human','Scott'),rule('HUMAN','scott')))
        self.assertFalse(same_rule_source(rule('human','Scott'),rule('human','rick')))
        self.assertFalse(same_rule_source(rule('human','Scott'),rule('human','Scott','outputData.decision="allow";')))

    def test_saas_default_profile(self):
        env=dict(os.environ); env.pop('IAI_DEPLOYMENT',None)
        code='import config, verify_oauth, token_utils; assert config.deployment == "saas"; assert token_utils.deployment == "saas"; assert verify_oauth.TOKEN_ENDPOINT == (config.settings.token_endpoint or f"{config.settings.verify_issuer}/token")'
        r=subprocess.run([sys.executable,'-c',code],cwd=ROOT,env=env,capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stderr)

    def test_saas_application_import_when_sdk_installed(self):
        if importlib.util.find_spec('mcp') is None:
            self.skipTest('MCP SDK is not installed; install standalone requirements')
        env=dict(os.environ); env.pop('IAI_DEPLOYMENT',None)
        r=subprocess.run([sys.executable,'-c','import app, verify_oauth, config; assert config.deployment == "saas" and app.token_exchange is verify_oauth.token_exchange and app.get_actor_token is verify_oauth.get_actor_token'],cwd=ROOT,env=env,capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stderr)

    def test_invalid_profile_rejected(self):
        r=subprocess.run([sys.executable,'-c','import config'],cwd=ROOT,env={**os.environ,'IAI_DEPLOYMENT':'typo'},capture_output=True,text=True)
        self.assertNotEqual(r.returncode,0)

    def test_mocked_signed_token_and_gateway(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td)
            for p in ROOT.glob('*.py'): shutil.copy(p,d/p.name)
            for name in ('.env.example','.env.standalone.example','standalone'):
                p=ROOT/name
                if p.is_dir(): shutil.copytree(p,d/name,ignore=shutil.ignore_patterns('__pycache__'))
                else: shutil.copy(p,d/name)
            ca=ssl.get_default_verify_paths().cafile
            if not ca:
                import certifi
                ca=certifi.where()
            values={'VERIFY_ISSUER':'https://verify.example/oauth2','VERIFY_AUTHORIZATION_ENDPOINT':'https://verify.example/oauth2/authorize','VERIFY_TOKEN_ENDPOINT':'https://verify.example/oauth2/token','VERIFY_JWKS_URI':'https://verify.example/oauth2/jwks','VERIFY_INTROSPECTION_ENDPOINT':'https://verify.example/oauth2/introspect','SUBJECT_CLIENT_ID':'human-client','SUBJECT_CLIENT_SECRET':'example-secret','SUBJECT_REDIRECT_URI':'http://localhost:8000/callback','SUBJECT_SCOPES':'openid profile email mcp.tools.invoke course.read course.enroll','APP_BASE_URL':'http://localhost:8000','AGENT_ID':'agent','ACTOR_CLIENT_ID':'identity-agent','ACTOR_CLIENT_SECRET':'a'*64,'STS_CLIENT_ID':'task-agent','STS_CLIENT_SECRET':'b'*64,'VERIFY_MANAGEMENT_CLIENT_ID':'read','VERIFY_MANAGEMENT_CLIENT_SECRET':'example-read-secret','IAI_ISSUER':'https://iai.example/oauth2','IAI_TOKEN_ENDPOINT':'https://iai.example/oauth2/token','IAI_JWKS_URI':'https://iai.example/oauth2/jwks','IAI_INTROSPECTION_ENDPOINT':'https://iai.example/oauth2/introspect','IAI_CA_CERT':ca,'IAI_SUBJECT_TOKEN_TYPE':'urn:ibm:verify:human-jwt','IAI_ALLOWED_USERS_JSON':'{"human":"scott"}','SESSION_SECRET':'s'*64,'AGENT_ADT_TYPE':'urn:ibm:demo:verify:mcp_tool_action','COURSE_API_AUDIENCE':'course-api','STS_AUDIENCE':'course-mcp-server','MCP_AUDIENCE':'course-mcp-server','MCP_SERVER_NAME':'course-mcp-server','DOWNSTREAM_SYSTEM':'course-api','MCP_FORWARD_TO_COURSE_API':'false','USE_LLM':'false','ALLOW_LOCAL_UNSIGNED_JWT':'false'}
            (d/'.env.standalone.local').write_text('\n'.join(f"{k}='{v}'" for k,v in values.items()))
            (d/'.env').write_text('VERIFY_ISSUER=https://wrong.example/oauth2\nGEMINI_API_KEY=wrong\nUSE_LLM=true\n')
            env={**os.environ,'IAI_DEPLOYMENT':'standalone','VERIFY_TOKEN_ENDPOINT':'https://wrong.example/token','USE_LLM':'true','ENROLLMENT_DB_PATH':str(d/'test.sqlite3')}
            r=subprocess.run([sys.executable,'-c',MOCK],cwd=d,env=env,capture_output=True,text=True)
            self.assertEqual(r.returncode,0,r.stdout+'\n'+r.stderr)

MOCK=r'''
import asyncio, time, json, os
from unittest.mock import patch, AsyncMock, MagicMock
from types import SimpleNamespace
from cryptography.hazmat.primitives.asymmetric import rsa
import jwt
from config import settings, deployment
from standalone import oauth
from standalone.environment import canonical_username
from rar_builder import build_agent_authorization_details
import mcp_gateway as gateway
assert deployment=='standalone' and settings.token_endpoint=='https://verify.example/oauth2/token' and not settings.use_llm and not settings.gemini_api_key
assert canonical_username('human','Scott')=='scott'
assert canonical_username('human','SCOTT')=='scott'
for u,v in [('Human','scott'),('human','rick')]:
    try: canonical_username(u,v); raise AssertionError('bad identity accepted')
    except PermissionError: pass
key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
keys=SimpleNamespace(get_signing_key_from_jwt=lambda t:SimpleNamespace(key=key.public_key()))
def rar(action,course='ALL',affected='scott'):
    return [build_agent_authorization_details('agent',affected,action,'course-mcp-server','mcp-tool',course,'scott',action,'course-api')]
def claims(action,course='ALL',affected='scott'):
    return {'iss':oauth.ISSUER,'sub':'human','exp':int(time.time())+300,'aud':['course-mcp-server','task-agent'],'client_id':'task-agent','act':{'sub':'agent'},'scope':' '.join(sorted(oauth.required_scopes(action))),'authorization_details':rar(action,course,affected)}

def run(c,action,course='ALL',target='scott',active=True,metadata=False):
    signed=jwt.encode(c,key,algorithm='RS256')
    intro={**c,'active':active}
    if metadata: intro['authorization_details']=[{**c['authorization_details'][0],'___id___':'runtime','approvalMode':'auto_grant','required':True}]
    response=MagicMock();response.json.return_value=intro
    client=MagicMock();client.__enter__.return_value.post.return_value=response
    with patch.object(oauth,'IAI_KEYS',keys), patch.object(oauth.httpx,'Client',return_value=client):
        return gateway.invoke_mcp_tool(delegated_token=signed,tool_name=action,course_id=course,requested_subject=target,logged_in_subject='scott')

assert run(claims('list_available_courses'),'list_available_courses',metadata=True)['http_status']==200
assert run(claims('enroll_course','SEC-301'),'enroll_course','SEC-301')['http_status']==200
out=run(claims('list_enrolled_courses'),'list_enrolled_courses'); assert out['http_status']==200 and any(x['id']=='SEC-301' for x in out['enrolled_courses'])
assert run(claims('list_enrolled_courses',affected='rick'),'list_enrolled_courses',target='rick')['http_status']==403
assert run(claims('delete_course_history'),'delete_course_history')['http_status']==403
assert run(claims('list_available_courses'),'list_available_courses',active=False)['http_status']==401
assert run(claims('enroll_course','SEC-301'),'enroll_course','GEN-101')['http_status']==403
for change in ({'scope':'mcp.tools.invoke course.read course.enroll'},{'sub':'wrong'},{'act':{'sub':'wrong'}},{'client_id':'wrong'},{'aud':['other']},{'iss':'wrong'}):
    assert run({**claims('list_available_courses'),**change},'list_available_courses')['http_status']==401
for extra in ({'approvalMode':'manual'},{'required':'true'},{'unknown':1}):
    c=claims('list_available_courses');c['authorization_details'][0].update(extra)
    assert run(c,'list_available_courses')['http_status']==401
async def main():
    with patch.object(oauth,'post_iai',AsyncMock(return_value={'access_token':'test-token'})) as post:
        for a in ('list_available_courses','enroll_course','delete_course_history'):
            await oauth.token_exchange('subject','actor',rar(a,'SEC-301' if a=='enroll_course' else 'ALL'))
            endpoint,cid,secret,data=post.call_args.args
            assert endpoint==oauth.TOKEN_ENDPOINT and cid=='task-agent' and data['audience']=='course-mcp-server' and set(data['scope'].split())==oauth.required_scopes(a)
asyncio.run(main())
'''

if __name__=='__main__': unittest.main()
