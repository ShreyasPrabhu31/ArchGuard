"""Persistence for books."""

from bookstore.data.base_repository import BaseRepository


class BookRepository(BaseRepository):
    def __init__(self):
        super().__init__()

    def find_by_isbn(self, isbn):
        return self.get(isbn)

    def adjust_stock(self, isbn, delta):
        book = self.get(isbn)
        book["stock"] += delta
        return self.save(isbn, book)
