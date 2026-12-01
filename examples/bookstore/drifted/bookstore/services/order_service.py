"""Ordering rules: totals and stock reservation."""

from bookstore.data.order_repository import OrderRepository
from bookstore.services.book_service import BookService


class OrderService:
    def __init__(self, books: BookService, orders: OrderRepository):
        self.books = books
        self.orders = orders

    def place_order(self, customer, items):
        total = 0.0
        for isbn, quantity in items.items():
            total += self.books.price_of(isbn) * quantity
            self.books.reserve(isbn, quantity)
        return self.orders.add({"customer": customer, "items": items, "total": total})

    def copies_sold_by_isbn(self):
        counts = {}
        for order in self.orders.all():
            for isbn, quantity in order["items"].items():
                counts[isbn] = counts.get(isbn, 0) + quantity
        return counts
