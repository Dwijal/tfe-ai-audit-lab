terraform {
  required_version = ">= 1.6.0"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.16"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
}

provider "azurerm" {
  features {}
}

module "storage_stack" {
  source           = "./modules/storage_stack"
  location         = "centralindia"
  env              = "dev"
  account_tier     = "Standard"
  replication_type = "LRS"
}
