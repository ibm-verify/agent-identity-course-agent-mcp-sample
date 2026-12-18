## Cleanup and rollback

Stop the standalone application with Ctrl+C. **Skip cleanup if you intend to rerun the sample with the same resources.** To return to SaaS, unset `IAI_DEPLOYMENT` and follow the [original README](../README.md) using `.env`.

Only delete the dedicated UC2 resources after confirming they are not used elsewhere. Use the exact Agent ID saved in Step 3 of the [standalone guide](README.md). Never use an Agent ID belonging to another use case or a name search for deletion.

**C.1 — Verify cleanup target**

```bash
source "$HOME/iai-cli/connection.env"
unset IBM_AGENTID_SERVER IBM_AGENTID_TOKEN IBM_AGENTID_CONTEXT
ibm-agentid login -d "$IAI_LOGIN_FILE" --context "$IAI_CONTEXT" &&
ibm-agentid context use "$IAI_CONTEXT" &&
ibm-agentid get agents "${AGENT_ID:?}" -o json | jq '{id,displayName,status}'
```

**Expected:** Your dedicated UC2 Course Agent. Stop if the ID or name differs.

Verify both client associations and rules before removing anything. Check all other client and provider bindings with the administrator before deleting the rules; they must be unreferenced after the two dedicated clients are removed. If an object is already absent, confirm that independently; a connection or authentication error is not evidence of absence.

**C.2 — Inspect task-owned clients and rules**

```bash
for id in "identity-${AGENT_ID:?}" "task-${AGENT_ID:?}"; do
  ibm-agentid get clients "$id" -o json | jq '{client_id,extension:{entity_id:.extension.entity_id,entity_type:.extension.entity_type}}'
done
ibm-agentid get rules "uc2-enrich-$AGENT_ID" -o json | jq '{name,class}'
ibm-agentid get rules "uc2-access-$AGENT_ID" -o json | jq '{name,class}'
```

After confirming these resources are exclusively owned by this sample, delete the clients first, the two now-unreferenced rules, then the agent. Check `ibm-agentid delete rules --help` on your installed CLI before using the rule deletion commands. Each deletion asks for confirmation.

**C.3 — Delete dedicated resources**

```bash
ibm-agentid delete clients "task-${AGENT_ID:?}" &&
ibm-agentid delete clients "identity-${AGENT_ID:?}" &&
ibm-agentid delete rules "uc2-access-${AGENT_ID:?}" &&
ibm-agentid delete rules "uc2-enrich-${AGENT_ID:?}" &&
ibm-agentid delete agents "$AGENT_ID"
```

Verify that the dedicated objects are absent from fresh inventories. For paginated deployments also confirm exact-ID absence using the management API; a partial list is not definitive.

**C.4 — Verify cleanup**

```bash
if ibm-agentid get clients -o json > "$UC2_WORK/cleanup-clients.json" &&
   ibm-agentid get agents -o json > "$UC2_WORK/cleanup-agents.json" &&
   ibm-agentid get rules -o json > "$UC2_WORK/cleanup-rules.json" &&
   jq -e --arg a "${AGENT_ID:?}" 'type=="array" and all(.[];.client_id!=("identity-"+$a) and .client_id!=("task-"+$a))' "$UC2_WORK/cleanup-clients.json" >/dev/null &&
   jq -e --arg a "$AGENT_ID" 'type=="array" and all(.[];.id!=$a)' "$UC2_WORK/cleanup-agents.json" >/dev/null &&
   jq -e --arg a "$AGENT_ID" 'type=="array" and all(.[];.name!=("uc2-enrich-"+$a) and .name!=("uc2-access-"+$a))' "$UC2_WORK/cleanup-rules.json" >/dev/null; then
  echo 'PASS: UC2 resources absent from returned inventories.'
else
  echo 'FAIL: Cleanup incomplete or inventory unavailable.' >&2
  false
fi
```

Remove the dedicated Verify human application only if no other lab uses it. Retain the shared external JWT token type, ADT, directory connection, registry, signing keys and provider configuration. Retain `.env` and SaaS applications. Clear local variables and securely remove the private workspace and standalone environment file when no longer needed, using your approved secret disposal procedure. Removing files does not revoke already issued tokens.


## Repeat the use case

For a fresh run, retain the shared prerequisites and extract a new copy of the archive. Stop the application before manipulating any local database. If you want the original course enrollment state, restore `enrollments.sqlite3` from the pristine archive into the new directory; do not delete an unrelated database. Follow Step 2 of the [standalone guide](README.md), then register a new UC2 agent. Update only the dedicated standalone Verify human application's signed `may_act` to the new Agent ID, and generate new client credentials.
