# Copyright IBM Corp. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""Standalone identity integration. No IAI credentials are sent to Verify."""
import asyncio
import json
import os
import ssl
import time

import httpx
import jwt
from jwt import PyJWKClient

from config import settings
from standalone.environment import allowed_users, canonical_username
from verify_oauth import build_login_url, exchange_auth_code

ACCESS_TYPE = 'urn:ietf:params:oauth:token-type:access_token'
EXCHANGE = 'urn:ietf:params:oauth:grant-type:token-exchange'
ISSUER = os.environ['IAI_ISSUER'].rstrip('/')
TOKEN_ENDPOINT = os.environ['IAI_TOKEN_ENDPOINT']
TLS = ssl.create_default_context(cafile=os.path.expanduser(os.environ['IAI_CA_CERT']))
IAI_KEYS = PyJWKClient(os.environ['IAI_JWKS_URI'], ssl_context=TLS)
HUMAN_KEYS = PyJWKClient(settings.jwks_uri)


def scopes(value):
    if isinstance(value, list):
        return set(value)
    return set(value.split()) if isinstance(value, str) else set()


def exact_details(details):
    if not isinstance(details, list) or len(details) != 1 or not isinstance(details[0], dict):
        raise PermissionError('Expected exactly one authorization detail')
    d = details[0]
    if ('___id___' in d and not isinstance(d['___id___'], str)) or (
            'approvalMode' in d and d['approvalMode'] != 'auto_grant') or (
            'required' in d and not isinstance(d['required'], bool)):
        raise PermissionError('Unexpected authorization detail metadata')
    return [{k: v for k, v in d.items() if k not in ('___id___', 'approvalMode', 'required')}]


def verified_jwt(token, keys, issuer, audience=None):
    key = keys.get_signing_key_from_jwt(token).key
    return jwt.decode(token, key, algorithms=['RS256'], issuer=issuer, audience=audience,
                      options={'require': ['iss', 'sub', 'exp'], 'verify_aud': audience is not None})


async def validate_human_session(token, id_claims):
    claims = await asyncio.to_thread(verified_jwt, token, HUMAN_KEYS, settings.verify_issuer, settings.subject_client_id)
    subject = claims['sub']
    username = id_claims.get('preferred_username') or id_claims.get('email') or id_claims.get('sub')
    if id_claims.get('sub') != subject:
        raise PermissionError('Human subject or login identity is not approved')
    canonical_username(subject, username)
    may_act = claims.get('may_act')
    if not isinstance(may_act, dict) or may_act.get('sub') != settings.agent_id:
        raise PermissionError('Human access token does not authorize this agent')
    return claims


async def post_iai(endpoint, client_id, secret, data):
    async with httpx.AsyncClient(verify=TLS, timeout=30.0, follow_redirects=False) as client:
        response = await client.post(endpoint, data=data, auth=httpx.BasicAuth(client_id, secret))
    if response.status_code != 200:
        # Never expose token or credentials in diagnostics.
        raise RuntimeError(f'IAI request rejected (HTTP {response.status_code})')
    return response.json()


async def get_actor_token():
    # Identity-only client: no course authority is requested.
    result = await post_iai(TOKEN_ENDPOINT, settings.actor_client_id, settings.actor_client_secret,
                            {'grant_type': 'client_credentials'})
    claims = await asyncio.to_thread(verified_jwt, result['access_token'], IAI_KEYS, ISSUER)
    if claims['sub'] != settings.agent_id or claims.get('client_id') != settings.actor_client_id:
        raise PermissionError('Unexpected IAI actor identity or client')
    return result


async def token_exchange(subject_token, actor_token, authorization_details):
    detail = exact_details(authorization_details)[0]
    # The client requests the exact per-tool scope set as a hint; IAI independently derives and enforces it.
    action = detail['operationDetails']['action']
    scope = " ".join(sorted(required_scopes(action)))
    result = await post_iai(TOKEN_ENDPOINT, settings.sts_client_id, settings.sts_client_secret, {
        'grant_type': EXCHANGE, 'subject_token': subject_token,
        'subject_token_type': os.environ['IAI_SUBJECT_TOKEN_TYPE'], 'actor_token': actor_token,
        'actor_token_type': ACCESS_TYPE, 'requested_token_type': ACCESS_TYPE,
        'audience': settings.mcp_audience, 'scope': scope,
        'authorization_details': json.dumps(authorization_details),
    })
    if result.get('refresh_token'):
        raise PermissionError('Unexpected refresh token from task exchange')
    return result


def required_scopes(action):
    result = {'list_available_courses': {'mcp.tools.invoke','course.read'},
              'list_enrolled_courses': {'mcp.tools.invoke','course.read'},
              'enroll_course': {'mcp.tools.invoke','course.enroll'},
              'delete_course_history': {'mcp.tools.invoke'}}.get(action)
    if not result: raise PermissionError('Unsupported action')
    return result


def check_mcp_claims(claims):
    if claims.get('sub') not in allowed_users() or claims.get('client_id') != settings.sts_client_id or claims.get('iss') != ISSUER:
        raise PermissionError('Unexpected subject, task client or issuer')
    if not isinstance(claims.get('act'),dict) or claims['act'].get('sub') != settings.agent_id:
        raise PermissionError('Unexpected actor')
    if not isinstance(claims.get('exp'),(int,float)) or claims['exp'] <= time.time():
        raise PermissionError('Expired token')
    aud=claims.get('aud'); audiences=set(aud if isinstance(aud,list) else [aud])
    if settings.mcp_audience not in audiences or not audiences <= {settings.mcp_audience,settings.sts_client_id}:
        raise PermissionError('Unexpected audience')
    d=exact_details(claims.get('authorization_details'))[0]; op=d.get('operationDetails',{})
    if set(d) != {'type','courseId','operationDetails'} or d['type'] != settings.agent_adt_type or set(op) != {'action','affectedPerson','creator','downstreamSystem','loggedInSubject','resource','targetSystem','toolName'}:
        raise PermissionError('Unexpected RAR')
    if op['loggedInSubject'] != allowed_users()[claims['sub']] or op['creator'] != settings.agent_id or op['toolName'] != op['action'] or op['targetSystem'] != settings.mcp_server_name or op['resource'] != 'mcp-tool' or op['downstreamSystem'] != settings.downstream_system:
        raise PermissionError('Invalid RAR binding')
    if scopes(claims.get('scope')) != required_scopes(op['action']): raise PermissionError('Unexpected scope')
    return claims


def verify_mcp_token(token):
    claims=check_mcp_claims(verified_jwt(token,IAI_KEYS,ISSUER,settings.mcp_audience))
    with httpx.Client(verify=TLS,timeout=30,follow_redirects=False) as c:
        r=c.post(os.environ['IAI_INTROSPECTION_ENDPOINT'],auth=(settings.sts_client_id,settings.sts_client_secret),data={'token':token,'token_type_hint':'access_token'})
        r.raise_for_status(); active=r.json()
    if active.get('active') is not True: raise PermissionError('Inactive delegated token')
    check_mcp_claims(active)
    for k in ('sub','act','client_id','iss','exp'):
        if active.get(k)!=claims.get(k): raise PermissionError('JWT/introspection mismatch: '+k)
    if exact_details(active['authorization_details'])!=exact_details(claims['authorization_details']) or scopes(active['scope'])!=scopes(claims['scope']): raise PermissionError('JWT/introspection authorization mismatch')
    return claims
