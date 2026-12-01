"""In-memory storage shared by all repositories."""


class BaseRepository:
    def __init__(self):
        self._rows = {}

    def get(self, key):
        return self._rows.get(key)

    def save(self, key, row):
        self._rows[key] = row
        return row

    def all(self):
        return list(self._rows.values())
