# Terraform never sees a secret's value, so none ends up in its state file. You add them with the az command.
resource "azurerm_key_vault" "this" {
  name                       = "${var.name}-${random_string.suffix.result}"
  resource_group_name        = azurerm_resource_group.this.name
  location                   = var.location
  tenant_id                  = data.azurerm_client_config.me.tenant_id
  sku_name                   = "standard"
  rbac_authorization_enabled = true
  soft_delete_retention_days = 7
}

resource "azurerm_role_assignment" "me" {
  scope                = azurerm_key_vault.this.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = data.azurerm_client_config.me.object_id
}

locals {
  agents = ["asset", "knowledge", "analytics"]

  # Environment variable => secret name in Key Vault.
  gateway_secrets = merge(
    { for agent in concat(local.agents, ["developer"]) : "GATEWAY_TOKEN_${upper(agent)}" => "gateway-token-${agent}" },
    { DIGITAL_TWIN_MONGODB_URI = "digital-twin-mongodb-uri", POSTGRES_URL = "postgres-url" },
    contains(var.optional_secrets, "databricks-client-secret") ? { DATABRICKS_CLIENT_SECRET = "databricks-client-secret" } : {},
  )
  agents_secrets = merge(
    { for agent in local.agents : "GATEWAY_TOKEN_${upper(agent)}" => "gateway-token-${agent}" },
    { AGENTS_API_KEY = "agents-api-key" },
    contains(var.optional_secrets, "anthropic-api-key") ? { ANTHROPIC_API_KEY = "anthropic-api-key" } : {},
    contains(var.optional_secrets, "openai-api-key") ? { OPENAI_API_KEY = "openai-api-key" } : {},
  )
  postgres_secrets = {
    POSTGRES_PASSWORD        = "postgres-admin-password"
    POSTGRES_READER_PASSWORD = "postgres-reader-password"
  }
  secrets = merge(
    { gateway = local.gateway_secrets, agents = local.agents_secrets },
    var.demo_postgres ? { postgres = local.postgres_secrets } : {},
  )

  access = merge([
    for app, secrets in local.secrets : { for name in values(secrets) : "${app}/${name}" => { app = app, secret = name } }
  ]...)
}

# Each app has its own identity.
resource "azurerm_user_assigned_identity" "app" {
  for_each            = local.secrets
  name                = "${var.name}-${each.key}"
  resource_group_name = azurerm_resource_group.this.name
  location            = var.location
}

resource "azurerm_role_assignment" "pull" {
  for_each             = local.secrets
  scope                = azurerm_container_registry.this.id
  role_definition_name = "AcrPull"
  principal_id         = azurerm_user_assigned_identity.app[each.key].principal_id
}

# An app can read only the secrets it uses, so the agents can't read the database passwords.
resource "azurerm_role_assignment" "secret" {
  for_each             = local.access
  scope                = "${azurerm_key_vault.this.id}/secrets/${each.value.secret}"
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_user_assigned_identity.app[each.value.app].principal_id
}
