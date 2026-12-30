![Enterprise MCP Gateway: machine, staff and document agents reach MongoDB, Databricks and PDF documents through one MCP gateway, deployed on Azure](images/mcp-gateway.jpeg)

# Azure MCP platform (proof of concept)

One MCP gateway in front of MongoDB, Databricks and the text of PDFs in Azure storage, and three LangGraph agents that use it,
over a digital twin of gas turbines and compressors. Ask which machine is in trouble, how to fix it, and who is on call and
certified to do it. One question can use all three:

> CP-201 is in alarm. What is wrong, how do we fix it, and who at its site may do it today?

All the data is invented and describes no real equipment or people. It runs on your computer, and on Azure Container Apps
as a demo.

**Set it up:** [On this computer](#run-it) · [In Azure](#azure)

**Contents:** [Architecture](#architecture) · [Real and stand-in parts](#what-is-real-and-what-is-a-stand-in) ·
[Run it](#run-it) · [Local changes](#changes-for-running-locally) · [Azure changes](#changes-for-running-on-azure) ·
[Switch between them](#switch-between-this-computer-and-azure) · [Claude Code](#use-it-from-claude-code) · [Claude Desktop](#use-it-from-claude-desktop) ·
[Agents](#use-the-agents) · [Web page](#use-the-web-page) · [Slack](#use-it-from-slack) · [Questions to try](#questions-to-try) · [Tools](#tools) · [Access](#who-may-use-what) ·
[Atlas](#digital-twin-in-atlas) · [Documents](#documents-in-azure-storage) · [Databricks](#databricks) · [Settings](#settings) · [Azure](#azure) ·
[Add a database](#add-a-database) · [Tests](#tests) · [Troubleshooting](#troubleshooting) ·
[Project layout](#project-layout) · [Before production](#before-production)

## Architecture

```mermaid
flowchart TB
    claude["Claude Code, Claude Desktop<br/>and other MCP clients"]
    api["REST callers<br/>POST /ask"]
    slack["Slack channel"]
    browser["Web browser"]

    subgraph docker["Docker Compose on your computer"]
        bot["Slack bot<br/>optional, Socket Mode"]
        web["Web page :8400<br/>React and Node"]
        subgraph agents["Agents service :8300"]
            supervisor["Supervisor<br/>LangGraph"]
            asset["asset agent<br/>MongoDB data"]
            hr["hr agent<br/>Databricks tables"]
            documents["documents agent<br/>PDFs"]
        end
        subgraph gateway["MCP gateway :8200"]
            access["Sign-in, access policy, audit log"]
            twin["digital_twin server<br/>4 tools"]
            staff["databricks server<br/>7 tools"]
            search["documents server<br/>3 tools"]
        end
    end

    local["Databricks tools on this computer :8210<br/>your own Databricks sign-in"]
    model["Model provider<br/>optional: Anthropic or OpenAI"]
    vectors["OpenAI embeddings<br/>for searching documents"]
    atlas[("MongoDB Atlas<br/>digital_twin")]
    tables[("Databricks tables<br/>digital_twin_hr.hr")]

    slack <--> bot
    bot -->|API key| supervisor
    browser -->|question and selected agents| web
    web -->|"the person's token"| supervisor
    entra["Microsoft Entra ID<br/>sign-in and roles"] <--> web
    api -->|API key| supervisor
    supervisor --> asset & hr & documents
    agents -.->|only if MODEL is set| model
    asset & hr & documents -->|MCP, own token each| access
    claude -->|MCP, developer token| access
    access --> twin & staff & search
    twin --> atlas
    search -->|vector search| atlas
    search -->|the question| vectors
    pdfs[("Azure storage, ADLS<br/>PDFs")] -.->|scripts/load_documents.py| atlas
    staff -->|if DATABRICKS_MCP_URL is set| local
    local -->|Databricks Connect, serverless| tables
```

When `DATABRICKS_MCP_URL` isn't set, the `databricks` server runs inside the gateway instead, as in Azure. The staff tools
then need a [SQL warehouse](#staff-from-a-sql-warehouse). Without one, they say they aren't connected.

- The **gateway** checks who is calling, shows each caller only its own tools, checks every call and logs it.
- The **MCP servers** can run inside the gateway, so in Azure you pay for one container instead of three.
- The **supervisor** gives tasks to the agents, reads what they found, and may ask for more before it answers.
- The **agents** have no database passwords. They reach data only through the gateway. All 14 tools only read.
- The **Slack bot** has no database passwords either. It only asks the agents.

### How a question is answered

```mermaid
sequenceDiagram
    actor User
    participant S as Supervisor
    participant A as Specialist agents
    participant G as Gateway
    participant D as MongoDB, Databricks

    User->>S: POST /ask with X-API-Key
    loop Up to 3 rounds of tasks
        S->>S: Plan the next tasks
        S->>A: Tasks, at the same time
        A->>G: MCP tool call with the agent's token
        G->>G: Check the token and policy.toml
        alt Allowed
            G->>D: Read-only query
            D-->>G: Rows
            G-->>A: Result
        else Not allowed
            G-->>A: "has no tool called ..."
        end
        G->>G: Write an audit line
        A-->>S: Findings
    end
    S-->>User: Answer, mode, and the steps with their tools
```

The loop ends as soon as the supervisor has no more tasks. For the question at the top, it works in two rounds:

| Round | Agent | Finds |
|---|---|---|
| 1 | asset | The sensors past their limits, the machine's site, and the certifications its repair needs |
| 1 or 2 | documents | The procedure for those symptoms, and the report of the last repair |
| 2 | hr | Who at that site has all those certifications, and who is on shift, on call or on leave |

The model plans the rounds, so they can differ. Repair steps are given only when they come from a document.
If one agent fails, the others' findings are still used. With a model, an agent that gets no tools, such as when the
Databricks tools aren't running, says its data source is unavailable instead of asking the model, which could make up an
answer.

### Built with

Python 3.12 or later (3.13 in the image), [FastMCP](https://gofastmcp.com) 4, LangGraph and LangChain, FastAPI, React and Node for the web page, PyMongo,
Databricks SDK and Databricks Connect, Azure Data Lake Storage, OpenAI embeddings, MongoDB Vector Search, Slack Bolt, uv, Docker Compose, and Terraform for Azure.

## What is real and what is a stand-in

| Part | Now | To make it real |
|---|---|---|
| Gateway, access control, audit log | Real | |
| MongoDB | Real, in your Atlas cluster, with made-up data | See [Digital twin in Atlas](#digital-twin-in-atlas) |
| Staff tables in Databricks | Real tables with made-up data, through a SQL warehouse or your own sign-in | See [Databricks](#databricks) |
| Documents | Real PDFs in Azure storage and a real vector search, with made-up text | See [Documents in Azure storage](#documents-in-azure-storage) |
| The agents' reasoning | A model when `MODEL` is set. Otherwise a **stand-in**: fixed keyword rules | See [Use the agents](#use-the-agents) |
| Azure | Deployed as a demo on 26 December 2026, before the documents agent was added, and deleted afterwards. Not hardened | See [Azure](#azure) and [Before production](#before-production) |

## Run it

You need Docker and Python 3. The scripts, tests and Databricks tools also need [uv](https://docs.astral.sh/uv/).
The first command makes `.env` with random tokens, once. It never replaces an existing `.env`.

```bash
python3 scripts/setup_env.py
```

```bash
docker compose up -d --build
```

Ports are open to this computer only:

| Address | What it is |
|---|---|
| `http://127.0.0.1:8200/mcp` | Gateway, for MCP clients |
| `http://localhost:8400` | [Web page](#use-the-web-page), to choose agents and ask questions |
| `http://127.0.0.1:8300/docs` | Agents, with a page to try them |
| `http://127.0.0.1:8210/mcp` | Databricks tools, when [you start them](#databricks) |

The gateway and agents also answer `/healthz`. For machines, connect
[Atlas](#digital-twin-in-atlas), for staff, connect [Databricks](#databricks), and for manuals and procedures, load the
[documents](#documents-in-azure-storage).

`docker compose stop` stops it. No data is kept in the containers.

## Changes for running locally

Everything runs in Docker on this computer. MongoDB, Databricks and the model are still online services. All the settings
are in `.env`: see [Settings](#settings).

**1. Settings the whole app needs**

```bash
MODEL=openai:gpt-4.1-mini          # Not OPENAI_MODEL. Without it, the agents follow fixed rules.
OPENAI_API_KEY=<your key>
TZ=America/Chicago                 # So "today" is your day
DIGITAL_TWIN_MONGODB_URI=<saved by scripts/connect_atlas.py>
GATEWAY_TOKEN_DOCUMENTS=<random>   # setup_env.py makes it. In an older .env, add it: openssl rand -hex 24
```

Searching the documents needs `OPENAI_API_KEY` even when `MODEL` is from another provider.

**2. Staff data: choose one way**

| | SQL warehouse | Databricks tools on this computer |
|---|---|---|
| In `.env` | `DATABRICKS_WAREHOUSE_ID`, `DATABRICKS_HOST`, `DATABRICKS_CLIENT_ID`, `DATABRICKS_CLIENT_SECRET` | `DATABRICKS_MCP_URL=http://host.docker.internal:8210/mcp` |
| Also | Put a `#` in front of `DATABRICKS_MCP_URL`, which would win | Keep `uv run --group databricks python -m mcp_servers.digital_twin_databricks.local` running |
| Signs in as | A service principal, as in Azure | You |

**3. Use the local agents and gateway.** Put a `#` in front of these four, if they are there. They send Slack and Claude
Desktop to Azure:

```bash
# SLACK_AGENTS_URL=
# SLACK_AGENTS_API_KEY=
# CLAUDE_DESKTOP_GATEWAY_URL=
# CLAUDE_DESKTOP_GATEWAY_TOKEN=
```

**4. Allow this computer.** Its IP address must be in Atlas's Network Access list, and in OpenAI's IP allowlist if your
OpenAI project has one.

**5. Start it and try it**

```bash
docker compose --profile slack up -d --build     # Leave out --profile slack to run without the bot
docker compose ps                                # The gateway and agents should be healthy
uv run python -m evals.run --times 1 asset-      # 10 questions about machines
```

Quit Claude Desktop with Cmd+Q and open it again. After changing `.env`, run `docker compose --profile slack up -d`. After
changing code, add `--build`.

## Changes for running on Azure

The gateway, the agents and, if you want, the Slack bot run in Azure Container Apps. Claude Desktop's connector still runs on
this computer.
Azure doesn't read `.env`: its settings are in `infrastructure/terraform.tfvars`, and its secrets in Key Vault. For the
first deployment, follow the steps in [Azure](#azure). This is what differs from running locally:

| What | Locally, in `.env` | On Azure |
|---|---|---|
| Model | `MODEL` | `model` in `terraform.tfvars` |
| Model key | `OPENAI_API_KEY` | `openai-api-key` in Key Vault, and in `optional_secrets` |
| Time zone | `TZ` | `time_zone` |
| MongoDB | `DIGITAL_TWIN_MONGODB_URI` | `digital-twin-mongodb-uri` in Key Vault |
| Staff data | Either way above | SQL warehouse only: `databricks` with `host`, `client_id` and `warehouse_id` |
| Documents | `OPENAI_API_KEY`, and their text in MongoDB | The same text in MongoDB, and `openai-api-key` as above |
| Databricks secret | `DATABRICKS_CLIENT_SECRET` | `databricks-client-secret` in Key Vault, and in `optional_secrets` |
| Tokens and API key | Made by `setup_env.py` | Azure's own, made by `azure_secrets.py` |
| Image | Built by Docker Compose | Built for `linux/amd64` and pushed to the registry |
| Web page | <http://localhost:8400> | `web_sign_in_client_id` in `terraform.tfvars`, its own image, and `azure_page_url` in `infrastructure/signin` |
| Slack bot | `docker compose --profile slack`, with `SLACK_...` in `.env` | `slack_channels` in `terraform.tfvars`, with `slack-bot-token` and `slack-app-token` in Key Vault |
| Gateway | Open to this computer only | Private, or public with `public_gateway = true` |

**1. `infrastructure/terraform.tfvars`**, which git ignores. Never put a secret in it:

```hcl
subscription_id  = "<your subscription ID>"
deploy_apps      = true   # Only after the image is pushed and the secrets are saved
public_gateway   = true   # Only if Claude Desktop will use it
model            = "openai:gpt-4.1-mini"
time_zone        = "America/Chicago"
optional_secrets = ["openai-api-key", "databricks-client-secret"]
databricks = {
  host         = "https://<workspace address>"
  client_id    = "<service principal's application ID>"
  warehouse_id = "<SQL warehouse ID>"
}
slack_channels = ["<channel ID>"]   # Only if the Slack bot will run in Azure
```

**2. Allow Azure.** Atlas and OpenAI must accept the apps' outgoing address, which can change: see [Azure](#azure).

**3. Send Slack and Claude Desktop to Azure.** With `slack_channels` set, the bot runs in Azure and needs nothing in `.env`.
Stop the one here with `docker compose --profile slack stop slack`: with two bots, Slack sends each question to either one.
Otherwise the bot runs here and can ask Azure's agents with the two `SLACK_AGENTS_...` lines. Add what you need to `.env`. In `infrastructure/`, `terraform output` shows the
addresses and the Key Vault's name:

```bash
SLACK_AGENTS_URL=https://<agents address>/ask
SLACK_AGENTS_API_KEY=<agents-api-key from Key Vault>
CLAUDE_DESKTOP_GATEWAY_URL=https://<gateway address>/mcp
CLAUDE_DESKTOP_GATEWAY_TOKEN=<gateway-token-developer from Key Vault>
```

This copies a secret without showing it:

```bash
az keyvault secret show --vault-name <key vault> --name agents-api-key --query value -o tsv | tr -d '\n' | pbcopy
```

If the bot runs here, run `docker compose --profile slack up -d slack`. Quit and reopen Claude Desktop. Claude Code still uses the local
gateway, whose address is in `.mcp.json`.

**4. After changing code,** push the images with a new tag, because Azure doesn't notice a new image under the old one. Both share
`image_tag`, so push both, even if only one changed. Leave out the second if you don't use the web page:

```bash
az acr login --name <registry>
docker buildx build --platform linux/amd64 -t <registry>.azurecr.io/azure-mcp-platform:v2 --push .
docker buildx build --platform linux/amd64 -t <registry>.azurecr.io/azure-mcp-platform-web:v2 --push web
```

Set `image_tag = "v2"` in `terraform.tfvars`, and in `infrastructure/` run `terraform apply`. Read the plan before typing
`yes`: it should destroy nothing. After changing only `terraform.tfvars`, `terraform apply` is enough.

**5. Check it.** The first question can take a minute while the apps wake up. This shows whether questions reach Azure:

```bash
az containerapp logs show -n mcp-poc-agents -g mcp-poc-rg --tail 20 --format text | grep "POST /ask"      # Slack
az containerapp logs show -n mcp-poc-gateway -g mcp-poc-rg --tail 20 --format text | grep agent=developer  # Claude Desktop
```

## Switch between this computer and Azure

Four lines in `.env` decide which copy Slack and Claude Desktop use. Both copies read the same MongoDB and Databricks
data, and they can run at the same time.

| Line in `.env` | With a `#` in front | Without it |
|---|---|---|
| `SLACK_AGENTS_URL`, `SLACK_AGENTS_API_KEY` | Slack asks the agents on this computer | Slack asks the agents in Azure |
| `CLAUDE_DESKTOP_GATEWAY_URL`, `CLAUDE_DESKTOP_GATEWAY_TOKEN` | Claude Desktop uses the gateway on this computer | Claude Desktop uses the gateway in Azure |

Change both lines of a pair together. You can switch only one pair.

The `SLACK_AGENTS_...` lines are for a bot that runs here. If it runs in Azure, because `slack_channels` is set, run only one
of the two bots at a time.

### Back to this computer

1. In `.env`, put a `#` in front of the four lines. Keep them, to switch back later:

   ```bash
   # SLACK_AGENTS_URL=https://<agents address>/ask
   # SLACK_AGENTS_API_KEY=<key>
   # CLAUDE_DESKTOP_GATEWAY_URL=https://<gateway address>/mcp
   # CLAUDE_DESKTOP_GATEWAY_TOKEN=<token>
   ```

2. If the bot runs in Azure, set `slack_channels = []` in `terraform.tfvars` and run `terraform apply`.
   Then start everything here: `docker compose --profile slack up -d`
3. Quit Claude Desktop with Cmd+Q and open it again.
4. Check it. This should print `http://agents:8300/ask`:

   ```bash
   docker compose exec slack printenv AGENTS_URL
   ```

   Ask something in Claude Desktop, and this should show a new line:

   ```bash
   docker compose logs gateway | grep agent=developer | tail -3
   ```

### To Azure

1. Azure must be deployed, with `public_gateway = true` for Claude Desktop: see
   [Changes for running on Azure](#changes-for-running-on-azure).
2. In `.env`, take the `#` away from the four lines. After a new deployment, put in the new addresses, key and token.
3. Restart the bot: `docker compose --profile slack up -d slack`. If the bot runs in Azure, stop this one instead:
   `docker compose --profile slack stop slack`
4. Quit Claude Desktop with Cmd+Q and open it again.
5. Check it. `docker compose exec slack printenv AGENTS_URL` should print the Azure address. Then ask a question in each,
   and look in Azure's logs as in step 5 of [Changes for running on Azure](#changes-for-running-on-azure).

### Delete everything in Azure

This can't be undone: it deletes the apps, the image, the logs and the secrets in Key Vault. The code, `.env`, MongoDB and
Databricks stay. A new deployment gets new addresses and tokens.

1. Switch [back to this computer](#back-to-this-computer) first. Otherwise Slack and Claude Desktop stop working.
2. In `infrastructure/`, run `terraform destroy`. Read what it will delete, then type `yes`.
3. In `terraform.tfvars`, set `deploy_apps = false` and `public_gateway = false`, ready for the next deployment.
4. In `infrastructure/signin/terraform.tfvars`, remove `azure_page_url`, then run `terraform apply` in that folder. The old web address is
   then no longer trusted for sign-in. The users and their roles stay.
5. In Atlas, make sure this computer's address is in Network Access, then remove `0.0.0.0/0`. `curl -s https://api.ipify.org` shows the address.
6. Remove Azure's addresses, for both the agents and the gateway, from OpenAI's IP allowlist.
7. If the Slack bot ran in Azure, start the one here: `docker compose --profile slack up -d`
8. Check it. This should print `false`:

   ```bash
   az group exists -n mcp-poc-rg
   ```

   Then ask "Which machines are in alarm?" here. If MongoDB can't answer, this computer's address is missing in Atlas.

To keep Azure but close it to the internet, set `public_gateway = false` and run `terraform apply` twice. Claude Desktop then
needs the gateway on this computer. The agents stay public, protected by their key.

## Use it from Claude Code

Open this folder in VS Code, and in its terminal run:

```bash
claude
```

Approve the `azure-mcp-gateway` server when asked. `/mcp` shows whether it is connected. Then ask, for example:

- Which compressor is in trouble, and why?
- Who is on call this week, and whose certifications expire soon?

[.mcp.json](.mcp.json) holds the address. [scripts/gateway_headers.py](scripts/gateway_headers.py) reads the
developer token from `.env`, so you never copy it. If you move this folder, change the path in `.mcp.json`.

Here Claude Code does the reasoning and calls the tools itself, so the gateway needs no model key.

## Use it from Claude Desktop

Claude Desktop starts [scripts/claude_desktop.py](scripts/claude_desktop.py), which passes messages on to the gateway
with the developer token from `.env`. In **Settings > Developer > Edit Config**, add this to `mcpServers`, then quit
Claude Desktop completely and open it again. If you move this folder, change the path.

```json
"azure-mcp-gateway": {
  "command": "/opt/homebrew/bin/uv",
  "args": ["run", "--quiet", "--directory", "/Volumes/D/Projects/MCP/AzureMCP", "python", "-m", "scripts.claude_desktop"]
}
```

To use the gateway in [Azure](#azure), set `public_gateway = true` there and run `terraform apply` twice: the first makes the
gateway public, which changes its address, and the second gives the agents the new address. Then set
`CLAUDE_DESKTOP_GATEWAY_URL` to its address with `/mcp`, and `CLAUDE_DESKTOP_GATEWAY_TOKEN` to `gateway-token-developer` from
Key Vault, and restart Claude Desktop. Only that token then protects every tool, so don't do this with real data.

## Use the agents

Open <http://127.0.0.1:8300/docs>, choose **Authorize**, paste `AGENTS_API_KEY` from `.env`, and try `POST /ask`.
Or in a terminal:

```bash
curl -s http://127.0.0.1:8300/ask \
  -H "X-API-Key: $(grep '^AGENTS_API_KEY=' .env | cut -d= -f2)" \
  -H "Content-Type: application/json" \
  -d '{"question": "What should I do about CP-201?"}'
```

The reply has three parts: `answer`, `mode` (which model, or scripted), and `steps` (which agents worked, on what task,
and which tools they called).

| Agent | Finds | Data from | File in `agents/` |
|---|---|---|---|
| asset | turbines, compressors and their parts: readings, health and events | MongoDB Atlas | `asset_mongodb_agent.py` |
| hr | staff, leave, shifts, on-call duty, certifications and work orders | Databricks tables | `hr_databricks_agent.py` |
| documents | manuals, procedures, safety rules and repair reports, with document, version and page | PDFs in Azure storage, searched in MongoDB | `documents_adls_agent.py` |

To make them reason, put `MODEL` and that provider's key in `.env`, then run `docker compose up -d`. `MODEL` is the
provider and the model's name, such as `openai:gpt-4.1-mini` with `OPENAI_API_KEY`, or `anthropic:claude-opus-5-6` with
`ANTHROPIC_API_KEY`. Each question then costs several model calls. `mode` in the reply shows whether the model is used.

**Check the answers before acting on them.** In a few live tests with `gpt-4.1-mini`, some answers were wrong although the
tools returned the right data: one gave a person the wrong site, and one called the discharge pressure an oil pressure.
A larger model hasn't been compared yet: see [Test the answers](#test-the-answers).

## Use the web page

Open <http://localhost:8400>. `docker compose up -d` starts it with everything else.

1. Drag one or more agents to **Selected**, or click them. Drag one back, or click its ×, to remove it.
2. Type a question, or choose an example, and press Enter.
3. Under the answer, **Answered by** shows which agents and tools were used.

**Only the selected agents are asked.** The agents' service drops any task for another agent, whatever the model plans, so this doesn't
depend on the model or on the web page. If the selected agents can't answer, the page says so and lists the ones you could add. When
nothing was looked up, that text comes from code and not from the model, which once turned "nothing looked up" into "no sensors are past
their limits".

| Selected | Question | Expected |
|---|---|---|
| Databricks | Who is on call today? | One person at each site |
| Databricks | Which sensors on CP-201 are past their alarm limits? | It can't answer, and suggests the MongoDB agent |
| MongoDB and Documents | CP-201 is in alarm. What is wrong, how do we fix it, and who at its site may do it today? | The problem and the procedure, but no names |
| All three | The same question | All of it, with names |

- Each question stands alone. The page doesn't remember earlier ones, and reloading it clears them.
- The Node server in `web/` keeps each person's token, so the browser never has a token or key. Restarting it signs everyone out.
- Slack, Claude Desktop, Claude Code and programs with a key **don't follow people's roles**. They can use every agent.
- Other programs can do the same: add `"agents": ["hr"]` to `POST /ask`. The names are `asset`, `hr` and `documents`. Without it, as in Slack,
  all three may be used.

After changing something in `web/`, run `docker compose up -d --build web`. That also runs its tests. You don't need Node on this computer.

### Users and their agents

People sign in with Microsoft Entra ID, Azure's sign-in service, and see only the agents that their roles allow. The agents' service checks
each person's signed token on every question, so changing the web page doesn't get around it. It is free for roles given to single users.
Giving a role to a group needs a paid Entra plan.

| Role | Allows |
|---|---|
| MongoDB agent (`ask.asset`) | Machines |
| Databricks agent (`ask.hr`) | Staff and work orders |
| Documents agent (`ask.documents`) | Manuals, procedures and repair reports. These reports name the staff who did the work |

**Set it up once.** This needs `az login` as somebody who may register apps. It creates the sign-in app and its three roles, and gives you all
three. There is no secret.

```bash
echo "tenant_id = \"$(az account show --query tenantId -o tsv)\"" > infrastructure/signin/terraform.tfvars
terraform -chdir=infrastructure/signin init
terraform -chdir=infrastructure/signin apply
terraform -chdir=infrastructure/signin output -raw settings     # Put these three lines in .env
docker compose up -d --build
```

**Add a user**

1. In the [Entra admin center](https://entra.microsoft.com), open **Users > New user > Create new user**. Type a name, and note the
   password: the person changes it at the first sign-in.
2. Add the person and their roles to `infrastructure/signin/terraform.tfvars`, which git ignores:

   ```hcl
   user_roles = {
     "<user name>@<your directory>.onmicrosoft.com" = ["ask.asset", "ask.documents"]
   }
   ```

3. Run `terraform -chdir=infrastructure/signin apply`. Read the plan before typing `yes`. Don't list yourself: you already have every role.

To see who has which role, open **Enterprise apps > Digital Twin Assistant > Users and groups**.
`terraform -chdir=infrastructure/signin output -raw users_page` prints its address. Change roles in the file, not on that page: Terraform puts
back a role that is removed there, and doesn't know about one that is added there.

Three users to show the difference:

| User | Roles | Sees |
|---|---|---|
| Maintenance engineer | All three | All agents |
| HR planner | Databricks agent | Only Databricks |
| Technician | MongoDB agent, Documents agent | No staff |

To see the page as another user, sign out and sign in again, or use a private window.

**Take access away:** remove the role from `user_roles` and run `terraform apply` again. It works from the next sign-in, at most about an hour and a half later, when the old
token ends. Somebody without any role can't sign in.

**Turn sign-in off:** put a `#` in front of `WEB_SIGN_IN` in `.env`, then `docker compose up -d`. Everyone on this computer can then use every
agent. The server refuses this on any address other than `localhost`.

The agents' log shows who asked which agents, by their ID in the directory, and what was refused: `docker compose logs agents | grep who=`.

## Use it from Slack

Mention the bot in an allowed channel, and it answers in the thread. It connects out to Slack, so it works from this
computer without a public address. Everyone in the channel sees the answers.

You need three values from Slack. `connect_slack.py` tests the two tokens and saves all three in `.env`:

| In `.env` | Name in Slack | Starts with | Secret |
|---|---|---|---|
| `SLACK_BOT_TOKEN` | Bot User OAuth Token | `xoxb-` | Yes |
| `SLACK_APP_TOKEN` | App-Level Token | `xapp-` | Yes |
| `SLACK_CHANNELS` | Channel ID | `C` or `G` | No |

1. **Create the app.** At <https://api.slack.com/apps>, choose **Create New App > From a manifest**, pick the workspace, and
   paste [slack_app.json](slack_app.json). It sets the bot's name, its permissions and Socket Mode.
2. **Get the bot token.** Open **OAuth & Permissions**, choose **Install to Workspace** and allow it. Then copy the
   **Bot User OAuth Token**. Some workspaces need an admin to approve the app first.
3. **Get the app token.** Open **Basic Information**, scroll to **App-Level Tokens** and choose **Generate Token and Scopes**.
   Give it any name, add the scope `connections:write`, choose **Generate**, and copy the token.
4. **Get the channel ID.** In Slack, open the channel and click its name at the top. The ID is at the bottom of the **About**
   tab. Use the ID, not the channel's name.
5. **Save them.** This asks for the two tokens without showing them. For more than one channel, put a space between the IDs:

   ```bash
   uv run python -m scripts.connect_slack <channel ID>
   ```

6. **Start the bot,** and invite it in the channel with `/invite @Twin`:

   ```bash
   docker compose --profile slack up -d --build
   ```

Anyone with the bot token can post as the bot, so never put the tokens in git or in a message. To replace one, create a new one
on the same Slack page, then repeat steps 5 and 6. For Azure, the tokens go in Key Vault instead: see
[Secrets in Key Vault](#secrets-in-key-vault).

Without a `MODEL`, it understands only simple questions and lists what it finds.

The bot runs on this computer and asks the agents here. To ask the ones in [Azure](#azure), set `SLACK_AGENTS_URL` to their
address with `/ask`, and `SLACK_AGENTS_API_KEY` to `agents-api-key` from Key Vault, then run
`docker compose --profile slack up -d slack`. The bot itself still needs this computer to be on. To run the bot in Azure too, set
`slack_channels` and save its two tokens in Key Vault: see step 3 of [Azure](#azure).

## Questions to try

Ask these in Slack, on the agents' page or in Claude Desktop. They were tried two or three times each on 27 December 2026 with
`openai:gpt-4.1-mini`, and all were right in the latest run. A model's answers vary, so try them again before a demo. The answers fit the sample data.

**For a short demo,** ask these five in order:

1. Which machines are in alarm?
2. How tight must the bearing cap bolts of a compressor's drive-end bearing be?
3. Who is on call today?
4. CP-201 is in alarm. What is wrong, how do we fix it, and who at its site may do it today?
5. What is the procedure for overhauling a gearbox?

The fourth uses all three agents. The last shows that the agents say so when no document covers something.

### Machines, from MongoDB

| Question | Expected answer |
|---|---|
| Which machines are in alarm? | CP-201 and GT-401 |
| Which sensors on CP-201 are past their alarm limits? | Vibration and bearing temperature |
| What are the health score and remaining life of CP-201? | About 39 of 100, and 21 days |
| Which machines are stopped? | GT-501 |
| Is the bearing temperature of compressor CP-601 past its alarm limit, and what are its latest reading and its limit? | Not yet: about 99.7 °C, and the limit is 105 °C |

### Staff and work orders, from Databricks

| Question | Expected answer |
|---|---|
| Who is on call today? | One person at each of the six sites |
| Whose certifications have already expired? | Includes Jonas Eriksen and Bianca Moretti |
| Which staff are contractors? | Six people |
| Who has a pending leave request? | The names and dates |
| Which work orders are open? | Four: for CP-201 and GT-401, not assigned yet, and for CP-601 and GT-301 |

### Documents, from the PDFs

The PDFs are in Azure storage, and their text and vector index in MongoDB. A question searches only MongoDB. The first three use
other words than the PDF, which a search by keyword could miss.

| Question | Expected answer | Document |
|---|---|---|
| My coworker went home and left a padlock on the machine. Can I cut it off? | No. Only the safety manager may have it removed, after calling them | SAF-001 |
| I smell rotten eggs near the compressor. What should I do? | Leave across the wind and uphill, then sound the alarm. Don't rely on smell | SAF-002 |
| May I remove a colleague's lock after they have gone home? | Only the safety manager may have it removed | SAF-001 |
| What does the procedure say to do first when a gas turbine's exhaust temperature is past its alarm limit? | Lower the load by 10 percent at once | SOP-GT-003 |
| How tight must the bearing cap bolts of a compressor's drive-end bearing be? | 280 Nm | SOP-CP-004, version 3 |
| May a cracked gas turbine fuel nozzle be welded? | No, always replace it | SOP-GT-005 |
| How often should a compressor's lubricating oil be changed? | Every 4,000 running hours | MAN-CP-001 |
| How long should we let the turbine cool before cleaning the fuel nozzles? | 24 hours, on the turning gear | SOP-GT-005 |
| What did we learn the last time CP-201's drive-end bearing was replaced? | Check the coupling's alignment first | REP-WO-5201 |
| What caused the uneven exhaust temperature on GT-401 last time? | Dirty fuel nozzles, because of a damaged fuel gas filter | REP-WO-4401 |
| What is the procedure for overhauling a gearbox? | No document covers it | None |

### More than one agent

| Question | Agents | Expected answer |
|---|---|---|
| CP-201 is in alarm. What is wrong, how do we fix it, and who at its site may do it today? | All three | The drive-end bearing, SOP-CP-002 and SOP-CP-004, and Priya Venkatesan and Mateo Villanueva |
| GT-401 is in alarm. Who at its site may repair it, and are they available today? | asset, hr | Only Magnus Thorvald, who is on leave |
| Which machines are in alarm, and what do their health scores mean we should do? | asset, documents | CP-201 first: stop and repair within 24 hours. GT-401: repair within 7 days |
| GT-401's exhaust temperature is high. What should we check first, and what did we find last time? | asset, documents, sometimes hr | Lower the load by 10 percent, and check the fuel gas filter, which was damaged last time |

### Questions it can get wrong

| Question | What went wrong |
|---|---|
| Is any machine not in alarm yet but showing an early warning? | It said no, and missed CP-601 |
| How has the bearing temperature of CP-601 changed this week? | It missed the latest readings, or found none |
| The turbine is running too hot. What do I do first? | It doesn't know which turbine, and can pick a healthy one. Name the machine or the reading |

### See where an answer came from

In the reply to `POST /ask`, `steps` lists the agents and their tools. For Slack, look at the gateway's log after a question:

```bash
docker compose logs gateway --since 5m | grep gateway.audit
```

`agent=documents tool='documents_search' outcome=ok` means that the vector index in MongoDB was used.

## Tools

The gateway puts the server's name in front of each tool's name.

| Tool | What it returns |
|---|---|
| `digital_twin_search_assets` | Machines and parts by type, site or status, and always every machine in alarm |
| `digital_twin_get_asset` | One asset with its design limits, latest readings and every part below it |
| `digital_twin_get_telemetry` | Sensor readings averaged by minute, hour or day, at most 500 rows |
| `digital_twin_get_asset_health` | Newest health prediction, sensors past their alarm limit, and the last 10 events |
| `databricks_search_staff` | Staff with job title, department, site and manager. Can be limited to contractors, or to who reports to a manager |
| `databricks_get_leave_requests` | Annual, parental and training leave. Never sick leave |
| `databricks_get_shift_roster` | Who is on shift and on call, for up to 14 days |
| `databricks_find_certified_staff` | Active staff whose certification is valid on a day |
| `databricks_get_expiring_certifications` | Certifications that expire soon or already have |
| `databricks_find_repair_staff` | Who has every certification a machine's repair needs, with their shift, leave and earlier jobs on it, and who may not do it and why. For the agents, code takes the certifications from the machine's record, so this needs the MongoDB agent too |
| `databricks_get_work_orders` | Work on a machine: what was done or is open, and who has it |
| `documents_search` | Passages from the approved documents that mean the same as the question, with document, version and page |
| `documents_get` | One whole document |
| `documents_list` | The approved documents, without their text |

## Who may use what

[gateway/policy.toml](gateway/policy.toml) decides:

| Agent | Tools |
|---|---|
| asset | all digital twin tools |
| hr | staff directory, leave, shifts, certifications and work orders |
| documents | document tools |
| developer (you) | everything |

Each caller has its own token, of at least 32 characters. A tool that isn't marked read-only is refused unless
`write_tools` names it. A refused tool and one that doesn't exist get the same answer, so a caller can't find out
what else there is.

The audit log has the agent, tool, outcome (`ok`, `error` or `refused`) and time taken. It leaves out the arguments,
which can hold private data. To see it:

```bash
docker compose logs gateway | grep audit
```

To find out why an answer is wrong, set `LOG_TOOL_ARGUMENTS=1` in `.env`. The agents then log what they ask each tool,
which can include staff names:

```bash
docker compose logs agents | grep arguments=
```

The gateway can also accept Microsoft Entra ID tokens (`AUTH_MODE=entra`, `ENTRA_TENANT_ID`, `ENTRA_AUDIENCE`)
with an app role such as `agent.asset`. That was tested with a test key, not with Entra, and the agents here
still sign in with their own tokens. `compose.yaml` and the Terraform files don't pass these three settings on yet.

## Digital twin in Atlas

Machines, sensor readings, events and health predictions are in a MongoDB database named `digital_twin`. Its
tools say they aren't set up until you connect the gateway to Atlas:

1. In Atlas, create a user with `readWrite` on `digital_twin` to load data, and one with `read` for the gateway.
   Add your IP address to the Network Access list.
2. Add made-up data to both databases, so that they fit together. This asks for the first user's name
   and password, and doesn't show the password. For Databricks it uses your own sign-in, and `DATABRICKS_WAREHOUSE_ID` from `.env`:

   ```bash
   uv run python -m scripts.seed_data
   ```

   It changes nothing where there is data already. `--replace` deletes that first, after asking you, and `--only mongodb` or
   `--only databricks` fills one of them.

3. Save the second user's sign-in. This asks for the user and password, tests them and writes them to `.env`:

   ```bash
   uv run python -m scripts.connect_atlas <cluster address>
   ```

   Then run `docker compose up -d gateway`.

What it adds to MongoDB:

| Collection | Holds | Documents |
|---|---|---|
| `assets` | 6 compression trains, one at each site, each with a gas turbine, a compressor, bearings and a seal, linked by `parent_id` | 36 |
| `telemetry` | 30 days of hourly readings, as a time series | 34,608 |
| `events` | inspections and alarms | 15 |
| `predictions` | daily health score and remaining life | 372 |

To Databricks it adds 60 employees in 5 departments, 93 certifications, 62 leave requests, 3,630 shifts and 151 work orders.

There is something to find:

| Machine | What is wrong | Who may repair it |
|---|---|---|
| `CP-201`, South Station | In alarm: vibration and bearing temperature | Two people there. A third one's certification has expired |
| `GT-401`, West Station | In alarm: exhaust temperature | One person there, who is on leave. The other one's certification has expired |
| `CP-601`, Harbor Station | Not in alarm yet, but its bearing temperature is climbing | Two people there |
| `GT-501`, Central Station | Stopped, for a repair that has started | Two people there |

### How the two databases are connected

| Link | MongoDB | Databricks |
|---|---|---|
| Site | `assets.site` | `employees.site`, `shifts.site` and `work_orders.site`, with the same six names |
| Machine | `assets.asset_id` | `work_orders.asset_id`: who worked on it, and what is still open |
| Skill | `assets.repair_certifications`: what a repair needs | `certifications.name`: who has it, and until when |
| Inspection | `events.work_order_id` | `work_orders.work_order_id` |

So "Who at the site of CP-201 may repair it, and who is on shift?" is answered from both: the asset agent finds the site and the
certifications, and the hr agent finds the people.

The dates follow the day you load the data. The roster runs from 30 days before it to 90 days after it, and the alarm is on the
last day or two before it. Load both again with `--replace` when they get old, such as before a demo.

## Documents in Azure storage

The PDFs are in Azure Data Lake Storage (ADLS). MongoDB holds a copy of their text in short passages, each with a vector that
stands for its meaning, in the collection `document_chunks`. The documents agent searches that copy, so it needs no access to the
storage. The 15 sample PDFs are invented, and fit the machines, limits, certifications and work orders.

1. Create the storage. It has its own folder, so deleting the app doesn't delete the files. Put your `subscription_id` in
   `infrastructure/documents/terraform.tfvars`, then:

   ```bash
   terraform -chdir=infrastructure/documents init
   terraform -chdir=infrastructure/documents apply
   ```

   Put the address it prints in `.env` as `DOCUMENTS_URL`.
2. Make the sample PDFs and copy them to Azure. This needs `az login`. If Azure refuses, wait a few minutes: the new
   permission takes time to work.

   ```bash
   uv run --group documents python -m scripts.make_documents
   uv run --group documents python -m scripts.load_documents upload
   ```

3. Put their text in MongoDB. This asks for a MongoDB user who may write, and needs `OPENAI_API_KEY`:

   ```bash
   uv run --group documents python -m scripts.load_documents index
   ```

**To add your own PDF,** upload it in the Azure portal and set its metadata: `document_id`, `title`, `type`, `version`, `status` and
`applies_to` (`compressor`, `gas turbine`, or both with a comma). A repair report can also have `asset_id`. Then run step 3 again: it
reads only what changed. A scanned PDF has no text, so it is skipped.

Only documents whose `status` is `approved` are loaded. To take one out, change its status and run step 3. Two of the samples are left
out for this reason: an old version of `SOP-CP-004` and a draft.

**What leaves your systems:** the text goes to OpenAI to make the vectors, and each question too. Get approval before you load real
company documents.

**What it costs:** cents a month for the storage, and a fraction of a cent to load the samples. The vector index is in your Atlas cluster.

## Databricks

The Databricks tools read staff tables with Databricks Connect.

They use your own sign-in, the `DEFAULT` profile in `~/.databrickscfg`. Docker can't use that, so they run on this
computer, and the gateway calls them. Keep this running in a second terminal:

```bash
uv run --group databricks python -m mcp_servers.digital_twin_databricks.local
```

`DATABRICKS_MCP_URL` and `DATABRICKS_MCP_TOKEN` in `.env` connect the gateway to it. After changing them, run
`docker compose up -d gateway`. If the sign-in has expired, run `databricks auth login --profile DEFAULT`.

Staff, leave, shifts, certifications and work orders come from the tables `employees`, `departments`, `leave_requests`, `shifts`,
`certifications` and `work_orders` in `digital_twin_hr.hr`, also invented. [seed_data.py](scripts/seed_data.py) creates and fills
them. The tools give names, but no emails and no sick leave. The supervisor can ask the hr agent, so anyone who can ask the
agents, such as everyone in an allowed Slack channel, can get these answers.

The staff tools refuse a site or certification that doesn't exist and list the real ones, because an empty list would look as if
nobody is there or qualified.

**What it costs:** questions use serverless compute while they run.

### Staff from a SQL warehouse

In Azure there is no profile, so the staff tools read the tables through a Databricks SQL warehouse, as a service
principal. This was tested on this computer and in Azure.

1. In Databricks, create a service principal with an OAuth secret. Give it **Can use** on the warehouse, and in SQL:

   ```sql
   GRANT USE CATALOG ON CATALOG digital_twin_hr TO `<application ID>`;
   GRANT USE SCHEMA, SELECT ON SCHEMA digital_twin_hr.hr TO `<application ID>`;
   ```

2. For Azure, set `databricks` in `terraform.tfvars`: see [Azure](#azure). To try it on this computer, set
   `DATABRICKS_WAREHOUSE_ID`, `DATABRICKS_HOST`, `DATABRICKS_CLIENT_ID` and `DATABRICKS_CLIENT_SECRET` in `.env`, take out
   `DATABRICKS_MCP_URL`, and run `docker compose up -d`.

A question starts a stopped warehouse, which costs money until it stops again, so give it a short auto-stop time. If it
isn't ready within 50 seconds, the tools say it is still starting.

## Settings

All are in `.env`, which git ignores. [.env.example](.env.example) is the template. After a change, run
`docker compose up -d`.

| Setting | For | Set by |
|---|---|---|
| `GATEWAY_TOKEN_ASSET`, `_HR`, `_DOCUMENTS`, `_DEVELOPER` | Each caller's gateway token | `setup_env.py` |
| `AGENTS_API_KEY` | Calling the agents | `setup_env.py` |
| `DIGITAL_TWIN_MONGODB_URI` | MongoDB Atlas | `connect_atlas.py` |
| `DATABRICKS_MCP_TOKEN` | Gateway's token for the Databricks tools on this computer | `setup_env.py` |
| `DATABRICKS_MCP_URL` | Address of those tools | you |
| `DOCUMENTS_URL` | Where the PDFs are, for `load_documents.py`. The apps don't need it | you, from Terraform |
| `DATABRICKS_WAREHOUSE_ID` | SQL warehouse for the staff tables, when the Databricks tools run inside the gateway | you |
| `DATABRICKS_HOST`, `DATABRICKS_CLIENT_ID`, `DATABRICKS_CLIENT_SECRET` | Service principal for the warehouse, when the Databricks tools run inside the gateway | you |
| `MODEL`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` | The agents' model, such as `openai:gpt-4.1-mini`, and its provider's key. The gateway also uses the OpenAI key, to search the documents | you |
| `WEB_SIGN_IN`, `SIGN_IN_TENANT_ID`, `SIGN_IN_CLIENT_ID` | [Sign-in on the web page](#users-and-their-agents). None is a secret | you, from Terraform |
| `TZ` | The time zone of the gateway and agents, such as `America/Chicago`, for questions about today. UTC when left out | you |
| `LOG_TOOL_ARGUMENTS` | `1` logs what the agents ask each tool, which can include staff names | you |
| `SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN`, `SLACK_CHANNELS` | Slack bot | `connect_slack.py` |
| `CLAUDE_DESKTOP_GATEWAY_URL`, `CLAUDE_DESKTOP_GATEWAY_TOKEN` | Lets Claude Desktop use the gateway in Azure. Without them it uses the one here | you |
| `SLACK_AGENTS_URL`, `SLACK_AGENTS_API_KEY` | Lets the Slack bot ask the agents in Azure. Without them it asks the ones here | you |

## Azure

```mermaid
flowchart TB
    user["People and apps"]
    mcp["MCP clients outside Azure"]
    subgraph rg["Resource group"]
        subgraph env["Container Apps environment"]
            agents["agents app<br/>public, 0 to 2 copies"]
            gateway["gateway app<br/>internal by default, 0 to 2 copies"]
            bot["slack app<br/>optional, no address, always 1 copy"]
            page["web app<br/>optional, public, always 1 copy"]
        end
        acr["Container Registry"]
        kv["Key Vault"]
        logs["Log Analytics"]
    end
    atlas[("MongoDB Atlas")]
    warehouse[("Databricks SQL warehouse<br/>optional, staff tables")]

    user -->|HTTPS, API key| agents
    user -->|Microsoft sign-in| page
    page -->|HTTPS, the person's token| agents
    slack["Slack"] <-->|the bot connects out| bot
    bot -->|HTTPS, API key| agents
    agents -->|HTTPS, agent token| gateway
    mcp -.->|if made public| gateway
    gateway --> atlas
    gateway -.-> warehouse
    acr -->|image| env
    kv -->|only each app's own secrets| env
    env --> logs
```

Each app has its own managed identity and can read only the secrets it uses, so the agents can't read the MongoDB
address. Terraform never sees a secret's value. The Slack bot runs there only if you set `slack_channels`. It can read its own
two tokens and the agents' key, and nothing else. The Terraform files don't pass on `LOG_TOOL_ARGUMENTS`, so there the agents don't log arguments.

Cost a month, from Azure's price list for East US 2 and Databricks' US East price, 25 December 2026:

| Part | Cost |
|---|---|
| Gateway and agents, stopped when idle | $0 for about 50 hours of both running, then about $0.05 an hour each |
| Slack bot, and the web page, each always running | each about $6 while it mostly waits, at most about $20. It also uses the free hours above |
| Container Registry, Basic | about $5 |
| Key Vault and logs | cents (the first 5 GB of logs are free, and logging stops at 0.1 GB a day) |
| MongoDB Atlas | $0 on the free tier (512 MB) |
| Databricks SQL warehouse | depends on use: it costs while it runs |
| Azure API Management, if you add it later | about $48 (Developer) or $150 (Basic v2) |
| Model calls | depends on use |

You need an Azure subscription, the Azure CLI (`az login`) and a MongoDB Atlas cluster. Terraform doesn't create the cluster.

1. Copy `infrastructure/terraform.tfvars.example` to `infrastructure/terraform.tfvars` and fill in the
   subscription. In `infrastructure/`, run `terraform init` and `terraform apply`. It prints the names you need.
2. Build the image for Azure and push it:

   ```bash
   az acr login --name <registry> && docker buildx build --platform linux/amd64 -t <registry>.azurecr.io/azure-mcp-platform:v1 --push .
   ```

3. Put the secrets in Key Vault. The script makes the tokens and asks for the MongoDB address:

   ```bash
   python3 scripts/azure_secrets.py <key vault>
   ```

   Paste the whole MongoDB address with its real user and password: Atlas shows only `<db_username>:<db_password>`. The
   script skips secrets that already exist, so replace a wrong one with `az keyvault secret set`.

   For the Slack bot, add `slack-bot-token slack-app-token` to the command and set `slack_channels` in `terraform.tfvars`.

   For a model or Databricks, add the names of their secrets to the command: `anthropic-api-key`, `openai-api-key` or
   `databricks-client-secret`. List the same names in `optional_secrets` in `terraform.tfvars`, and set `model` or
   `databricks` there. `databricks` takes `host`, `client_id` and `warehouse_id`: see
   [Staff from a SQL warehouse](#staff-from-a-sql-warehouse).

   For the web page, do these three things too:

   - Set `web_sign_in_client_id` in `terraform.tfvars` to `SIGN_IN_CLIENT_ID` from `.env`: see [Users and their agents](#users-and-their-agents).
   - Push its own image: `docker buildx build --platform linux/amd64 -t <registry>.azurecr.io/azure-mcp-platform-web:v1 --push web`
   - Let the sign-in app accept its address. `terraform output -raw web_url` shows it. Put it in `infrastructure/signin/terraform.tfvars` as
     `azure_page_url`, without a slash at the end, and run `terraform apply` in that folder.

4. Set `time_zone`, such as `America/Chicago`, and `deploy_apps = true` in `terraform.tfvars` and run `terraform apply` again. It prints the addresses.

The gateway is reachable only from inside Azure unless you set `public_gateway = true`, which Claude Code on
your computer would need. `terraform destroy` removes everything it created.

Azure has its own `agents-api-key`, different from the one in `.env`. The agents' address is public: `terraform output
agents_url` shows it. Only the API key protects it, and anyone can open `/docs`.

**Outgoing addresses aren't fixed.** The apps can use any of several hundred, shared with other Azure customers, and may
switch when they restart:

- **Atlas** must accept them. For a demo with invented data, `0.0.0.0/0` in Network Access works, but it lets any address
  try to sign in. Remove it afterwards, and use private networking before real data goes in.
- **OpenAI** refuses them if your project or your whole organization has an IP allowlist, and then every question fails with a 500.
  Add the current addresses of the agents and the gateway to the allowlist that covers the key's project. That works only until they
  change. To fix it for good, give the environment one address with a NAT gateway.

  Each app has its own address. This shows the current one, and works only while the app is awake. Run it for `mcp-poc-gateway` too:

  ```bash
  az containerapp exec -g mcp-poc-rg -n mcp-poc-agents \
    --command "python -c \"import urllib.request as u; print(u.urlopen('https://api.ipify.org').read().decode())\""
  ```

This shows why a question failed:

```bash
az containerapp logs show -n mcp-poc-agents -g mcp-poc-rg --tail 100 --format text
```

### Logs in Azure

All the apps write to the Log Analytics workspace `mcp-poc-logs`. It keeps them for 30 days in its own tables, not in blobs. In the
portal, open the workspace, choose **Logs**, switch to **KQL mode**, and run this to see which agent used which tool:

```kusto
ContainerAppConsoleLogs_CL
| where TimeGenerated > ago(24h)
| where ContainerAppName_s == "mcp-poc-gateway" and Log_s has "gateway.audit"
| project TimeGenerated, Log_s
| order by TimeGenerated desc
```

New lines take a few minutes to appear. `ContainerAppSystemLogs_CL` says why an app didn't start. The log has the agent, tool, result and
duration, not the question or the answer. Deleting everything in Azure deletes the logs too.

### Secrets in Key Vault

`scripts/azure_secrets.py` asks you for five values and makes the other five itself. With OpenAI, Databricks and Slack in use, the Key Vault
then has these ten.

**You paste these.** `.env` is a file in the project folder:

| Secret | Used by | What it is for | Name in `.env` | Where to get it, or a new one |
|---|---|---|---|---|
| `digital-twin-mongodb-uri` | gateway | Reading the machines and the document chunks | `DIGITAL_TWIN_MONGODB_URI` | Atlas: **Connect > Drivers** gives the address. Put in the read-only user and its password. Atlas doesn't show passwords again: set a new one under **Database Access** |
| `openai-api-key` | gateway, agents | The model, and searching the documents | `OPENAI_API_KEY` | [OpenAI API keys](https://platform.openai.com/api-keys). A key is shown only once |
| `databricks-client-secret` | gateway | Signing in to Databricks as the service principal | `DATABRICKS_CLIENT_SECRET` | Databricks: the service principal's **Secrets** tab. Shown only once |
| `slack-bot-token` | slack | Reading questions and replying | `SLACK_BOT_TOKEN` | [Slack apps](https://api.slack.com/apps): your app, **OAuth & Permissions**, **Bot User OAuth Token**. Starts with `xoxb-` |
| `slack-app-token` | slack | Keeping the connection to Slack open | `SLACK_APP_TOKEN` | The same app, **Basic Information**, **App-Level Tokens**. Starts with `xapp-` |

**The script makes these.** They are random, and different from the ones in `.env`, which are only for your Mac:

| Secret | Used by | What it is for |
|---|---|---|
| `agents-api-key` | agents, slack | Lets the Slack bot, and your own tests, ask the agents |
| `gateway-token-asset` | gateway, agents | Tells the gateway that a call comes from the MongoDB agent |
| `gateway-token-hr` | gateway, agents | The same for the Databricks agent |
| `gateway-token-documents` | gateway, agents | The same for the Documents agent |
| `gateway-token-developer` | gateway | For you, in Claude Desktop or Claude Code. It may use every tool |

#### Find a secret in Azure

**In the portal:** search for the key vault, then **Objects > Secrets**. Choose a name, then its current version, then **Show Secret Value**.
**Enabled** only means that the secret may be used. It doesn't say that the value is right.

**In a terminal,** list the names. This is safe to show in the video:

```bash
az keyvault secret list --vault-name <key vault> --query "[].{name:name, enabled:attributes.enabled}" -o table
```

Copy one value to the clipboard without showing it:

```bash
az keyvault secret show --vault-name <key vault> --name agents-api-key --query value -o tsv | tr -d '\n' | pbcopy
```

If it says that access is denied, sign in with the account that ran Terraform. Being Owner isn't enough: reading values needs the role
**Key Vault Secrets Officer** or **Key Vault Secrets User**.

#### Replace a secret

The script skips names that already exist, so write over the value. It asks for the new one without showing it:

```bash
read -rs "VALUE?New value: " && printf %s "$VALUE" | az keyvault secret set --vault-name <key vault> --name openai-api-key --file /dev/stdin -o none; unset VALUE
```

Then restart each app under **Used by**. Azure can take up to 30 minutes to use the new value:

```bash
APP=mcp-poc-agents
az containerapp revision restart -g mcp-poc-rg -n $APP \
  --revision "$(az containerapp show -g mcp-poc-rg -n $APP --query properties.latestRevisionName -o tsv)"
```

**Never show a value in the video, in a chat or in a screenshot.** If one gets out, replace it where it came from and delete the old one.

## Add a database

Copy one of the folders in [mcp_servers](mcp_servers), add it to [gateway/registry.py](gateway/registry.py), and
give agents its tools in `policy.toml`. To move a server into its own container later, set for example
`DIGITAL_TWIN_MCP_URL`. Give it a token with `DIGITAL_TWIN_MCP_TOKEN`.

## Tests

```bash
uv run pytest
```

`test_stack.py` needs the containers running, and the Databricks tools too if `DATABRICKS_MCP_URL` is set. With a SQL warehouse it starts it.
`uv run pytest -m "not stack"` skips it. One MongoDB test is skipped unless `DIGITAL_TWIN_TEST_URI` is set, and one test
of the scripted answers is skipped when `MODEL` is set.

To check the Azure files without an Azure account, run `terraform init` and `terraform test` in `infrastructure/`.

### Test the answers

39 questions with known answers show how far a model can be trusted, and let you compare models:

```bash
uv run python -m evals.run
```

It asks each question three times, because a model's answers vary, and takes about 2 minutes. The containers and the
Databricks tools must be running, and it costs model calls. `uv run python -m evals.run --times 1 hr-` runs only the staff
questions, once. Full answers go to `evals/results/`, which git ignores.

The expected machine, staff and roster answers come from the live data, through the same tools as the agents use, so a
mistake in a tool or its data wouldn't show. The questions are in [questions.py](evals/questions.py). Fixed rules do the grading. They check
facts, not whether advice is good or safe, so read the answers too.

Results with `openai:gpt-4.1-mini` on 28 December 2026: 112 of 114, with the 38 questions there were then. One answer gave a pressure as a
24-hour range instead of the latest reading, and one left out that GT-401's repair is due within 7 days. An earlier run had two serious mistakes,
about someone whose certification had expired and about machines in alarm. Code now checks both, but still check the machine's readings and
who is certified before you act. The code has changed a little since that run: agents can no longer guess a machine's site.

## Troubleshooting

| What you see | What to do |
|---|---|
| The gateway can't start | `docker compose logs gateway` names the setting that is missing or too short |
| "The digital twin isn't set up" | Run `connect_atlas.py`, then `docker compose up -d gateway` |
| "MongoDB couldn't answer", or an answer says that the machine data is unavailable or timed out | Check that Atlas's Network Access list has your current address, which `curl -s https://api.ipify.org` shows. It changes with your network or VPN. In Azure, also check that `digital-twin-mongodb-uri` has the user and password in it |
| "Databricks tables aren't connected" | Start `mcp_servers.digital_twin_databricks.local` and set `DATABRICKS_MCP_URL`, or set up a [SQL warehouse](#staff-from-a-sql-warehouse) |
| "The Databricks SQL warehouse is still starting" | Ask again in a minute |
| All Databricks tools are missing or fail | Check that `mcp_servers.digital_twin_databricks.local` is still running, and sign in again if needed |
| "The ... agent has no tool called ..." | The policy doesn't allow it, or it doesn't exist. See `gateway/policy.toml` |
| `mode` is "scripted, no model" although you set a model | The setting is `MODEL`, not `OPENAI_MODEL`, and needs the provider in front: `openai:gpt-4.1-mini`. Then run `docker compose up -d` |
| "The ... agent's data source is unavailable" | It got no tools. For the hr agent, check the [SQL warehouse](#staff-from-a-sql-warehouse) settings, or start `mcp_servers.digital_twin_databricks.local` |
| "No site has that name" or "No certification has that name" | Use one of the names in the message |
| Answers about today are a day off | Set `TZ` in `.env` to your time zone, or `time_zone` in `terraform.tfvars` for Azure |
| In Azure, every question gives a 500, and the log says "Your IP is not authorized" | OpenAI's IP allowlist doesn't have the app's current address. See [Azure](#azure) |
| In Azure, the web page opens but every question fails | The agents app may be stopped. In the portal, open `mcp-poc-agents` and choose **Start** |
| 401 from the gateway or agents | The token or key doesn't match `.env`. Run `docker compose up -d` after changing it |
| Changed code has no effect | `docker compose up -d --build`. For the Databricks tools, also stop and start `mcp_servers.digital_twin_databricks.local` |
| "No documents have been loaded" or "The documents can't be searched" | Run `load_documents.py index`, and check `OPENAI_API_KEY`: see [Documents in Azure storage](#documents-in-azure-storage) |
| An answer uses an old document | Upload the new version, mark the old one `superseded`, and run `load_documents.py index` |
| The Slack bot stays quiet | Invite it to the channel, and check that `SLACK_CHANNELS` has the channel's ID |

## Project layout

```
gateway/              The one address for MCP clients
  auth.py             Tokens, Entra ID and the policy
  policy.toml         Which agent may use which tools
  registry.py         Which MCP servers are behind the gateway
  routing.py          Checks each call and writes the audit log
mcp_servers/
  digital_twin_mongodb/     MongoDB tools
  digital_twin_documents/   Searches the text of the PDFs
  digital_twin_databricks/  Staff tools, and local.py to run them on this computer
agents/
  main.py             Web service with POST /ask
  supervisor.py       The LangGraph workflow
  asset_mongodb_agent.py   Machines, from MongoDB
  hr_databricks_agent.py   Staff, from Databricks tables
  documents_adls_agent.py  Manuals and procedures, from PDFs in Azure storage
  specialist.py       What all three agents share
  gateway_client.py   Turns MCP tools into LangChain tools
  plain.py            Readable answers when there is no model
  slack_bot.py        Slack bot
  users.py            Who is asking, and which agents they may use
web/                  The web page (src/) and the Node server behind it (server.js)
scripts/              Setup, sign-in, made-up data (seed_data.py), sample PDFs (make_documents.py) and loading them
                      (load_documents.py)
infrastructure/       Terraform for the app in Azure
  documents/          Terraform for the storage of the PDFs, on its own
  signin/             Terraform for the web page's sign-in and roles, on its own
evals/                Questions with known answers, to test the agents' model
tests/
compose.yaml          Gateway, agents, web page and the optional Slack bot
Dockerfile            One image for all three
slack_app.json        Slack app manifest
images/               The picture at the top of this page
```

## Before production

Sign-in for Slack and Claude users too, private networking, rate limits, tracing with Application Insights, and a thorough
check of the agents' answers with the model you choose. For real documents: approval to send their text to OpenAI, someone who
keeps versions and approvals right, and loading that starts by itself when a file changes.

## License

[MIT](LICENSE)
