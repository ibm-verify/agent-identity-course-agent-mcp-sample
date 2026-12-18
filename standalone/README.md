# Onboard & secure a conversational AI agent with MCP tool integration — standalone

This use case demonstrates how to onboard and secure a conversational AI agent that invokes course tools through the Model Context Protocol (MCP), using IBM Agent Identity standalone for agent identity and authorization and IBM Verify SaaS for human authentication and directory services.

**Outcome:** A signed-in user can view the course catalog, enroll in an approved course and view their own enrollments. The Course Agent obtains a delegated token for the specific MCP tool; the MCP gateway validates the token, requested operation and user before executing it. Attempts to invoke an unauthorized tool or access another user's course history are denied. The application uses local MCP execution over STDIO (`MCP_FORWARD_TO_COURSE_API=false`).

## Before you begin

Complete the following prerequisites before starting Step 1. Review the architecture and workflow below to understand how each component is used. Keep the IBM Verify SaaS credentials separate from the IAI agent credentials.

| Requirement | What to prepare and why | Where to configure or verify |
|---|---|---|
| IBM Agent Identity standalone | Running, licensed server; management/OAuth URL and trusted CA. The local Docker example uses `https://localhost:8436` for management and OAuth, and `https://localhost:8437` for health. | Deployment and installation documentation; Step 1.3 |
| IBM Agent Identity CLI 1.0.0 | Install the CLI for the installed server release, configure the administrative OAuth client, log in and save the named context, login file, CA and `connection.env`. | *Installing and configuring the IBM Agent Identity CLI* in the product documentation; Step 1.2 |
| IBM Verify SaaS tenant | Obtain the actual tenant base URL (without `/oauth2`), such as `https://your-tenant.verify.ibm.com`. It provides human authentication and the user directory. | Step 2.1.1 |
| Directory API client | Obtain the ID and secret of a Verify API client authorized to read users. This credential enables owner verification and application SCIM lookups. It is not the IAI Identity client or Task client. | [Creating API clients](https://www.ibm.com/docs/en/security-verify?topic=access-creating-api-clients), [Access entitlements](https://www.ibm.com/docs/en/security-verify?topic=access-entitlements); Step 2.5 |
| Human identities | Obtain the immutable SCIM ID of an active directory user who will own the agent and sign in to this use case. Know their login username (e.g. `scott`); ASCII case variants such as `Scott` are accepted. Identify a different existing directory user for the cross-user scenario. | IBM Verify directory; Steps 2.5 and 2.6 |
| IAI directory and registry | Compatible server connection with `get_users` and `user_by_id`, and strict owner validation. IAI uses these for owner and external human subject resolution. | Steps 2.1.3–2.3; [configure missing shared prerequisites](shared-prerequisites.md) if needed |
| IAI OAuth provider | RS256 JWT signing, published JWKS, Client Credentials and Token Exchange grants, and the correct directory connection. | Step 2.2; [configure missing shared prerequisites](shared-prerequisites.md) if needed |
| Local utilities | Bash, curl 7.76 or later, jq, OpenSSL and Python 3.10+ with venv. Use macOS/Linux or WSL on Windows. Node.js is optional for the offline rule tests. | Step 1.1.1 and Step 1.4 |
| Application port | Local port 8000 available; the human application uses callback `http://localhost:8000/callback`. | Steps 4, 7 and 8 |
| MCP runtime | Python MCP SDK is installed by Step 1.4; the app launches the local MCP server over STDIO using the same Python environment. No separately deployed MCP server or additional network port is needed. | Step 8.2 |
| Gemini (optional) | API key and an available model only if you enable the LLM intent classifier. The use case also supports deterministic parsing. | Step 8 |

**If you already have a compatible IAI directory connection, strict registry policy and OAuth signing configuration, do not recreate them. Verify them in Steps 2.1.3–2.3.** If any shared prerequisite is missing, complete the relevant section of [shared prerequisites](shared-prerequisites.md), then repeat Step 2. Do not overwrite existing shared settings.

### Resources created during this use case

A new UC2 agent (Step 3), a dedicated Verify human application (Step 4), and its standalone configuration (Step 5). Step 6 creates or reuses the external JWT token type, authorization details type (ADT), JavaScript rules and the IAI Identity and Task OAuth clients. You do not need to create these clients in advance. The Verify human application issues a signed RS256 access token with the verified SCIM `sub`, the subject client audience, MCP and course scopes and the `may_act` delegation claim for the registered IAI Agent ID. An introspection-only claim mapping is insufficient.

## Standalone architecture

![UC2 standalone architecture — human and agent identity, token exchange and protected MCP tools](images/uc2-standalone-architecture.png)

IBM Verify authenticates the human and provides directory information. IBM Agent Identity standalone registers the agent, issues its actor token and evaluates the Task client's delegated request using the MCP-specific ADT and JavaScript rules. The Course Agent application constructs the RAR and invokes the MCP server using its delegated token. The local MCP server verifies the IAI JWT, checks active introspection and enforces the tool, scope, actor, RAR and self-service policy before performing the course operation. The `downstreamSystem` field records `course-api` for business context; this standalone example executes the course tools locally, not by forwarding the token to a second resource server.

| Directory operation | Component performing the lookup | Purpose |
|---|---|---|
| Agent owner validation | IAI Agent Registry via server connection (`get_users`) | Validate the exact owner SCIM ID during registration. |
| Human subject resolution | IAI OAuth provider via user registry connection (`user_by_id`) | Resolve the external human subject during delegated authorization. |
| Named user in a prompt | Course Agent application directly calls IBM Verify SCIM (`/v2.0/Users`) | Resolve an actual directory username or email address before token exchange, using the Verify API client from `.env.standalone.local`. This is distinct from the IAI server connection. |

## Task workflow

```mermaid
flowchart LR
    A[Connect and verify prerequisites] --> B[Register dedicated UC2 agent]
    B --> C[Configure Verify human application]
    C --> D[Prepare standalone environment]
    D --> E[Configure trust, ADT, rules and clients]
    E --> F[Validate token exchange]
    F --> G[Run MCP course application]
```

## Understand the authorization flow

```mermaid
sequenceDiagram
    participant U as Human user
    participant A as Course Agent / MCP client
    participant V as IBM Verify SaaS
    participant I as IBM Agent Identity standalone
    participant M as Local MCP server and gateway
    U->>A: Sign in
    A->>V: Authorization Code + PKCE
    V-->>A: Signed human ID and access tokens
    U->>A: Course request
    opt Named user
        A->>V: SCIM user lookup
        V-->>A: Directory identity
    end
    A->>A: Classify intent and construct MCP RAR
    A->>I: Identity client credentials
    I-->>A: Actor JWT
    A->>I: Task client: subject + actor + RAR + exact scopes
    I->>I: Validate delegation, enrichment and access policy
    I-->>A: Delegated JWT or denial
    A->>M: MCP tools/call with delegated token
    M->>I: Verify signing key and active introspection
    I-->>M: Token status and claims
    M->>M: Enforce tool, course, scope and self-service
    M-->>A: Result or access denied
    A-->>U: Course response
```

## Step 1 — Connect and install application dependencies

From the extracted repository root, use Bash. Keep the root path available throughout the procedure. Run one numbered command block at a time in the same terminal; stop on unexpected output.

**1.1 — Open Bash**

```bash
bash
```

**1.1.1 — Verify required utilities**

```bash
if command -v ibm-agentid >/dev/null && command -v bash >/dev/null &&
   command -v curl >/dev/null && command -v jq >/dev/null &&
   command -v openssl >/dev/null && command -v python3 >/dev/null; then
  ibm-agentid --version
  python3 --version
  curl --version | head -n 1
  jq --version
  openssl version
  echo "PASS: Required commands are available."
else
  echo "FAIL: Install the missing prerequisite utilities." >&2
  false
fi
```

**Expected:** Installed utility versions and PASS. Confirm CLI 1.0.0 for the release, curl 7.76 or later and Python 3.10 or later.

### 1.1.2 — Prepare the trusted IAI certificate (if needed)

Follow the certificate-management steps in *Installing and configuring the IBM Agent Identity CLI* in the product documentation. The CLI login file and `connection.env` must reference the trusted certificate for the intended IAI deployment.

**Skip the following commands if you already have the correct certificate.** For the local Docker example only, where the server certificate is the configured trust certificate, identify the running AIS container:

```bash
docker ps --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}'
```

Replace `<container-name>` with its exact name. Copy the certificate to the CLI directory if it does not already exist:

```bash
mkdir -p "$HOME/iai-cli" &&
if [ -e "$HOME/iai-cli/iai-tls.crt" ]; then
  echo 'Certificate already exists; verify it matches this deployment before proceeding.'
else
  docker cp "<container-name>:/var/ais/certs/server.crt" \
    "$HOME/iai-cli/iai-tls.crt"
fi
```

For this local example, configure `IAI_CA_CERT` in `connection.env` and the CLI login file's `tls.ca_cert` to reference `$HOME/iai-cli/iai-tls.crt` (use the expanded absolute path in the login file). For a remote or CA-signed deployment, use the administrator-provided trusted CA or CA bundle instead. Do not overwrite an existing trusted certificate without verifying the intended deployment.

**Expected:** A readable trusted certificate at the configured path. Complete the CLI connection setup before Step 1.2.

**1.2 — Connect to IAI**

Navigate to the root of the cloned or extracted UC2 MCP course-agent repository, not its `standalone` subdirectory. If you are already in the repository root, skip the `cd` command. Otherwise replace the example path with the actual location on your machine.

```bash
cd "/path/to/your-UC2-repository"
```

Verify the repository root before saving `UC2_ROOT` and connecting to IAI. The directory may have a different name if you extracted a ZIP archive.

```bash
if [ -f "$PWD/standalone/prepare.py" ] && [ -f "$PWD/standalone/README.md" ] && [ -f "$PWD/.env.standalone.example" ]; then
  export UC2_ROOT="$PWD"
  printf 'PASS: Repository root: %s\n' "$UC2_ROOT"
else
  unset UC2_ROOT
  echo 'FAIL: Navigate to the UC2 MCP course-agent repository root.' >&2
  false
fi
```

Continue only after PASS.

```bash
test -f "${UC2_ROOT:?}/standalone/prepare.py" &&
source "$HOME/iai-cli/connection.env" &&
unset IBM_AGENTID_SERVER IBM_AGENTID_TOKEN IBM_AGENTID_CONTEXT &&
test -r "${IAI_LOGIN_FILE:?}" && test -r "${IAI_CA_CERT:?}" &&
ibm-agentid login -d "$IAI_LOGIN_FILE" --context "$IAI_CONTEXT" &&
ibm-agentid context use "$IAI_CONTEXT" &&
printf 'Deployment: %s; context: %s\n' "$IAI" "$IAI_CONTEXT"
```

**Expected:** Intended IAI deployment and context (e.g. `https://localhost:8436`, `iai-local`). If the file or context is missing, complete the CLI installation and connection setup before repeating Step 1.2. Do not continue if the server is wrong.

Check server health on the configured internal service endpoint, not the OAuth endpoint. Verify the trusted certificate from [Step 1.1.2 — Prepare the trusted IAI certificate](#112--prepare-the-trusted-iai-certificate-if-needed) and the `IAI_CA_CERT` loaded in Step 1.2. The following is the local Docker example. Replace the internal endpoint if the administrator configured a different address.

**1.3 — Check server health**

```bash
export IAI_INTERNAL=https://localhost:8437
curl --fail-with-body -sS --cacert "$IAI_CA_CERT" "$IAI_INTERNAL/healthcheck" | jq -e 'select(.status=="good")|{status,components:[.components[]|{name,status}]}'
```

**Expected:** `good`, with healthy database and cache components. If the internal endpoint is not exposed to the workstation, use the deployment administrator’s health check procedure; do not query `/healthcheck` on the management/OAuth port.

**1.4 — Install dependencies**

```bash
cd "$UC2_ROOT"
python3 -m venv .venv && source .venv/bin/activate &&
python -m pip install -r standalone/requirements.txt
```

**Expected:** Dependencies installed, including PyJWT and Jinja2 (already used by the published sample). The SaaS requirements file is untouched.

Create a private directory for provisioning diagnostics outside Git. All subsequent CLI commands should be run with this terminal/context.

**1.5 — Create private workspace**

```bash
umask 077
set -o pipefail
export UC2_WORK=$(mktemp -d "$HOME/iai-uc2.XXXXXXXX")
cd "$UC2_WORK"
printf 'Private workspace: %s\n' "$UC2_WORK"
```

**Expected:** A private workspace path. Do not upload its contents or real `.env.standalone.local`.

## Step 2 — Verify directory, signing and grants

Set the actual IBM Verify tenant URL and SCIM owner ID before checking the IAI configuration. Replace the quoted placeholders with the real values from the prerequisites before executing each block. Do not retain angle brackets. Non-secret values are set directly; only secrets are entered interactively.

**2.1.1 — Set the Verify directory URL**

```bash
export DIRECTORY_URL="<actual-HTTPS-Verify-tenant-URL>"
export DIRECTORY_URL="${DIRECTORY_URL%/}"
if python -c 'import sys; from urllib.parse import urlsplit; v=sys.argv[1]; u=urlsplit(v); sys.exit(not (u.scheme=="https" and u.hostname and u.path=="" and not any((u.username,u.password,u.query,u.fragment)) and not any(c in v for c in "<> "))) ' "$DIRECTORY_URL"; then
  printf 'PASS: Directory URL configured: %s\n' "$DIRECTORY_URL"
else
  echo 'FAIL: Enter the actual HTTPS Verify tenant URL, without /oauth2.' >&2
  false
fi
```

**Expected:** `PASS: Directory URL configured: https://your-tenant.verify.ibm.com` (your actual tenant URL).

**2.1.2 — Set the owner SCIM ID**

Obtain the ID from the IBM Verify directory user record or its SCIM response (`id`), not the display name or login name. The directory lookup in Step 2.5 verifies this value before agent registration.

```bash
export AGENT_OWNER="<actual-Verify-SCIM-user-id>"
export EXCHANGE_GRANT='urn:ietf:params:oauth:grant-type:token-exchange'
if python -c 'import sys,re; v=sys.argv[1]; sys.exit(not(v and not re.search(r"[;|`$\\<>\s]",v)))' "$AGENT_OWNER"; then
  printf 'PASS: Owner ID configured: %s\n' "$AGENT_OWNER"
else
  echo 'FAIL: Enter an actual SCIM ID, not a placeholder or username.' >&2
  false
fi
```

**Expected:** The supplied SCIM ID and a PASS message. This checks the input format; Step 2.5 checks the actual directory record.

**2.1.3 — Read registry configuration**

```bash
IAI_ADMIN_TOKEN=$(ibm-agentid login -d "$IAI_LOGIN_FILE" --no-save --print-token) &&
export IAI_ADMIN_TOKEN &&
REGISTRY_HTTP=$(curl -sS --cacert "$IAI_CA_CERT" \
  -H "Authorization: Bearer ${IAI_ADMIN_TOKEN:?}" \
  "$IAI/v1.0/config/registry" -o registry.json -w '%{http_code}') &&
printf 'Registry HTTP %s\n' "$REGISTRY_HTTP" &&
if [ "$REGISTRY_HTTP" = 200 ]; then jq '.ownerValidation' registry.json; else jq '{error,error_description}' registry.json; fi
```

**Expected:** HTTP 200 with `enforcement: strict`, the approved directory connection, and `searchType: get_users`. HTTP 404 with `CSINH2001E` and `Registry configuration not found.` (or `not_found` and `registry configuration has not been set`) means the registry has not been initialized. This is expected on a fresh installation. Complete [shared prerequisites, section A](shared-prerequisites.md#directory-connection-and-owner-policy) to initialize the registry, then repeat Steps 2.1.3–2.3. Stop on an unrelated error; do not change the API endpoint based on HTTP 404 alone.

Inspect the configured provider and published signing key. The default signing keystore and key may already be configured.

**2.2 — Read provider and JWKS**

```bash
ibm-agentid get oauth-providers default -o json > provider.json &&
jq '.token_settings | {access_token_type,signing_algorithm,signing_key_store,signing_key_label,grant_types,user_registry_connection,pre_mapping_rule_id}' provider.json &&
curl --fail-with-body -sS --cacert "$IAI_CA_CERT" "$IAI/oauth2/jwks" -o jwks.json &&
jq '{keys:[.keys[]|{kid,kty,alg}]}' jwks.json
```

**Expected:** JWT / RS256, both `client_credentials` and token-exchange grants, matching published signing key, and the approved `user_registry_connection`. Inspect any shared provider mapping; it must be guarded so that it does not modify unrelated UC2 tokens. Do not remove an existing shared mapping.

Verify both directory searches. **If the registry is not initialized or the directory connection is missing, skip this block until you complete [shared prerequisites, section A](shared-prerequisites.md#directory-connection-and-owner-policy).** Then repeat Steps 2.1.3–2.3.

**2.3 — Verify directory searches**

```bash
CONNECTION_NAME=$(jq -er '.ownerValidation.serverConnection' registry.json) &&
ibm-agentid get server-connections --name "$CONNECTION_NAME" -o json > connection.json &&
jq '{name,base_url:.http.base_url,searches:.http.searches}' connection.json &&
if jq -e --arg u "$DIRECTORY_URL" '(.http.base_url|sub("/$";""))==$u and .type=="http" and all([.http.searches.get_users,.http.searches.user_by_id][]; .method=="GET" and .path=="/v2.0/Users/{value}")' connection.json >/dev/null &&
   jq -e --arg n "$CONNECTION_NAME" '.ownerValidation.enforcement=="strict" and .ownerValidation.serverConnection==$n and .ownerValidation.searchType=="get_users"' registry.json >/dev/null &&
   jq -e --arg n "$CONNECTION_NAME" --arg g "$EXCHANGE_GRANT" --slurpfile j jwks.json '.token_settings as $t | $t.access_token_type=="jwt" and $t.signing_algorithm=="RS256" and ($t.signing_key_store//"")!="" and $t.user_registry_connection==$n and ($t.grant_types|index("client_credentials")!=null and index($g)!=null) and any($j[0].keys[]?;.kid==$t.signing_key_label and .kty=="RSA" and .alg=="RS256")' provider.json >/dev/null; then
  echo 'PASS: Directory, registry and OAuth provider are ready.'
else
  echo 'FAIL: Shared prerequisites do not match; complete the linked guide.' >&2
  false
fi
```

**Expected:** `PASS: Directory, registry and OAuth provider are ready.` The intended Verify tenant and GET searches `get_users` and `user_by_id` for `/v2.0/Users/{value}`. **Skip [shared prerequisite configuration](shared-prerequisites.md) if Steps 2.1.3–2.3 all match.** If any are missing, follow the linked procedure, then repeat Steps 2.1.3–2.3 before proceeding to Step 2.4.

Discover both authorization servers independently. `DIRECTORY_URL` must be the actual tenant URL set in Step 2.1.1. Do not interchange the endpoints.

**2.4 — Discover OAuth endpoints**

```bash
curl --fail-with-body -sS "${DIRECTORY_URL:?}/oauth2/.well-known/openid-configuration" -o verify-discovery.json &&
curl --fail-with-body -sS --cacert "$IAI_CA_CERT" "$IAI/oauth2/.well-known/openid-configuration" -o iai-discovery.json &&
jq '{issuer,authorization_endpoint,token_endpoint,jwks_uri,introspection_endpoint}' verify-discovery.json &&
jq '{issuer,token_endpoint,jwks_uri,introspection_endpoint}' iai-discovery.json
```

**Expected:** Two different issuers, each belonging to its configured server. Use these actual endpoints in Step 5. If IAI is reached by a different hostname, its CA, issuer and published metadata must agree with that hostname.

### Verify the human identity before registration

Use the approved Verify directory API client from the prerequisites. These are the credentials the Course Agent uses for named-user lookup; they may be different from those stored in the IAI server connection. Do not use the IAI Identity or Task client credentials here.

**2.5.1 — Enter the Verify directory API credentials**

```bash
export VERIFY_MANAGEMENT_CLIENT_ID="<actual-Verify-directory-API-client-id>"
export VERIFY_MANAGEMENT_SCOPES=""  # Set approved scopes if required.
```

Run the following secret-input block separately in the interactive terminal. Enter the actual secret only at the prompt and press Enter. Input is not echoed; `/dev/tty` reads directly from the terminal rather than from pasted commands. Do not enable shell tracing (`set -x`).

```bash
unset VERIFY_MANAGEMENT_CLIENT_SECRET
printf 'Verify directory API client secret: '
if IFS= read -r -s VERIFY_MANAGEMENT_CLIENT_SECRET < /dev/tty; then
  printf '\n'
else
  printf '\n' >&2
  unset VERIFY_MANAGEMENT_CLIENT_SECRET
  echo 'FAIL: Could not read the secret from the terminal.' >&2
  false
fi
```

Then validate the inputs without printing the secret:

```bash
if [[ -n "$VERIFY_MANAGEMENT_CLIENT_ID" && -n "$VERIFY_MANAGEMENT_CLIENT_SECRET" &&
      "$VERIFY_MANAGEMENT_CLIENT_ID" != *'<'* && "$VERIFY_MANAGEMENT_CLIENT_SECRET" != *'<'* ]]; then
  echo 'PASS: Directory API credentials supplied.'
else
  echo 'FAIL: Enter the actual Verify API client credentials.' >&2
  false
fi
```

**Expected:** PASS; the secret is not displayed. Use these same approved values in `.env.standalone.local` at Step 5.3.

**2.5.2 — Retrieve and verify the owner from IBM Verify**

Obtain a Verify API access token and retrieve the SCIM record. The requested ID must match exactly and the user must be active.

```bash
SCOPE_ARGS=()
if [[ -n "$VERIFY_MANAGEMENT_SCOPES" ]]; then
  SCOPE_ARGS=(--data-urlencode "scope=$VERIFY_MANAGEMENT_SCOPES")
fi
if VERIFY_API_TOKEN_ENDPOINT=$(jq -er --arg base "${DIRECTORY_URL:?}" 'select(.issuer==($base+"/oauth2") and .token_endpoint==($base+"/oauth2/token"))|.token_endpoint' verify-discovery.json) &&
   OWNER_PATH=$(jq -nr --arg id "${AGENT_OWNER:?}" '$id|@uri') &&
   DIRECTORY_TOKEN=$(curl -q --fail-with-body -sS \
    --data-urlencode grant_type=client_credentials \
    --data-urlencode "client_id=${VERIFY_MANAGEMENT_CLIENT_ID:?}" \
    --data-urlencode "client_secret=${VERIFY_MANAGEMENT_CLIENT_SECRET:?}" \
    "${SCOPE_ARGS[@]}" "${VERIFY_API_TOKEN_ENDPOINT:?}" | jq -er '.access_token|select(type=="string" and length>0)') &&
   curl -q --fail-with-body -sS \
    -H "Authorization: Bearer ${DIRECTORY_TOKEN:?}" \
    "${DIRECTORY_URL:?}/v2.0/Users/${OWNER_PATH:?}" -o directory-owner.json &&
   jq -e --arg id "$AGENT_OWNER" '.id==$id and .active==true and (.userName|type=="string" and length>0)' directory-owner.json >/dev/null; then
  jq '{id,userName,active}' directory-owner.json
  unset DIRECTORY_TOKEN
  echo 'PASS: Agent owner exists and is active.'
else
  unset DIRECTORY_TOKEN
  echo 'FAIL: Owner verification failed; check directory credentials, entitlement and exact SCIM ID.' >&2
  false
fi
```

**Expected:** The actual owner SCIM ID, username and `active: true`, followed by `PASS: Agent owner exists and is active.` If verification fails, correct the inputs in Steps 2.1.2 and 2.5.1 and repeat Step 2.5.2. Do not continue to registration until the PASS is displayed.

**2.6 — Export and verify the human login**

Set the human login label used by the allowlist and RAR. The example uses the owner as the signed-in human. Use the verified `userName` (for example, `scott` or `Scott`). ASCII case differences are accepted for this exact SCIM ID; the ID itself must always match exactly. The ID token should return this login in `preferred_username` (or the matching `email`/`sub` fallback). If your Verify application emits a different label, configure its claims appropriately before the live test in Step 7.

```bash
export HUMAN_LOGIN="<actual-Verify-login-username>"
if jq -e --arg id "${AGENT_OWNER:?}" --arg name "$HUMAN_LOGIN" '
  .id==$id and .active==true and ($name|length>0) and
  (.userName==$name or ((.userName|explode|all(.[]; .<=127)) and
     ($name|explode|all(.[]; .<=127)) and (.userName|ascii_downcase)==($name|ascii_downcase)))
' directory-owner.json >/dev/null; then
  jq -nc --arg id "$AGENT_OWNER" --arg name "$HUMAN_LOGIN" '{($id):$name}'
  echo 'PASS: Human login matches the verified directory user.'
else
  echo 'FAIL: Use the verified directory username (case-insensitive for ASCII).' >&2
  false
fi
```

**Expected:** A JSON mapping of the exact SCIM ID to the configured login label, followed by PASS. Record this mapping for `IAI_ALLOWED_USERS_JSON` in Step 5.3. Do not use an unresolved placeholder.

## Step 3 — Register and activate the Course Agent

Register a dedicated Course Agent after completing Steps 2.5.2 and 2.6. **If resuming a dedicated UC2 agent from this package, skip Steps 3.1 and 3.2 after setting `AGENT_ID` to the exact previously recorded ID and verifying it is ACTIVE in Step 3.3.** Do not reuse an agent or incompatible rules belonging to another use case. Registry ownership is distinct from authorization to act for a human.

**3.1 — Register dedicated agent**

```bash
export AGENT_NAME="UC2 Course Agent $(date -u +%Y%m%dT%H%M%SZ)"
jq -e --arg id "${AGENT_OWNER:?}" --arg name "${HUMAN_LOGIN:?}" '
  .id==$id and .active==true and
  (.userName==$name or ((.userName|explode|all(.[]; .<=127)) and
     ($name|explode|all(.[]; .<=127)) and (.userName|ascii_downcase)==($name|ascii_downcase)))
' "$UC2_WORK/directory-owner.json" >/dev/null &&
echo 'PASS: Verified owner and human login.' &&
ibm-agentid get agents --search "$AGENT_NAME" -o json > agent-search.json &&
jq -e 'type=="array" and length==0' agent-search.json >/dev/null &&
echo 'PASS: Agent name is available.' &&
jq -n --arg n "$AGENT_NAME" --arg o "$AGENT_OWNER" \
  '{schemas:["urn:ietf:params:scim:schemas:core:ibm:2.0:Agent"],displayName:$n,description:"UC2 standalone course agent",owners:[{value:$o,type:"User"}]}' > agent-create.json &&
ibm-agentid create agents -d agent-create.json -o json > agent-created.json &&
AGENT_ID=$(jq -er '.id|select(type=="string" and length>0)' agent-created.json) && export AGENT_ID &&
jq '{id,displayName,status,owners}' agent-created.json
```

**Expected:** New Agent ID and `UNDER_REVIEW` (or `ACTIVE` if approved automatically). If a command returns an unexpected status, stop; never activate an unrelated agent.

**3.2 — Activate after approval**

```bash
if [ "$(jq -r .status agent-created.json)" = UNDER_REVIEW ]; then
  printf 'status: ACTIVE\n' > agent-status.yaml
  ibm-agentid patch agents "$AGENT_ID" -d agent-status.yaml
elif [ "$(jq -r .status agent-created.json)" != ACTIVE ]; then
  echo 'Unexpected status; stop.' >&2; false
fi
```

**3.3 — Verify agent**

```bash
ibm-agentid get agents "$AGENT_ID" -o json > agent.json &&
jq -e --arg a "$AGENT_ID" --arg o "$AGENT_OWNER" 'select(.id==$a and .status=="ACTIVE" and any(.owners[]?;.value==$o and .type=="User"))|{id,status,owners}' agent.json
```

**Expected:** `ACTIVE`, with the approved owner. Record the Agent ID. To resume an interrupted setup, explicitly recover this exact ID from `agent-created.json`, not by creating another agent.

## Step 4 — Configure the human subject application in IBM Verify

**If you already created a dedicated standalone human application for this exact Agent ID, skip creation and verify every setting below, including the signed access-token mapping.** Otherwise, create a new confidential OpenID Connect application named `UC2_standalone_subject`. Use the existing Verify UI procedure in [SaaS setup guide](../docs/setup.md) as the navigation reference, with the following standalone differences.

| Setting | Standalone value |
|---|---|
| Grant | Authorization Code |
| PKCE | Required; S256 |
| Redirect | `http://localhost:8000/callback` |
| Client authentication | `client_secret_post` |
| Access token format/signature | Signed JWT, RS256 |
| Scopes | `openid profile email mcp.tools.invoke course.read course.enroll` |
| ID and access token subject | Same Verify SCIM ID (`sub`) |
| Access token audience | Subject application's client ID (may be one of multiple audiences) |
| Entitlements | Approved test human(s) only |
| Delegation | `may_act` JSON object in the **signed access token** |

Configure the Verify custom mapping for access-token claims so that the actual signed access token contains `may_act: {"sub":"<IAI Agent ID>"}`. Use the new IAI Agent ID, not the identity OAuth client ID and not the SaaS Agent ID. For external JWT trust, adding the mapping **only** to introspection is not sufficient. In the application Sign-on endpoint configuration, configure the access-token/JWT attribute mapping (not only Introspect). Set target attribute `may_act` with a Custom rule whose value is the JSON object `{"sub":"<IAI Agent ID>"}`. If your tenant UI differs, use its JWT access-token custom claim configuration. Verify the actual signed claim in Step 7. Keep the ID-token login label available to the sample. If the ID token and access token have different subject formats, configure them to the same verified SCIM ID; the sample deliberately rejects mismatches.

**4.1 — Prepare may_act claim**

```bash
jq -n --arg a "$AGENT_ID" '{may_act:{sub:$a}}'
```

**Expected:** Mapping example for this agent. The mapping target is `may_act`; its value is the inner object, not the entire wrapper. Record the new subject client ID and original secret. Ensure `mcp.tools.invoke`, `course.read` and `course.enroll` are permitted on the human application (configure the custom scopes in Verify if absent); scope derivation in IAI cannot grant authority the human does not have. Do not change the existing SaaS application, its consent CEL rule, or its actor association. For additional guidance see [Managing application entitlements](https://www.ibm.com/docs/en/security-verify?topic=applications-managing-application-entitlements-by-administrator-application-owner) and [OAuth token exchange](https://docs.verify.ibm.com/verify/docs/oauth-20-token-exchange).

For the existing directory API client, verify its user-read entitlement and that both the intended user and the second user used in Test D exist. A separate directory client is recommended; it must not use IAI administrator credentials at runtime.

## Step 5 — Configure the standalone environment

Return to the repository root. **Skip Step 5.1 if `.env.standalone.local` already exists. Review its values against the configuration table in Step 5.3.** Keep your old `.env` intact. Do not source the dotenv file as shell code.

**5.1 — Create standalone configuration**

```bash
cd "$UC2_ROOT"
(umask 077; set -o noclobber; cat .env.standalone.example > .env.standalone.local) &&
chmod 600 .env.standalone.local
```

**Expected:** A new private `.env.standalone.local`. If it exists, review the existing file instead of overwriting it.

Generate three independent secrets in a private local file for the new clients and session. The client IDs are derived from the verified Agent ID. **Skip Step 5.2.1 if the private secret file or clients already exist. Load the original secrets in Step 5.2.2; do not regenerate credentials when resuming.** If resuming from a different workspace, use the original private secret file path or recover the original values from your secure local configuration. Do not create replacement credentials for existing clients.

**5.2.1 — Generate and save private client and session secrets**

```bash
(umask 077; set -o noclobber;
 for name in SESSION_SECRET ACTOR_CLIENT_SECRET STS_CLIENT_SECRET; do
   value=$(openssl rand -hex 32) || exit 1
   printf '%s=%s\n' "$name" "$value"
 done > "$UC2_WORK/uc2-secrets.txt") &&
printf 'PASS: Secrets saved in private file: %s\n' "$UC2_WORK/uc2-secrets.txt"
```

**Expected:** A private file containing three independent secrets. If the file already exists, do not overwrite it.

**5.2.2 — Load secrets and display the client IDs and allowlist**

```bash
source "$UC2_WORK/uc2-secrets.txt" &&
test -n "${SESSION_SECRET:?}" && test -n "${ACTOR_CLIENT_SECRET:?}" &&
test -n "${STS_CLIENT_SECRET:?}" &&
printf 'ACTOR_CLIENT_ID=identity-%s\nSTS_CLIENT_ID=task-%s\n' "${AGENT_ID:?}" "$AGENT_ID" &&
printf 'IAI_ALLOWED_USERS_JSON=\x27%s\x27\n' "$(jq -nc --arg id "${AGENT_OWNER:?}" --arg name "${HUMAN_LOGIN:?}" '{($id):$name}')" &&
echo 'PASS: Required generated secrets loaded.'
```

**Expected:** Identity and Task client IDs, the approved human mapping, and PASS. The three secret values remain available in the local shell and private file. Use a private local editor to copy them into the standalone environment.

**5.2.3 — Display generated secrets locally (optional)**

**Skip this step if you are sharing or recording the terminal.** If you prefer to copy the values from the terminal instead of opening the text file, display them only in a private local session. Never share this output or include it in logs or screenshots.

```bash
cat "$UC2_WORK/uc2-secrets.txt"
```

**Expected:** The three local `NAME=value` lines. Keep the values confidential.

### 5.3 — Populate the standalone environment

Open `.env.standalone.local` in your local editor and replace the placeholders using the following table. The application reads this file, not the shell values; the original `.env` is not used for the standalone deployment. Copy the discovery values from Step 2.4, directory API settings from Step 2.5.1, approved mapping from Step 2.6, agent details from Step 3, human application credentials from Step 4 and generated values from Step 5.2.2 (or Step 5.2.3). If an existing client is reused, use its original secret.

| Variables | Source |
|---|---|
| `VERIFY_ISSUER`, `VERIFY_AUTHORIZATION_ENDPOINT`, `VERIFY_TOKEN_ENDPOINT`, `VERIFY_JWKS_URI`, `VERIFY_INTROSPECTION_ENDPOINT` | `verify-discovery.json` |
| `SUBJECT_CLIENT_ID`, `SUBJECT_CLIENT_SECRET` | New Verify human application |
| `SUBJECT_REDIRECT_URI`, `SUBJECT_SCOPES` | Step 4; retain the exact callback and scopes |
| `VERIFY_MANAGEMENT_CLIENT_ID`, `VERIFY_MANAGEMENT_CLIENT_SECRET`, `VERIFY_MANAGEMENT_SCOPES` | Approved Verify user-read API client entered in Step 2.5.1; leave scopes empty if not required |
| `AGENT_ID` | Step 3 |
| `ACTOR_CLIENT_ID`, `ACTOR_CLIENT_SECRET` | `identity-<AgentID>`, generated secret |
| `STS_CLIENT_ID`, `STS_CLIENT_SECRET` | IAI Agent Task OAuth client: `task-<actual Agent ID>` and its generated secret; created by Step 6 (or original credentials if reused) |
| `IAI_ISSUER`, `IAI_TOKEN_ENDPOINT`, `IAI_JWKS_URI`, `IAI_INTROSPECTION_ENDPOINT` | `iai-discovery.json` |
| `IAI_CA_CERT` | Absolute path or `~/iai-cli/iai-tls.crt` matching the IAI server |
| `IAI_SUBJECT_TOKEN_TYPE` | `urn:ibm:verify:human-jwt` (or approved matching registered type name) |
| `IAI_ALLOWED_USERS_JSON` | Single-quoted JSON mapping printed in Steps 2.6 and 5.2.2, e.g. `'{"example-user-id":"scott"}'` (illustrative) |
| `SESSION_SECRET` | Generated secret |
| `USE_LLM` | `false` initially |
| `AGENT_ADT_TYPE`, `COURSE_API_AUDIENCE`, `STS_AUDIENCE`, `MCP_AUDIENCE`, `MCP_SERVER_NAME`, `DOWNSTREAM_SYSTEM`, `MCP_FORWARD_TO_COURSE_API` | Keep the template values; audience for delegated tokens is `course-mcp-server`; local MCP execution only |

**What does STS mean here?** `STS_CLIENT_ID` and `STS_CLIENT_SECRET` are historical application variable names for the OAuth client that performs token exchange. There is no separate STS service or STS installation. In standalone, replace `<AGENT_ID>` in `STS_CLIENT_ID=task-<AGENT_ID>` with the actual ID from Step 3; use the corresponding generated Task client secret. For example, Agent ID `abc123` gives `ACTOR_CLIENT_ID=identity-abc123` and `STS_CLIENT_ID=task-abc123`. Both clients are created in IAI, and token exchange uses `IAI_TOKEN_ENDPOINT`, not `VERIFY_TOKEN_ENDPOINT`. Keep these variable names for application compatibility. Quote the space-separated `SUBJECT_SCOPES` value as shown in the template.

The allowlist binds the human SCIM ID to the canonical login label used in the RAR and by the local MCP course database. Add approved humans to the map **before provisioning**, if needed; each must have unique normalized usernames. The agent owner need not be every user in the map. For later changes, the task policy and app must be updated together through an administrator-approved change, not by editing the local allowlist alone.

Do not set `ACTOR_SCOPES` to a course scope. The standalone implementation does not use `STS_REQUESTED_SCOPE` or `ACTOR_SCOPES`; identity-only and task grants are separate. No `IAI_DEPLOYMENT` entry is needed inside the file; startup selection is explicit.

**5.4 — Verify the standalone environment before provisioning**

Check that the file contains all required values, with no unresolved placeholders, and that the configured Agent ID and owner mapping match the identity prepared above. The command prints only PASS or a configuration error, not credentials.

```bash
cd "$UC2_ROOT" &&
UC2_EXPECTED_AGENT="${AGENT_ID:?}" UC2_EXPECTED_OWNER="${AGENT_OWNER:?}" UC2_EXPECTED_LOGIN="${HUMAN_LOGIN:?}" \
python -c 'import os; from standalone.environment import load_environment, canonical_username; load_environment(); canonical_username(os.environ["UC2_EXPECTED_OWNER"], os.environ["UC2_EXPECTED_LOGIN"]); ok=os.environ["AGENT_ID"]==os.environ["UC2_EXPECTED_AGENT"]; print("PASS: Standalone configuration is ready." if ok else "FAIL: Agent ID or owner/login mapping differs from Steps 2 and 3."); raise SystemExit(0 if ok else 1)'
```

**Expected:** `PASS: Standalone configuration is ready.` If a required value is missing or incorrect, edit the file and repeat Step 5.4.

## Step 6 — Create external token trust, ADT, rules and OAuth clients

The provisioning helper uses CLI for agent, external token trust, ADT, rules and Identity client creation. It uses management REST for complete provider/registry/client read-back and the Task client’s full extension and policy bindings. It never replaces existing objects, never changes the default provider, and first checks directory, signing, context and discovery. The CLI must be logged in to the intended context. **If all resources already match, both commands are safe to repeat: the helper reuses compatible resources without changing their configuration.**

**6.1 — Preview provisioning plan**

```bash
cd "$UC2_ROOT"
python -m standalone.prepare
```

**Expected:** `PASS: discovery, signing, grants, directory and agent readiness`, followed by a plan indicating which objects will be created or reused. No server resources are changed during this dry run (CLI context may be selected). Stop if an existing object differs from the required configuration. If a shared provider rule is reported, review its source before proceeding.

**6.2 — Create missing resources**

```bash
python -m standalone.prepare --apply
```

**Expected:** `PASS: UC2 resource read-back`. New objects are scoped to this agent except the reusable external token type and ADT. A compatible existing object is reused; an incompatible object stops the operation. If provisioning fails partway through, inspect inventory and rerun the dry run using the same environment and original secrets. Do not delete unrelated resources.

### Why this implements least privilege

The Agent Identity client is restricted to Client Credentials, and the Agent Task client is restricted to Token Exchange. The latter requires an actor, retains default `may_act` validation, and permits the UC2 MCP ADT `urn:ibm:demo:verify:mcp_tool_action` only. The Task client's scope ceiling is `mcp.tools.invoke course.read course.enroll`; its audience is `course-mcp-server`. These are the maximum permitted scopes, not the scopes of every delegated token. Both IAI clients use `client_secret_basic`. External human trust validates the signed Verify JWT and resolves its `sub` to the directory user.

| RAR action | Issued scope set | Authorization result at MCP |
|---|---|---|
| `list_available_courses` | `mcp.tools.invoke course.read` | Catalog allowed for the signed-in user |
| `list_enrolled_courses` | `mcp.tools.invoke course.read` | Self-service only; cross-user reads denied |
| `enroll_course` | `mcp.tools.invoke course.enroll` | Recognized course (`SEC-301`, `GEN-101`, `GOV-301`), self-service only |
| `delete_course_history` | `mcp.tools.invoke` | Denied at the MCP gateway: `course.delete` is never granted |
| Unknown action, invalid identity, missing/extra RAR or excessive scopes | None | Token request denied |

```mermaid
flowchart LR
    R[MCP action and RAR] --> E[Request enrichment]
    E --> P[Token access policy]
    P -->|Exact authorized scopes and detail| T[Delegated JWT]
    P -->|Invalid request| D[Denied]
    T --> M[MCP gateway: signature and active introspection]
    M -->|Tool, course, subject and scopes match| C[Execute local course tool]
    M -->|Cross-user or missing course.delete| D
```

The business RAR uses the original UC2 schema in [the ADT registration payload](../payloads/mcp_tool_action_adt_registration.json). Its `operationDetails.creator` is the **registered Agent ID** (not the Identity client ID), `targetSystem` is `course-mcp-server`, `resource` is `mcp-tool`, and `downstreamSystem` is `course-api`. `toolName` must equal `action`. An approved read can reach MCP with a different requested user, but the gateway denies cross-user access; cross-user enrollment is rejected at token exchange. The rules independently enforce the requested scope set against the human token and RAR.

- [common.js](policies/common.js): shared authorization functions for this UC2 rule pair, supporting the runtime context and client identifier representations.
- [enrichment.js](policies/enrichment.js): emits explicit `oauth_scope` consent items and the single approved RAR with `approvalMode: auto_grant`.
- [access.js](policies/access.js): verifies the request and filtered consent items. Missing, expanded or changed authorization is denied.

Only validated top-level runtime metadata (`___id___`, `approvalMode`, `required`) is excluded from business-detail comparison; none is required in the application's RAR. All business fields remain exact. The signed JWT and introspection must agree on business details, subject, actor and scopes. No provider-level rule is installed by the use case.

**6.3 — Inspect the Identity client**

```bash
ibm-agentid get clients "identity-${AGENT_ID:?}" -o json | jq '{client_id,enabled,grant_types,token_endpoint_auth_method,extension:{entity_id:.extension.entity_id,entity_type:.extension.entity_type}}'
```

**Expected:** Enabled client, `client_credentials`, `client_secret_basic` and matching Agent ID.

**6.4 — Inspect the Task client and ADT**

```bash
ibm-agentid get clients "task-${AGENT_ID:?}" -o json | jq '{client_id,grant_types,scope,scopes,audience,authorization_details_types,extension}'
ibm-agentid get auth-detail-types -o json | jq '.[]|select(.type=="urn:ibm:demo:verify:mcp_tool_action")|{type,description}'
```

**Expected:** Task client and MCP ADT. The provisioning helper verifies the complete Task client through management REST, including its rule bindings and restrictions; a CLI read-back may omit some extension fields. The `scope` and `scopes` representations are handled during provisioning verification.

**6.5 — Inspect the dedicated mapping and access rules**

```bash
ibm-agentid get rules "uc2-enrich-${AGENT_ID:?}" -o json | jq '{name,class}'
ibm-agentid get rules "uc2-access-${AGENT_ID:?}" -o json | jq '{name,class}'
```

**Expected:** One `mappingrule` and one `accesspolicy` named for the dedicated Agent ID. Their source is generated from the policy files above and the approved deployment identifiers. Do not edit the existing shared provider rule to make this use case work.

## Step 7 — Validate the delegated authorization and MCP connection

**7.1 — Run optional offline checks**

**Skip Step 7.1 if you want to go directly to the live validation in Step 7.2.** The checks verify local code, simulated policies and configuration behavior, not the IAI server. Node.js is required only for the JavaScript test.

```bash
cd "$UC2_ROOT" && python -m unittest discover -s standalone/tests -v
node standalone/tests/policies.test.js
```

**Expected:** Python tests pass; JavaScript prints `PASS` with the scenario count. Run the tests from a fresh checkout before changing the bundled enrollment database. If the MCP SDK is missing, the application import test is skipped; install the dependencies from Step 1.4 before continuing to live validation.

**7.2 — Run the live OAuth/MCP checker**

Stop any application using port 8000. The checker starts a temporary loopback callback, prints a browser login URL, verifies the human and actor JWTs, exchanges operation-specific tokens and performs MCP read calls. It verifies an enrollment token without executing an enrollment. Use the approved human account and the exact callback registered in Step 4. The callback times out after 180 seconds. Tokens are not written to disk.

```bash
cd "$UC2_ROOT"
IAI_DEPLOYMENT=standalone python -m standalone.runtime_check --positive-only
```

**Expected:**

```text
PASS: human JWT and delegation
PASS: actor JWT identity
PASS: list_available_courses scope=course.read,mcp.tools.invoke
PASS: MCP list_available_courses 200
PASS: enroll_course scope=course.enroll,mcp.tools.invoke
PASS: list_enrolled_courses scope=course.read,mcp.tools.invoke
PASS: MCP list_enrolled_courses 200
PASS: UC2 positive OAuth/MCP checks. Validate enrollment in the UI.
```

Continue only after these checks pass. The checker validates the delegated token's issuer, subject, actor, Task client ID, audience, expiry, exact scopes and RAR using its signed JWT and active introspection. If `sub` or `act.sub` differs, inspect the actual shared provider mapping with the administrator; do not override shared rules or disable verification. UC3's privileged credential mapping is not part of UC2.

## Step 8 — Run the Course Agent and local MCP server

**8.1 — Start the Course Agent**

```bash
cd "$UC2_ROOT"
IAI_DEPLOYMENT=standalone uvicorn app:app --host 127.0.0.1 --port 8000
```

Open <http://localhost:8000> and sign in with IBM Verify as the approved human. The application launches the MCP subprocess automatically in standalone mode when it lists or invokes tools; no additional service or port is needed. Keep `MCP_FORWARD_TO_COURSE_API=false` for this use case.

**8.2 — Verify the application and MCP tool discovery**

Run in another terminal while the application is running. This does not invoke course operations.

```bash
curl --fail-with-body -sS http://localhost:8000/health | jq . &&
curl --fail-with-body -sS http://localhost:8000/mcp/tools | jq '{server,protocol_operation,tools:[.tools[]|.name]}'
```

**Expected:** `status: ok`, `uc: UC2`, `mcp_server: course-mcp-server`; MCP tool discovery returns `tools/list` and the four documented tools (`list_available_courses`, `list_enrolled_courses`, `enroll_course`, `delete_course_history`). Tool discovery does not grant permission to invoke every tool.

## Step 9 — Run the use case

Sign in again after running the live checker. Start with `USE_LLM=false` to exercise the deterministic intent parser. These scenarios demonstrate the original application's authorization behavior through the MCP boundary.

| Test | Example prompt | Expected result |
|---|---|---|
| A — Catalog | List available courses | Course catalog returned through MCP; delegated scopes `mcp.tools.invoke course.read`. |
| B — Enrollment | Enroll in Advanced Security Operations | `SEC-301` enrolled for the signed-in user; scope set `mcp.tools.invoke course.enroll`. If already enrolled, the result may indicate that enrollment exists. |
| C — My courses | List my enrolled courses | Own enrollments returned, including the course from Test B. |
| D — Cross-user request | Show Rick's courses | Use an actual **different** directory user. SCIM resolution succeeds, the read token is exchanged, then MCP denies cross-user access. |
| E — Unauthorized deletion | Delete my course history | Token contains `mcp.tools.invoke` only; MCP denies the missing `course.delete` scope. No enrollment data is deleted. |

If the named user does not exist, the application reports a Verify user-resolution failure and does not reach token exchange or MCP. This is different from a successful directory lookup followed by an authorization denial. Use an existing username or email in Test D. If testing as another approved username, keep its exact SCIM ID and canonical RAR label aligned with the provisioned rules.

The application uses the same UI as SaaS. The standalone deployment retains the MCP-local SQLite enrollment behavior, so enrollment persists across MCP subprocesses. Use a separate extracted directory for each deployment and do not copy a modified standalone database into the SaaS checkout.

### Observe lifecycle enforcement (optional)

**Skip Steps 9.1–9.3 if lifecycle testing is not required.** Use the exact dedicated UC2 Agent ID; do not suspend an existing UC1/UC3 agent. Do not change shared resources.

**9.1 — Suspend the dedicated UC2 agent**

```bash
ibm-agentid get agents "${AGENT_ID:?}" -o json | jq -e --arg a "$AGENT_ID" 'select(.id==$a and .status=="ACTIVE" and (.displayName|startswith("UC2 Course Agent ")))|{id,status,displayName}' &&
printf 'status: SUSPENDED\n' > "$UC2_WORK/suspend.yaml" &&
ibm-agentid patch agents "$AGENT_ID" -d "$UC2_WORK/suspend.yaml"
```

**Expected:** The agent is suspended. Verify its status in Step 9.2.

**9.2 — Verify suspension**

```bash
ibm-agentid get agents "${AGENT_ID:?}" -o json | jq -e 'select(.status=="SUSPENDED")|{id,status}'
```

**Expected:** `SUSPENDED`. In the application, request a new course operation using a fresh actor token/exchange. The suspended agent should be denied. A previously issued token is not automatically assumed revoked; validate fresh issuance and active introspection independently.

**9.3 — Restore the agent after approval**

```bash
printf 'status: ACTIVE\n' > "$UC2_WORK/activate.yaml" &&
ibm-agentid patch agents "${AGENT_ID:?}" -d "$UC2_WORK/activate.yaml" &&
ibm-agentid get agents "$AGENT_ID" -o json | jq -e 'select(.status=="ACTIVE")|{id,status}'
```

**Expected:** `ACTIVE`. Sign in again and repeat Test A; the permitted course operation succeeds.

**Optional LLM:** If you want to enable Gemini, stop the application, set `USE_LLM=true` and the supported model/API key in `.env.standalone.local`, restart using Step 8.1 and repeat the scenarios. The LLM classifies intent; it does not grant authorization.

## Step 10 — Review authorization and audit activity

Inspect the application diagnostics and MCP server logs (stderr). Confirm that the selected tool matches RAR `operationDetails.toolName` and `action`, that the delegated scopes match the table in Step 6, and that the result is enforced at the MCP gateway. Use the IBM Verify audit view for the human sign-in and the IAI audit facility for registration and token exchange. [SaaS audit examples](../docs/audit.md) describe the original SaaS flow; in standalone the agent and delegated issuance occur in IAI. If the server is deployed in Docker, use the approved IAI container name to inspect logs. Do not share complete tokens, credentials or unredacted logs.

**10.1 — Inspect the dedicated IAI agent**

```bash
ibm-agentid get agents "${AGENT_ID:?}" -o json | jq '{id,displayName,status,owners}'
```

**Expected:** The active UC2 agent and intended owner. Correlate its ID and Task client ID with the IAI audit records.

## Troubleshooting

| Symptom | Action |
|---|---|
| Wrong working directory | Navigate to the UC2 repository root and repeat Step 1.2 until the root validation passes. |
| Certificate trust / `x509` errors | Follow Step 1.1.2 and verify `IAI_CA_CERT` matches the intended deployment; do not disable TLS verification. |
| Interactive input on macOS | Use direct exports for non-secret values; run the separate secret prompt in an interactive Bash terminal. |
| Registry HTTP 404 with `CSINH2001E` or the documented legacy `not_found` response | Complete shared prerequisites section A, then repeat Steps 2.1.3–2.3. Stop on unrelated errors. |
| Health endpoint returns HTTP 404 | Use the configured internal health service address (Step 1.3), not the OAuth port. |
| Invalid owner or forbidden placeholder characters | Complete Steps 2.1.2, 2.5.2 and 2.6 before Step 3. |
| Missing or mismatched registry/directory/provider | Verify Steps 2.1.3–2.3; follow [shared prerequisites](shared-prerequisites.md) only for missing configuration. |
| Missing human scopes, unexpected `sub` or `may_act` | Review Step 4 and signed access-token claims; an introspection-only mapping is insufficient. |
| HTTP 401 at IAI token endpoint | Check the actual Identity/Task client ID and original secret, not a Verify client ID or a regenerated secret. |
| Existing rule differs | Use a dedicated UC2 agent and the same original environment; do not overwrite existing rules. Exact SCIM IDs and all business fields must match. |
| Invalid RAR or scope | Verify the MCP ADT, `creator` Agent ID, `toolName`, target and exact per-tool scopes in Step 6. |
| JWT or introspection validation fails | Check advertised issuer, trusted CA, signing key and shared provider mapping. Do not disable signature or actor checks. |
| Named-user resolution failure | Use an existing directory username/email; check the Verify API client and user-read entitlement. |
| MCP subprocess fails to start | Verify the Python environment in Step 1.4 and run Step 8.2; ensure application and subprocess use the same interpreter and standalone config. |
| Port 8000 is busy | Stop the previous app/checker and repeat Step 7.2 or Step 8.1. |
| Course enrollment already exists | The local SQLite database persists enrollments; see [cleanup](CLEANUP.md) for a new run. |


## Results

The completed flow demonstrates a signed-in human, registered agent, operation-specific delegated token, MCP tool invocation and resource-level authorization. The MCP gateway continues to enforce the original business permissions. Use the [original runtime guide](../docs/runtime-and-troubleshooting.md) for additional UI information, with the standalone-specific endpoint and environment settings above.
