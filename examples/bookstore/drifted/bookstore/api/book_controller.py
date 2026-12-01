"""HTTP-style handlers for browsing books."""

from bookstore.services.book_service import BookService


class BookController:
    def __init__(self, books: BookService):
        self.books = books

    def show_book(self, isbn):
        return {"status": 200, "body": self.books.get_book(isbn)}
