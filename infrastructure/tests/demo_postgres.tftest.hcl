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

run "off_unless_asked_for" {
  command = plan
  assert {
    condition     = length(azurerm_container_app.postgres) == 0 && !contains(keys(azurerm_user_assigned_identity.app), "postgres")
    error_message = "The demo database must not exist by default."
  }
}

run "private_and_single" {
  command = plan
  variables {
    demo_postgres = true
  }
  assert {
    condition     = !azurerm_container_app.postgres[0].ingress[0].external_enabled && azurerm_container_app.postgres[0].ingress[0].transport == "tcp"
    error_message = "The demo database must be reachable only from inside, over TCP."
  }
  assert {
    condition     = azurerm_container_app.postgres[0].template[0].min_replicas == 1 && azurerm_container_app.postgres[0].template[0].max_replicas == 1
    error_message = "There must be exactly one copy of the demo database."
  }
  assert {
    condition     = !contains(keys(local.access), "gateway/postgres-admin-password") && !contains(keys(local.access), "agents/postgres-url")
    error_message = "The gateway must not get the admin password, nor the agents the database address."
  }
}
