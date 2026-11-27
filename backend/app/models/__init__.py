"""Import every model here so Base.metadata (and Alembic) sees all tables."""
from .base import Base
from .catalog import Category, Product
from .chat import ChatMessage, ChatSession
from .commerce import Cart, CartItem, Order, OrderItem, ReturnRequest
from .inventory import Inventory, InventoryTransaction, StockAlert
from .purchasing import PurchaseOrder, PurchaseOrderItem, Supplier, SupplierProduct
from .user import User

__all__ = [
    "Base", "Cart", "CartItem", "Category", "ChatMessage", "ChatSession", "Inventory",
    "InventoryTransaction", "Order", "OrderItem", "Product", "PurchaseOrder",
    "PurchaseOrderItem", "ReturnRequest", "StockAlert", "Supplier", "SupplierProduct", "User",
]
