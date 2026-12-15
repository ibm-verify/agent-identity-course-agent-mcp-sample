// Copyright IBM Corp. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0
// Rendered with approved deployment identifiers by prepare.py.
// RC2 uses rctx and client.client_id. Legacy globals remain supported.
var uc2RC2 = typeof rctx !== 'undefined' && rctx;
var uc2Context = uc2RC2 ? rctx :
  (typeof requestContext !== 'undefined' && requestContext ? requestContext : {});
var uc2Subject = uc2RC2 ? uc2Context.subject_token : (uc2Context.subject_token || (typeof subject_token !== 'undefined' ? subject_token : null));
var uc2Actor = uc2RC2 ? uc2Context.actor_token : (uc2Context.actor_token || (typeof actor_token !== 'undefined' ? actor_token : null));
var uc2ClientId = typeof client !== 'undefined' && client ? (client.client_id || client.id) : null;
function scopes(v) {
  return Array.isArray(v) ? v : (typeof v === 'string' && v.trim() ? v.trim().split(/\s+/) : []);
}
function one(v, x) { var a = scopes(v); return a.length === 1 && a[0] === x; }
function sameUsername(a, b) {
  return typeof a === 'string' && typeof b === 'string' &&
    (a === b || (/^[\x00-\x7F]+$/.test(a) && /^[\x00-\x7F]+$/.test(b) && a.toLowerCase() === b.toLowerCase()));
}
function keys(v, expectedKeys, metadata) {
  if (!v || typeof v !== 'object' || Array.isArray(v)) return false;
  if (metadata) {
    if (Object.prototype.hasOwnProperty.call(v, 'approvalMode') && v.approvalMode !== 'auto_grant') return false;
    if (Object.prototype.hasOwnProperty.call(v, 'required') && typeof v.required !== 'boolean') return false;
    if (Object.prototype.hasOwnProperty.call(v, '___id___') && typeof v.___id___ !== 'string') return false;
  }
  return Object.keys(v).filter(function(k) {
    return !metadata || ['___id___','approvalMode','required'].indexOf(k) < 0;
  }).sort().join(',') === expectedKeys;
}
function exactScopes(v, required) {
  var a = scopes(v); return a.length === required.length && required.every(function(x) { return a.indexOf(x) >= 0; });
}
function requiredScope(ds) {
  if (!Array.isArray(ds) || ds.length !== 1) return null;
  var d = ds[0], o = d && d.operationDetails;
  if (!keys(d, 'courseId,operationDetails,type', true) || d.type !== expected.adt ||
      !keys(o, 'action,affectedPerson,creator,downstreamSystem,loggedInSubject,resource,targetSystem,toolName', false) ||
      o.creator !== expected.agent || o.targetSystem !== expected.audience || o.resource !== 'mcp-tool' ||
      o.downstreamSystem !== 'course-api' || o.toolName !== o.action ||
      typeof o.affectedPerson !== 'string' || !o.affectedPerson || typeof o.loggedInSubject !== 'string' || !o.loggedInSubject) return null;
  if (o.action === 'enroll_course') return ['SEC-301','GEN-101','GOV-301'].indexOf(d.courseId) >= 0 ? ['mcp.tools.invoke','course.enroll'] : null;
  if (d.courseId !== 'ALL') return null;
  if (o.action === 'list_available_courses' || o.action === 'list_enrolled_courses') return ['mcp.tools.invoke','course.read'];
  if (o.action === 'delete_course_history') return ['mcp.tools.invoke'];
  return null;
}
function authorized(s) {
  if (!s || !uc2Subject || !uc2Actor) return false;
  var u = uc2Subject.sub, o = uc2Context.authorization_details[0].operationDetails;
  var aud = Array.isArray(uc2Subject.aud) ? uc2Subject.aud : [uc2Subject.aud];
  return typeof u === 'string' && Object.prototype.hasOwnProperty.call(expected.users,u) && sameUsername(expected.users[u],o.loggedInSubject) &&
    uc2Subject.iss === expected.humanIssuer && aud.indexOf(expected.humanClient) >= 0 && uc2Subject.may_act && uc2Subject.may_act.sub === expected.agent &&
    s.every(function(x) { return scopes(uc2Subject.scope).indexOf(x) >= 0; }) &&
    uc2Actor.iss === expected.iaiIssuer && uc2Actor.sub === expected.agent && uc2Actor.client_id === expected.actorClient &&
    uc2ClientId === expected.taskClient && one(uc2Context.grant_type,expected.grant) && exactScopes(uc2Context.scope,s) &&
    (typeof uc2Context.audience === 'undefined' || one(uc2Context.audience,expected.audience)) &&
    (o.action !== 'enroll_course' || o.affectedPerson === o.loggedInSubject);
}
