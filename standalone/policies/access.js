// Independently validate the request and filtered consent items.
outputData.decision = 'deny'; outputData.error = 'UC2 task authorization denied';
var s = requiredScope(uc2Context.authorization_details);
if (authorized(s) && typeof consentItems !== 'undefined' && Array.isArray(consentItems) && consentItems.length === s.length + 1) {
  var granted = consentItems.filter(function(x) { return typeof x === 'string' || (keys(x,'scope,type',true) && x.type === 'oauth_scope'); }).map(function(x) { return typeof x === 'string' ? x : x.scope; });
  var details = consentItems.filter(function(x) { return keys(x,'courseId,operationDetails,type',true) && x.type === expected.adt; });
  if (exactScopes(granted,s) && details.length === 1) {
    var d = details[0], o = uc2Context.authorization_details[0];
    if (d.courseId === o.courseId && keys(d.operationDetails,'action,affectedPerson,creator,downstreamSystem,loggedInSubject,resource,targetSystem,toolName',false) &&
        Object.keys(o.operationDetails).every(function(k) { return d.operationDetails[k] === o.operationDetails[k]; })) outputData.decision = 'allow';
  }
}
