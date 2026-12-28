# The storage for the documents. It is apart from the app, so that deleting the app keeps the files.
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
  subscription_id     = var.subscription_id
  storage_use_azuread = true
  features {}
}

variable "subscription_id" {
  type = string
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

data "azurerm_client_config" "me" {}

resource "random_string" "suffix" {
  length  = 6
  special = false
  upper   = false
}

resource "azurerm_resource_group" "this" {
  name     = "${var.name}-documents-rg"
  location = var.location
}

# Data Lake Storage Gen2: blob storage with real folders.
resource "azurerm_storage_account" "this" {
  name                            = "${replace(var.name, "-", "")}docs${random_string.suffix.result}"
  resource_group_name             = azurerm_resource_group.this.name
  location                        = var.location
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  account_kind                    = "StorageV2"
  is_hns_enabled                  = true
  min_tls_version                 = "TLS1_2"
  shared_access_key_enabled       = false # Only people and apps with a role get in. There is no key to leak.
  default_to_oauth_authentication = true
  allow_nested_items_to_be_public = false

  blob_properties {
    delete_retention_policy {
      days = 7
    }
    container_delete_retention_policy {
      days = 7
    }
  }
}

resource "azurerm_storage_container" "documents" {
  name                  = "documents"
  storage_account_id    = azurerm_storage_account.this.id
  container_access_type = "private"
}

# You upload the files. The app needs no access: it searches the copy of the text in MongoDB.
resource "azurerm_role_assignment" "me" {
  scope                = azurerm_storage_account.this.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = data.azurerm_client_config.me.object_id
}

output "documents_url" {
  description = "For DOCUMENTS_URL in .env."
  value       = "${azurerm_storage_account.this.primary_blob_endpoint}${azurerm_storage_container.documents.name}"
}
