// Request enrichment: derive the exact MCP scope set and business RAR.
var s = requiredScope(uc2Context.authorization_details);
outputData.consentItems = [];
if (authorized(s)) {
  var d = uc2Context.authorization_details[0];
  outputData.consentItems = s.map(function(scope) { return {type:'oauth_scope',scope:scope,approvalMode:'auto_grant'}; });
  outputData.consentItems.push({type:d.type,courseId:d.courseId,operationDetails:d.operationDetails,approvalMode:'auto_grant'});
}
