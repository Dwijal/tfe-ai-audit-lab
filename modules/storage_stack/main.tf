variable "location" { type = string }
variable "env" { type = string }
variable "account_tier" { type = string }
variable "replication_type" { type = string }

resource "random_string" "suffix" {
  length  = 6
  special = false
  upper   = false
}

resource "azurerm_resource_group" "rg" {
  name     = "rg-tfe-audit-${var.env}-${random_string.suffix.result}"
  location = var.location
}

resource "azurerm_storage_account" "sa" {
  name                     = "staudit${var.env}${random_string.suffix.result}"
  resource_group_name      = azurerm_resource_group.rg.name
  location                 = azurerm_resource_group.rg.location
  account_tier             = var.account_tier
  account_replication_type = var.replication_type

  tags = {
    environment = var.env
    managed_by  = "hcp-terraform"
  }
}

resource "azurerm_storage_container" "app_data" {
  name                  = "app-data"
  storage_account_id    = azurerm_storage_account.sa.id
  container_access_type = "private"
}

resource "azurerm_storage_container" "audit_logs" {
  name                  = "audit-logs"
  storage_account_id    = azurerm_storage_account.sa.id
  container_access_type = "private"
}

resource "azurerm_storage_container" "archive" {
  name                  = "archive-data"
  storage_account_id    = azurerm_storage_account.sa.id
  container_access_type = "private"
}
