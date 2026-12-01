"""HTTP-style handlers for checkout."""

from bookstore.data.book_repository import BookRepository
from bookstore.services.order_service import OrderService


class OrderController:
    def __init__(self, orders: OrderService, books: BookRepository):
        self.orders = orders
        self.books = books

    def checkout(self, customer, items):
        return {"status": 201, "body": self.orders.place_order(customer, items)}

    def stock_level(self, isbn):
        # DRIFT: a "quick" endpoint that reads stock straight from the data
        # layer instead of going through BookService.
        return {"status": 200, "body": self.books.find_by_isbn(isbn)["stock"]}
