# Sign-in for the web page: an app in Microsoft Entra ID, with one role for each agent.
# It is apart from the app in Azure, because it is also used when everything runs on your computer. It costs nothing.
terraform {
  required_version = ">= 1.9"
  required_providers {
    azuread = {
      source  = "hashicorp/azuread"
      version = "~> 3.4"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.7"
    }
  }
}

provider "azuread" {
  tenant_id = var.tenant_id
}

variable "tenant_id" {
  description = "Your directory: az account show --query tenantId -o tsv"
  type        = string
}

variable "name" {
  description = "What people see when they sign in."
  type        = string
  default     = "Digital Twin Assistant"
}

variable "page_url" {
  description = "Where the web page is. Only sign-ins that return there are accepted."
  type        = string
  default     = "http://localhost:8400"
}

variable "azure_page_url" {
  description = "Where the web page is in Azure: terraform -chdir=infrastructure output -raw web_url. Empty when it isn't there."
  type        = string
  default     = ""
  validation {
    condition     = var.azure_page_url == "" || can(regex("^https://[a-z0-9.-]+$", var.azure_page_url))
    error_message = "Start with https:// and leave out the last slash."
  }
}

variable "user_roles" {
  description = "Who may use which agents: each person's sign-in name and their roles. The people must exist already."
  type        = map(set(string))
  default     = {}

  validation {
    condition     = alltrue([for roles in values(var.user_roles) : length(setsubtract(roles, ["ask.asset", "ask.hr", "ask.documents"])) == 0])
    error_message = "The roles are ask.asset, ask.hr and ask.documents."
  }
}

locals {
  # The names after "ask." are the agents' names in agents/supervisor.py.
  roles = {
    "ask.asset"     = { name = "MongoDB agent", about = "May ask the MongoDB agent about machines." }
    "ask.hr"        = { name = "Databricks agent", about = "May ask the Databricks agent about staff." }
    "ask.documents" = { name = "Documents agent", about = "May ask the Documents agent about procedures." }
  }
}

data "azuread_client_config" "me" {}

resource "random_uuid" "role" {
  for_each = local.roles
}

resource "random_uuid" "scope" {}

resource "azuread_application" "this" {
  display_name     = var.name
  sign_in_audience = "AzureADMyOrg" # Only people in this directory.
  owners           = [data.azuread_client_config.me.object_id]

  # No secret: the page proves with a one-time code (PKCE) that it started the sign-in.
  public_client {
    redirect_uris = [for url in compact([var.page_url, var.azure_page_url]) : "${url}/auth/callback"]
  }

  api {
    requested_access_token_version = 2
    oauth2_permission_scope {
      id                         = random_uuid.scope.result
      value                      = "ask"
      type                       = "User"
      admin_consent_display_name = "Ask the agents"
      admin_consent_description  = "Ask the agents that your roles allow, in your name."
      user_consent_display_name  = "Ask the agents"
      user_consent_description   = "Ask the agents that your roles allow, in your name."
    }
  }

  dynamic "app_role" {
    for_each = local.roles
    content {
      id                   = random_uuid.role[app_role.key].result
      value                = app_role.key
      display_name         = app_role.value.name
      description          = app_role.value.about
      allowed_member_types = ["User"]
    }
  }

  lifecycle {
    ignore_changes = [identifier_uris] # Set below, because it holds the app's own ID.
  }
}

resource "azuread_application_identifier_uri" "this" {
  application_id = azuread_application.this.id
  identifier_uri = "api://${azuread_application.this.client_id}"
}

resource "azuread_service_principal" "this" {
  client_id                    = azuread_application.this.client_id
  owners                       = [data.azuread_client_config.me.object_id]
  app_role_assignment_required = true # Without a role, nobody gets in.

  feature_tags {
    enterprise = true # Without this, the portal leaves it out of the list of enterprise apps.
  }
}

# You get every role. Other people get theirs from user_roles, so don't list yourself there.
resource "azuread_app_role_assignment" "me" {
  for_each            = local.roles
  app_role_id         = random_uuid.role[each.key].result
  principal_object_id = data.azuread_client_config.me.object_id
  resource_object_id  = azuread_service_principal.this.object_id
}

# Terraform only looks the people up. Creating them here would put their first passwords in its state file.
data "azuread_user" "person" {
  for_each            = var.user_roles
  user_principal_name = each.key
}

resource "azuread_app_role_assignment" "person" {
  for_each = merge([
    for person, roles in var.user_roles : {
      for role in roles : "${person} ${role}" => { person = person, role = role }
    }
  ]...)
  app_role_id         = random_uuid.role[each.value.role].result
  principal_object_id = data.azuread_user.person[each.value.person].object_id
  resource_object_id  = azuread_service_principal.this.object_id
}

output "settings" {
  description = "For .env. None of these is a secret."
  value       = <<-EOT
    WEB_SIGN_IN=entra
    SIGN_IN_TENANT_ID=${var.tenant_id}
    SIGN_IN_CLIENT_ID=${azuread_application.this.client_id}
  EOT
}

output "users_page" {
  description = "Where you give people their roles."
  value       = "https://entra.microsoft.com/#view/Microsoft_AAD_IAM/ManagedAppMenuBlade/~/Users/objectId/${azuread_service_principal.this.object_id}/appId/${azuread_application.this.client_id}"
}
