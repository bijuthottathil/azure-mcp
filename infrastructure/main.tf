terraform {
  required_version = ">= 1.9"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.16"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.7"
    }
  }
}

provider "azurerm" {
  subscription_id = var.subscription_id
  features {}
}

variable "subscription_id" {
  description = "The Azure subscription that pays for this."
  type        = string
}

variable "location" {
  type    = string
  default = "eastus2"
}

variable "name" {
  description = "Starts the name of every resource."
  type        = string
  default     = "mcp-poc"
}

variable "deploy_apps" {
  description = "Turn on after the image is pushed and the secrets are in Key Vault."
  type        = bool
  default     = false
}

variable "image_tag" {
  type    = string
  default = "v1"
}

variable "public_gateway" {
  description = "Let MCP clients outside Azure, such as Claude Code, reach the gateway. Tokens are still needed."
  type        = bool
  default     = false
}

variable "model" {
  description = "The agents' model, such as anthropic:claude-opus-5-6. Empty means scripted agents."
  type        = string
  default     = ""
}

variable "optional_secrets" {
  description = "Which optional secrets you put in Key Vault: databricks-client-secret, anthropic-api-key, openai-api-key."
  type        = set(string)
  default     = []
}

variable "databricks" {
  description = "A service principal, with a SQL warehouse for the staff tables. Without them there is no staff data."
  type = object({
    host         = string
    client_id    = string
    warehouse_id = string
  })
  default = null
  validation {
    condition     = var.databricks == null || contains(var.optional_secrets, "databricks-client-secret")
    error_message = "databricks also needs databricks-client-secret in optional_secrets."
  }
}

variable "slack_channels" {
  description = "IDs of the channels where the Slack bot may answer, such as C0123456789. Empty means no bot in Azure. Needs slack-bot-token and slack-app-token in Key Vault."
  type        = set(string)
  default     = []
  validation {
    condition     = alltrue([for channel in var.slack_channels : can(regex("^[CG][A-Z0-9]{8,}$", channel))])
    error_message = "Use channel IDs, which start with C or G, not channel names."
  }
}

variable "web_sign_in_client_id" {
  description = "The sign-in app's ID, SIGN_IN_CLIENT_ID from infrastructure/signin. Empty means no web page in Azure. Needs the web page's image."
  type        = string
  default     = ""
  validation {
    condition     = var.web_sign_in_client_id == "" || can(regex("^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$", var.web_sign_in_client_id))
    error_message = "Use the sign-in app's client ID, such as 00000000-0000-0000-0000-000000000000."
  }
}

variable "time_zone" {
  description = "For questions about today, such as America/Chicago."
  type        = string
  default     = "UTC"
}

data "azurerm_client_config" "me" {}

resource "random_string" "suffix" {
  length  = 6
  special = false
  upper   = false
}

resource "azurerm_resource_group" "this" {
  name     = "${var.name}-rg"
  location = var.location
}

# Basic is the cheapest tier: about $5 a month.
resource "azurerm_container_registry" "this" {
  name                = "${replace(var.name, "-", "")}${random_string.suffix.result}"
  resource_group_name = azurerm_resource_group.this.name
  location            = var.location
  sku                 = "Basic"
}

resource "azurerm_log_analytics_workspace" "this" {
  name                = "${var.name}-logs"
  resource_group_name = azurerm_resource_group.this.name
  location            = var.location
  sku                 = "PerGB2018"
  retention_in_days   = 30
  daily_quota_gb      = 0.1 # Stops a runaway log from costing money.
}

output "registry" {
  value = azurerm_container_registry.this.login_server
}

output "key_vault" {
  value = azurerm_key_vault.this.name
}

output "agents_url" {
  value = var.deploy_apps ? "https://${azurerm_container_app.agents[0].ingress[0].fqdn}/docs" : "not deployed yet"
}

# Known before the page runs, because the sign-in app must accept it first: see azure_page_url in signin/main.tf.
output "web_url" {
  value = local.web_enabled ? local.web_url : "no web page in Azure"
}

output "gateway_url" {
  value = var.deploy_apps ? "https://${azurerm_container_app.gateway[0].ingress[0].fqdn}/mcp" : "not deployed yet"
}
