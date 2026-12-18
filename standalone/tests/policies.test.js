// Run with node standalone/tests/policies.test.js (no npm dependencies).
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const path = require('node:path');
const dir = path.join(__dirname, '../policies');
const source = name => fs.readFileSync(path.join(dir, name+'.js'),'utf8');
const expected = {users:{'human-1':'scott'},agent:'agent-1',humanIssuer:'https://verify.example/oauth2',humanClient:'human-client',iaiIssuer:'https://iai.example/oauth2',actorClient:'identity-agent-1',taskClient:'task-agent-1',grant:'urn:ietf:params:oauth:grant-type:token-exchange',adt:'urn:ibm:demo:verify:mcp_tool_action',audience:'course-mcp-server'};
const rar = action => ({type:expected.adt,courseId:action==='enroll_course'?'SEC-301':'ALL',operationDetails:{creator:expected.agent,affectedPerson:'scott',loggedInSubject:'scott',action,targetSystem:'course-mcp-server',resource:'mcp-tool',toolName:action,downstreamSystem:'course-api'}});
function context(action='list_available_courses') {
  return {expected,subject_token:{sub:'human-1',iss:expected.humanIssuer,aud:[expected.humanClient],may_act:{sub:expected.agent},scope:'openid profile mcp.tools.invoke course.read course.enroll'},actor_token:{sub:expected.agent,iss:expected.iaiIssuer,client_id:expected.actorClient},client:{id:expected.taskClient},requestContext:{grant_type:[expected.grant],scope:action==='delete_course_history'?['mcp.tools.invoke']:['mcp.tools.invoke',action==='enroll_course'?'course.enroll':'course.read'],authorization_details:[rar(action)]},outputData:{}};
}
function evaluate(c) {
  vm.runInNewContext(source('common')+'\n'+source('enrichment'),c);
  const items=c.outputData.consentItems;
  c.consentItems=items; c.outputData={};
  vm.runInNewContext(source('common')+'\n'+source('access'),c);
  return {items,decision:c.outputData.decision};
}
let count=0;
for (const a of ['list_available_courses','list_enrolled_courses','enroll_course','delete_course_history']) {
  const c=context(a),r=evaluate(c); assert.equal(r.decision,'allow'); assert.equal(r.items[0].scope,c.requestContext.scope[0]); assert.equal(r.items[0].approvalMode,"auto_grant"); assert.equal(r.items.length,c.requestContext.scope.length+1); count++;
}
const cross=context('list_enrolled_courses'); cross.requestContext.authorization_details[0].operationDetails.affectedPerson='rick'; assert.equal(evaluate(cross).decision,'allow'); count++;
const internal=context(); internal.requestContext.authorization_details[0].___id___='runtime'; assert.equal(evaluate(internal).decision,'allow'); count++;
for(const [label,mutate] of Object.entries({
  'scope escalation':c=>c.requestContext.scope.push('course.enroll'), 'wrong scope':c=>c.requestContext.scope=['course.enroll'], 'no scope':c=>c.requestContext.scope=[], 'no actor':c=>delete c.actor_token, 'wrong actor':c=>c.actor_token.sub='other', 'wrong client':c=>c.client.id='other', 'wrong human audience':c=>c.subject_token.aud=['other'], 'no may_act':c=>delete c.subject_token.may_act, 'wrong human':c=>c.subject_token.sub='other', 'subject lacks scope':c=>c.subject_token.scope='openid', 'no RAR':c=>delete c.requestContext.authorization_details, 'multiple RAR':c=>c.requestContext.authorization_details.push(rar('enroll_course')), 'wrong creator':c=>c.requestContext.authorization_details[0].operationDetails.creator='other', 'unexpected property':c=>c.requestContext.authorization_details[0].evil=true, 'wrong target':c=>c.requestContext.authorization_details[0].operationDetails.targetSystem='other', 'spoof human label':c=>c.requestContext.authorization_details[0].operationDetails.loggedInSubject='rick', 'delete privilege':c=>{c.requestContext.authorization_details=[rar('delete_course_history')];c.requestContext.scope=['mcp.tools.invoke','course.delete'];}, 'cross enrollment':c=>{c.requestContext.authorization_details=[rar('enroll_course')];c.requestContext.scope=['mcp.tools.invoke','course.enroll'];c.requestContext.authorization_details[0].operationDetails.affectedPerson='rick';}, 'wrong tool':c=>c.requestContext.authorization_details[0].operationDetails.toolName='enroll_course', 'wrong downstream':c=>c.requestContext.authorization_details[0].operationDetails.downstreamSystem='other', 'unknown course':c=>{c.requestContext.authorization_details=[rar('enroll_course')];c.requestContext.scope=['course.enroll'];c.requestContext.authorization_details[0].courseId='UNKNOWN';}
})) { const c=context(); mutate(c); const r=evaluate(c); assert.equal(r.decision,'deny',label); assert.equal(r.items.length,0,label); count++; }
function rc2(action='list_available_courses') {
  const c=context(action); c.rctx={...c.requestContext,subject_token:c.subject_token,actor_token:c.actor_token};
  c.client={client_id:expected.taskClient}; delete c.requestContext; delete c.subject_token; delete c.actor_token; return c;
}
for(const action of ['list_available_courses','list_enrolled_courses','enroll_course','delete_course_history']) { assert.equal(evaluate(rc2(action)).decision,'allow'); count++; }
for(const [label,mutate] of Object.entries({
 'scalar representations':c=>{c.rctx.grant_type=expected.grant;c.rctx.scope='mcp.tools.invoke course.read';c.rctx.audience=expected.audience;c.rctx.subject_token.aud=expected.humanClient;},
 'metadata':c=>Object.assign(c.rctx.authorization_details[0],{___id___:'id',approvalMode:'auto_grant',required:true}),
 'case variant':c=>{c.rctx.authorization_details[0].operationDetails.loggedInSubject='Scott';c.rctx.authorization_details[0].operationDetails.affectedPerson='Scott';}
})) {const c=rc2();mutate(c);assert.equal(evaluate(c).decision,'allow',label);count++;}
for(const [label,mutate] of Object.entries({
 'wrong audience':c=>c.rctx.audience='other','wrong subject id case':c=>c.rctx.subject_token.sub='HUMAN-1',
 'missing actor':c=>delete c.rctx.actor_token,'wrong client':c=>c.client.client_id='wrong',
 'approval mode':c=>c.rctx.authorization_details[0].approvalMode='manual',
 'invalid required':c=>c.rctx.authorization_details[0].required='true',
 'unknown metadata':c=>c.rctx.authorization_details[0].unknown=true,
 'nested metadata':c=>c.rctx.authorization_details[0].operationDetails.___id___='x',
 'duplicate scope':c=>c.rctx.scope=['mcp.tools.invoke','mcp.tools.invoke']
})) {const c=rc2();mutate(c);assert.equal(evaluate(c).decision,'deny',label);count++;}
for(const mutate of [items=>items[0].scope='course.delete',items=>items[0].extra=true,items=>items[0].approvalMode='manual',items=>items[2].operationDetails={...items[2].operationDetails,toolName:'enroll_course'}]) {
 const c=rc2();vm.runInNewContext(source('common')+'\n'+source('enrichment'),c);c.consentItems=JSON.parse(JSON.stringify(c.outputData.consentItems));mutate(c.consentItems);c.outputData={};vm.runInNewContext(source('common')+'\n'+source('access'),c);assert.equal(c.outputData.decision,'deny');count++;
}
console.log(`PASS: ${count} JavaScript policy scenarios (simulated rule globals; not AIS runtime)`);
