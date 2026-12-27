resource "azurerm_container_app_environment" "this" {
  name                       = "${var.name}-env"
  resource_group_name        = azurerm_resource_group.this.name
  location                   = var.location
  logs_destination           = "log-analytics"
  log_analytics_workspace_id = azurerm_log_analytics_workspace.this.id

  # Azure adds this one itself. Without it here, Terraform would try to remove it from under the apps.
  workload_profile {
    name                  = "Consumption"
    workload_profile_type = "Consumption"
  }
}

locals {
  image = "${azurerm_container_registry.this.login_server}/azure-mcp-platform:${var.image_tag}"

  gateway_settings = merge(
    { PORT = "8200", TZ = var.time_zone },
    var.databricks == null ? {} : {
      DATABRICKS_WAREHOUSE_ID = var.databricks.warehouse_id
      DATABRICKS_HOST         = var.databricks.host
      DATABRICKS_CLIENT_ID    = var.databricks.client_id
    },
  )
}

resource "azurerm_container_app" "gateway" {
  count                        = var.deploy_apps ? 1 : 0
  name                         = "${var.name}-gateway"
  resource_group_name          = azurerm_resource_group.this.name
  container_app_environment_id = azurerm_container_app_environment.this.id
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.app["gateway"].id]
  }
  registry {
    server   = azurerm_container_registry.this.login_server
    identity = azurerm_user_assigned_identity.app["gateway"].id
  }
  dynamic "secret" {
    for_each = toset(values(local.gateway_secrets))
    content {
      name                = secret.value
      identity            = azurerm_user_assigned_identity.app["gateway"].id
      key_vault_secret_id = "${azurerm_key_vault.this.vault_uri}secrets/${secret.value}"
    }
  }

  ingress {
    external_enabled = var.public_gateway
    target_port      = 8200
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    min_replicas = 0 # Costs nothing while nobody uses it. The first call after a pause is slower.
    max_replicas = 2
    container {
      name    = "gateway"
      image   = local.image
      command = ["python", "-m", "gateway.main"]
      cpu     = 0.5
      memory  = "1Gi"
      dynamic "env" {
        for_each = local.gateway_settings
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = local.gateway_secrets
        content {
          name        = env.key
          secret_name = env.value
        }
      }
      readiness_probe {
        transport = "HTTP"
        port      = 8200
        path      = "/healthz"
      }
    }
  }
  depends_on = [azurerm_role_assignment.pull, azurerm_role_assignment.secret]
}

resource "azurerm_container_app" "agents" {
  count                        = var.deploy_apps ? 1 : 0
  name                         = "${var.name}-agents"
  resource_group_name          = azurerm_resource_group.this.name
  container_app_environment_id = azurerm_container_app_environment.this.id
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.app["agents"].id]
  }
  registry {
    server   = azurerm_container_registry.this.login_server
    identity = azurerm_user_assigned_identity.app["agents"].id
  }
  dynamic "secret" {
    for_each = toset(values(local.agents_secrets))
    content {
      name                = secret.value
      identity            = azurerm_user_assigned_identity.app["agents"].id
      key_vault_secret_id = "${azurerm_key_vault.this.vault_uri}secrets/${secret.value}"
    }
  }

  ingress {
    external_enabled = true
    target_port      = 8300
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    min_replicas = 0
    max_replicas = 2
    container {
      name    = "agents"
      image   = local.image
      command = ["python", "-m", "agents.main"]
      cpu     = 0.5
      memory  = "1Gi"
      dynamic "env" {
        for_each = {
          PORT        = "8300"
          TZ          = var.time_zone
          MODEL       = var.model
          GATEWAY_URL = "https://${azurerm_container_app.gateway[0].ingress[0].fqdn}/mcp"
        }
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = local.agents_secrets
        content {
          name        = env.key
          secret_name = env.value
        }
      }
      readiness_probe {
        transport = "HTTP"
        port      = 8300
        path      = "/healthz"
      }
    }
  }
  depends_on = [azurerm_role_assignment.pull, azurerm_role_assignment.secret]
}

# Connects out to Slack, so it has no address of its own. It only asks the agents, as anyone with their key can.
resource "azurerm_container_app" "slack" {
  count                        = var.deploy_apps && local.slack_enabled ? 1 : 0
  name                         = "${var.name}-slack"
  resource_group_name          = azurerm_resource_group.this.name
  container_app_environment_id = azurerm_container_app_environment.this.id
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.app["slack"].id]
  }
  registry {
    server   = azurerm_container_registry.this.login_server
    identity = azurerm_user_assigned_identity.app["slack"].id
  }
  dynamic "secret" {
    for_each = toset(values(local.slack_secrets))
    content {
      name                = secret.value
      identity            = azurerm_user_assigned_identity.app["slack"].id
      key_vault_secret_id = "${azurerm_key_vault.this.vault_uri}secrets/${secret.value}"
    }
  }

  template {
    # Always one: nothing from outside can wake it, and Slack would share the questions between two.
    min_replicas = 1
    max_replicas = 1
    container {
      name    = "slack"
      image   = local.image
      command = ["python", "-m", "agents.slack_bot"]
      cpu     = 0.25
      memory  = "0.5Gi"
      dynamic "env" {
        for_each = {
          AGENTS_URL     = "https://${azurerm_container_app.agents[0].ingress[0].fqdn}/ask"
          SLACK_CHANNELS = join(",", var.slack_channels)
          TZ             = var.time_zone
        }
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = local.slack_secrets
        content {
          name        = env.key
          secret_name = env.value
        }
      }
    }
  }
  depends_on = [azurerm_role_assignment.pull, azurerm_role_assignment.secret]
}
