# Plans with made-up Azure answers. Run `terraform test`: it needs no Azure account and creates nothing.
mock_provider "azurerm" {
  mock_data "azurerm_client_config" {
    defaults = {
      tenant_id = "00000000-0000-0000-0000-000000000000"
      object_id = "00000000-0000-0000-0000-000000000000"
    }
  }
}
mock_provider "random" {}

variables {
  subscription_id = "00000000-0000-0000-0000-000000000000"
  deploy_apps     = true
}

run "private_unless_asked" {
  command = plan
  variables {
    public_gateway = false # Your own terraform.tfvars is read here too.
  }
  assert {
    condition     = !azurerm_container_app.gateway[0].ingress[0].external_enabled
    error_message = "The gateway must be reachable only from inside unless public_gateway is set."
  }
  assert {
    condition     = contains(keys(local.access), "gateway/digital-twin-mongodb-uri") && !contains(keys(local.access), "agents/digital-twin-mongodb-uri")
    error_message = "Only the gateway may read the database address."
  }
}

run "settings_reach_the_apps" {
  command = plan
  variables {
    time_zone        = "America/Chicago"
    optional_secrets = ["databricks-client-secret"]
    databricks       = { host = "https://example.test", client_id = "id", warehouse_id = "w1" }
  }
  assert {
    condition = alltrue([
      for app in [azurerm_container_app.gateway[0], azurerm_container_app.agents[0]] :
      contains([for e in app.template[0].container[0].env : e.value if e.name == "TZ"], "America/Chicago")
    ])
    error_message = "Both apps need the time zone."
  }
  assert {
    condition     = contains([for e in azurerm_container_app.gateway[0].template[0].container[0].env : e.value if e.name == "DATABRICKS_WAREHOUSE_ID"], "w1")
    error_message = "The gateway needs the SQL warehouse."
  }
  assert {
    condition     = length([for e in azurerm_container_app.agents[0].template[0].container[0].env : e if startswith(e.name, "DATABRICKS")]) == 0
    error_message = "The agents must not get Databricks settings."
  }
}

run "databricks_needs_its_secret" {
  command = plan
  variables {
    optional_secrets = [] # Your own terraform.tfvars is read here too.
    databricks       = { host = "https://example.test", client_id = "id", warehouse_id = "w1" }
  }
  expect_failures = [var.databricks]
}

run "no_slack_bot_unless_asked" {
  command = plan
  variables {
    slack_channels = []
  }
  assert {
    condition     = length(azurerm_container_app.slack) == 0 && !contains(keys(azurerm_user_assigned_identity.app), "slack")
    error_message = "Without channels there must be no Slack bot and no identity for it."
  }
}

run "slack_bot" {
  command = plan
  variables {
    slack_channels = ["C0123456789", "C9876543210"]
  }
  assert {
    condition     = azurerm_container_app.slack[0].template[0].min_replicas == 1 && azurerm_container_app.slack[0].template[0].max_replicas == 1
    error_message = "Exactly one copy must always run."
  }
  assert {
    condition     = length(azurerm_container_app.slack[0].ingress) == 0
    error_message = "The bot needs no address."
  }
  assert {
    condition     = contains([for e in azurerm_container_app.slack[0].template[0].container[0].env : e.value if e.name == "SLACK_CHANNELS"], "C0123456789,C9876543210")
    error_message = "The bot needs its channels."
  }
  assert {
    condition     = toset([for a in values(local.access) : a.secret if a.app == "slack"]) == toset(["slack-bot-token", "slack-app-token", "agents-api-key"])
    error_message = "The bot may read only its own tokens and the agents' key."
  }
}

run "slack_needs_channel_ids" {
  command = plan
  variables {
    slack_channels = ["general"]
  }
  expect_failures = [var.slack_channels]
}

run "no_web_page_unless_asked" {
  command = plan
  variables {
    web_sign_in_client_id = ""
  }
  assert {
    condition     = length(azurerm_container_app.web) == 0 && !contains(keys(azurerm_user_assigned_identity.app), "web")
    error_message = "Without a sign-in app there must be no web page and no identity for it."
  }
  assert {
    condition     = length([for e in azurerm_container_app.agents[0].template[0].container[0].env : e if startswith(e.name, "SIGN_IN")]) == 0
    error_message = "Without a web page the agents must not accept people's tokens."
  }
}

run "web_page" {
  command = plan
  variables {
    web_sign_in_client_id = "11111111-1111-1111-1111-111111111111"
  }
  override_resource {
    target          = azurerm_container_app_environment.this
    override_during = plan
    values = {
      id             = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.App/managedEnvironments/env"
      default_domain = "example.test"
    }
  }
  assert {
    condition     = azurerm_container_app.web[0].template[0].min_replicas == 1 && azurerm_container_app.web[0].template[0].max_replicas == 1
    error_message = "Exactly one copy must run, because sign-ins are in its memory."
  }
  assert {
    condition     = contains([for e in azurerm_container_app.web[0].template[0].container[0].env : e.value if e.name == "PAGE_URL"], "https://mcp-poc-web.example.test")
    error_message = "The page needs its own address."
  }
  assert {
    condition     = contains([for e in azurerm_container_app.web[0].template[0].container[0].env : e.value if e.name == "SIGN_IN"], "entra")
    error_message = "Sign-in must be on."
  }
  assert {
    condition     = length(azurerm_container_app.web[0].secret) == 0 && length([for a in values(local.access) : a if a.app == "web"]) == 0
    error_message = "The page must not get any secret, above all not the agents' key."
  }
  assert {
    condition = alltrue([
      for app in [azurerm_container_app.web[0], azurerm_container_app.agents[0]] :
      contains([for e in app.template[0].container[0].env : e.value if e.name == "SIGN_IN_CLIENT_ID"], "11111111-1111-1111-1111-111111111111")
    ])
    error_message = "The page and the agents must use the same sign-in app."
  }
}

run "web_page_needs_a_client_id" {
  command = plan
  variables {
    web_sign_in_client_id = "Digital Twin Assistant"
  }
  expect_failures = [var.web_sign_in_client_id]
}
