resource "azurerm_servicebus_namespace" "main" {
  name = "sb-mini"
}

resource "azurerm_servicebus_topic" "order_approved" {
  name         = "order-approved"
  namespace_id = azurerm_servicebus_namespace.main.id
}

module "web" {
  source = "./modules/web"
}

variable "sku" {}
