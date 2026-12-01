"""Persistence for orders."""

from bookstore.data.base_repository import BaseRepository


class OrderRepository(BaseRepository):
    def __init__(self):
        super().__init__()
        self._next_id = 1

    def add(self, order):
        order_id = self._next_id
        self._next_id += 1
        return self.save(order_id, {**order, "id": order_id})
