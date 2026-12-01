"""Catalog rules: lookups, pricing, stock reservations."""

from bookstore.data.book_repository import BookRepository


class BookService:
    def __init__(self, books: BookRepository):
        self.books = books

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
