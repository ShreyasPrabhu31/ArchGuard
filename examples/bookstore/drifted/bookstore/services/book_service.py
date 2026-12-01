"""Catalog rules: lookups, pricing, stock reservations."""

from bookstore.data.book_repository import BookRepository


class BookService:
    # DRIFT: order_service was added later for the bestseller list. It can't
    # be imported or type-annotated here without a circular import, because
    # OrderService already imports BookService.
    def __init__(self, books: BookRepository, order_service=None):
        self.books = books
        self.order_service = order_service

    def get_book(self, isbn):
        book = self.books.find_by_isbn(isbn)
        if book is None:
            raise KeyError(f"Unknown ISBN: {isbn}")
        return book

    def price_of(self, isbn):
        return self.get_book(isbn)["price"]

    def reserve(self, isbn, quantity):
        book = self.get_book(isbn)
        if book["stock"] < quantity:
            raise ValueError(f"Only {book['stock']} copies of {isbn} left")
        return self.books.adjust_stock(isbn, -quantity)

    def bestsellers(self, limit=3):
        # DRIFT: the catalog now calls back into ordering, which already
        # calls the catalog - the two services depend on each other.
        sold = self.order_service.copies_sold_by_isbn()
        ranked = sorted(sold, key=sold.get, reverse=True)
        return [self.get_book(isbn) for isbn in ranked[:limit]]
