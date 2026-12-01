"""HTTP-style handlers for checkout."""

from bookstore.services.order_service import OrderService


class OrderController:
    def __init__(self, orders: OrderService):
        self.orders = orders

    def checkout(self, customer, items):
        return {"status": 201, "body": self.orders.place_order(customer, items)}
