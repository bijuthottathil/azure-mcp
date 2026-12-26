# Azure MCP platform (proof of concept)

One MCP gateway in front of MongoDB, Databricks Vector Search and PostgreSQL, and three LangGraph agents that
use it, over a digital twin of gas turbines and compressors. All the data is invented and describes no real
equipment. It runs on your computer now. The files to run it on Azure Container Apps are written but not yet used.

```
Claude Code, other MCP clients ──┐
                                 ├─> gateway ─┬─> Digital twin tools ─> assets, telemetry, health (MongoDB)
question ─> supervisor ─> agents ┘   :8200    ├─> Databricks tools ───> manuals, procedures
            :8300   asset                     └─> PostgreSQL tools ───> work orders, spare parts, costs
                    knowledge
                    analytics
```

- The **gateway** checks who is calling, shows each caller only its own tools, checks every call and logs it.
- The **three MCP servers** run inside the gateway, so you pay for one container instead of four.
- The **supervisor** gives tasks to the agents, reads what they found, and may ask for more before it answers.
- The agents have no database passwords. All 15 tools only read.

## What is real and what is a stand-in

| Part | Now | To make it real |
|---|---|---|
| Gateway, access control, audit log | Real | |
| MongoDB | Real, in your Atlas cluster, with made-up data | See [Digital twin in Atlas](#digital-twin-in-atlas) |
| PostgreSQL | A real server in Docker, with made-up data | Set `POSTGRES_URL` |
| Databricks | Real, with your own sign-in, while its server runs on this computer | See [Databricks](#databricks) |
| The agents' reasoning | **Stand-in**: fixed keyword rules | Set `MODEL` and its key |
| Azure | Terraform validated, **never deployed** | See [Azure](#azure) |

## Run it

You need Docker. The first command makes `.env` with random passwords, once.

```bash
python3 scripts/setup_env.py
```

```bash
docker compose up -d --build
```

`docker compose stop` stops it and keeps the data.

## Use it from Claude Code

Open this folder in VS Code, and in its terminal run:

```bash
claude
```

Approve the `azure-mcp-gateway` server when asked. `/mcp` shows whether it is connected. Then ask, for example:

- Which compressor is in trouble, and why?
- Will the spare part for CP-201 arrive before the machine is predicted to fail?
- Which site cost the most to maintain this year?
- Which machines in Databricks have active critical alarms, and what does the procedure say?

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

## Use the agents

Open <http://127.0.0.1:8300/docs>, choose **Authorize**, paste `AGENTS_API_KEY` from `.env`, and try `POST /ask`.
The answer lists which agents worked and which tools they called.

To make them reason, put `MODEL` and that provider's key in `.env`, then run `docker compose up -d`. Each
question then costs several model calls.

## Use it from Slack

Mention the bot in an allowed channel, and it answers in the thread. It connects out to Slack, so it works from this
computer without a public address. Everyone in the channel sees the answers.

1. At <https://api.slack.com/apps>, choose **Create New App > From a manifest**, pick the workspace, and paste
   [slack_app.json](slack_app.json). Then **Install to Workspace**.
2. Under **Basic Information > App-Level Tokens**, generate a token with the scope `connections:write`.
3. Save both tokens. This asks for them and tests them:

   ```bash
   uv run python -m scripts.connect_slack <channel ID>
   ```

4. Start the bot, and invite it in the channel with `/invite @Twin`:

   ```bash
   docker compose --profile slack up -d --build
   ```

Without a `MODEL`, it understands only simple questions and lists what it finds.

## Who may use what

[gateway/policy.toml](gateway/policy.toml) decides:

| Agent | Tools |
|---|---|
| asset | all digital twin tools, work orders, spare parts, Databricks equipment and alarms |
| knowledge | Databricks document tools |
| analytics | maintenance costs, spare parts, asset search |
| developer (you) | everything |

A tool that isn't marked read-only is refused unless `write_tools` names it. To see the audit log:

```bash
docker compose logs gateway | grep audit
```

The gateway can also accept Microsoft Entra ID tokens (`AUTH_MODE=entra`, `ENTRA_TENANT_ID`, `ENTRA_AUDIENCE`)
with an app role such as `agent.asset`. That was tested with a test key, not with Entra, and the agents here
still sign in with their own tokens.

## Digital twin in Atlas

Machines, sensor readings, events and health predictions are in a MongoDB database named `digital_twin`. Its
tools say they aren't set up until you connect the gateway to Atlas:

1. In Atlas, create a user with `readWrite` on `digital_twin` to load data, and one with `read` for the gateway.
   Add your IP address to the Network Access list.
2. Add made-up data. This asks for the first user's connection string and doesn't show it:

   ```bash
   uv run python -m scripts.seed_digital_twin
   ```

3. Save the second user's sign-in. This asks for the user and password, tests them and writes them to `.env`:

   ```bash
   uv run python -m scripts.connect_atlas <cluster address>
   ```

   Then run `docker compose up -d gateway`.

## Databricks

The Databricks tools read the `eka_dev` catalog: equipment, alarm events and work orders with Databricks Connect,
and approved documents with the Vector Search index `eka_dev.knowledge.doc_chunks_index`. Its machines (`K-101`,
`P-201`) are not the ones in MongoDB and PostgreSQL (`GT-101`, `CP-201`).

They use your own sign-in, the `DEFAULT` profile in `~/.databrickscfg`. Docker can't use that, so they run on this
computer, and the gateway calls them. Keep this running in a second terminal:

```bash
uv run --group databricks python -m mcp_servers.databricks.local
```

`DATABRICKS_MCP_URL` and `DATABRICKS_MCP_TOKEN` in `.env` connect the gateway to it. After changing them, run
`docker compose up -d gateway`. Without `DATABRICKS_MCP_URL`, 10 sample documents answer instead, and the table
tools say they aren't connected. If the sign-in has expired, run `databricks auth login --profile DEFAULT`.

Set `DATABRICKS_CATALOG` and `DATABRICKS_VECTOR_INDEX` in `.env` to use a catalog with the same tables.

**What it costs:** table questions use serverless compute while they run. A Vector Search endpoint costs about
$0.28 an hour, even when nobody uses it: about $204 a month.

In Azure there is no profile. The settings there are for a service principal, and only the documents work.

## Azure

Cost a month, from Azure's price list for East US 2 and Databricks' US East price, 25 December 2026:

| Part | Cost |
|---|---|
| Two Container Apps, stopped when idle | $0 for about 50 hours of both running, then about $0.05 an hour each |
| Container Registry, Basic | about $5 |
| Key Vault and logs | cents (the first 5 GB of logs are free, and logging stops at 0.1 GB a day) |
| MongoDB Atlas | $0 on the free tier (512 MB) |
| PostgreSQL Flexible Server, B1ms | about $12.40, plus storage |
| Databricks Vector Search | about $204 while an index exists |
| Azure API Management, if you add it later | about $48 (Developer) or $150 (Basic v2) |
| Model calls | depends on use |

You need an Azure subscription, the Azure CLI (`az login`), a MongoDB Atlas cluster and a PostgreSQL server, or
the [demo PostgreSQL image](#demo-postgresql-image). Terraform here doesn't create the two databases. To fill them with the sample data, run
`uv run python -m scripts.seed` with the settings named at the top of [scripts/seed.py](scripts/seed.py).

1. Copy `infrastructure/terraform.tfvars.example` to `infrastructure/terraform.tfvars` and fill in the
   subscription. In `infrastructure/`, run `terraform init` and `terraform apply`. It prints the names you need.
2. Build the image for Azure and push it:

   ```bash
   az acr login --name <registry> && docker buildx build --platform linux/amd64 -t <registry>.azurecr.io/azure-mcp-platform:v1 --push .
   ```

3. Put the secrets in Key Vault. The script makes the tokens and asks for the database addresses:

   ```bash
   python3 scripts/azure_secrets.py <key vault>
   ```

4. Set `deploy_apps = true` in `terraform.tfvars` and run `terraform apply` again. It prints the addresses.

The gateway is reachable only from inside Azure unless you set `public_gateway = true`, which Claude Code on
your computer would need. `terraform destroy` removes everything it created.

Atlas and PostgreSQL must accept connections from the Container Apps, whose outgoing addresses aren't fixed in
this setup. Use private networking before real data goes in.

## Demo PostgreSQL image

[postgres/Dockerfile](postgres/Dockerfile) builds PostgreSQL with the made-up maintenance data inside. **For demos
only:** in Azure it goes back to that data whenever it restarts, and whoever can pull the image can read the data.
The passwords aren't in it.

Try it on this computer, then go back to the usual database, whose data is untouched:

```bash
docker compose -f compose.yaml -f compose.demo-postgres.yaml up -d --build --wait gateway
```

```bash
docker compose up -d --wait --remove-orphans gateway
```

In Azure, follow the steps above with these changes:

1. Set `demo_postgres = true` in `terraform.tfvars` before the first `terraform apply`.
2. Push this image too:

   ```bash
   docker buildx build --platform linux/amd64 -f postgres/Dockerfile -t <registry>.azurecr.io/azure-mcp-platform-postgres:v1 --push .
   ```

3. Make its passwords with the other secrets. Terraform prints the host as `demo_postgres_host`:

   ```bash
   python3 scripts/azure_secrets.py <key vault> --demo-postgres <host>
   ```

Only apps in the same Container Apps environment can reach it. It always runs, so it costs something even when
nobody uses it.

## Add a database

Copy one of the folders in [mcp_servers](mcp_servers), add it to [gateway/registry.py](gateway/registry.py), and
give agents its tools in `policy.toml`. To move a server into its own container later, set for example
`DIGITAL_TWIN_MCP_URL`. Give it a token with `DIGITAL_TWIN_MCP_TOKEN`.

## Tests

```bash
uv run pytest
```

`test_stack.py` needs the containers running. `uv run pytest -m "not stack"` skips it.

## Before production

Entra ID for the agents too, private networking, rate limits, tracing with Application Insights, and a check of
the agents' answers with a real model.
