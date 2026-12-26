# DEMO ONLY: PostgreSQL in a container, with made-up data inside its image. Anything written to it is lost when it
# restarts. For data you want to keep, leave demo_postgres off and use Azure Database for PostgreSQL.

variable "demo_postgres" {
  description = "Run the demo PostgreSQL image instead of using a PostgreSQL server of your own."
  type        = bool
  default     = false
}

resource "azurerm_container_app" "postgres" {
  count                        = var.deploy_apps && var.demo_postgres ? 1 : 0
  name                         = "${var.name}-postgres"
  resource_group_name          = azurerm_resource_group.this.name
  container_app_environment_id = azurerm_container_app_environment.this.id
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.app["postgres"].id]
  }
  registry {
    server   = azurerm_container_registry.this.login_server
    identity = azurerm_user_assigned_identity.app["postgres"].id
  }
  dynamic "secret" {
    for_each = toset(values(local.postgres_secrets))
    content {
      name                = secret.value
      identity            = azurerm_user_assigned_identity.app["postgres"].id
      key_vault_secret_id = "${azurerm_key_vault.this.vault_uri}secrets/${secret.value}"
    }
  }

  # Only apps in the same environment can reach it, at <name>-postgres:5432.
  ingress {
    external_enabled = false
    transport        = "tcp"
    target_port      = 5432
    exposed_port     = 5432
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    min_replicas = 1 # Always one: a database that stops would make the first question fail.
    max_replicas = 1 # Never more: each copy would have its own data.
    container {
      name   = "postgres"
      image  = "${azurerm_container_registry.this.login_server}/azure-mcp-platform-postgres:${var.image_tag}"
      cpu    = 0.25
      memory = "0.5Gi"
      dynamic "env" {
        for_each = local.postgres_secrets
        content {
          name        = env.key
          secret_name = env.value
        }
      }
      # It listens on this port only after the data is loaded.
      startup_probe {
        transport               = "TCP"
        port                    = 5432
        interval_seconds        = 5
        failure_count_threshold = 10
      }
      readiness_probe {
        transport = "TCP"
        port      = 5432
      }
    }
  }
  depends_on = [azurerm_role_assignment.pull, azurerm_role_assignment.secret]
}
