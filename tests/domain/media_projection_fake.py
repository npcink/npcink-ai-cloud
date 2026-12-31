"""In-memory FLAT stand-in, using the production backend's actual field mapping."""

import math
import re

from app.domain.site_knowledge import media_projection as mp


class Flat:
    def __init__(self, site):
        self.site = site
        self.rows = {}
        self.calls = []

    def delete(self, *, collection_name, filter):
        assert collection_name == mp.COLLECTION and filter.startswith(f'site_id == "{self.site}"')
        if "chunk_index >= 1" in filter:
            return
        if "source_id ==" in filter:
            assert 'source_type == "media"' in filter
            self.rows.pop(int(re.search(r"source_id == (\d+)", filter)[1]), None)
        else:
            assert filter == f'site_id == "{self.site}"'
            self.rows.clear()

    def upsert(self, *, collection_name, data):
        assert collection_name == mp.COLLECTION
        for row in data:
            assert row["site_id"] == self.site and row["source_type"] == "media"
            assert not row["title"] and not row["chunk_text"] and not row["url"]
            self.rows[row["source_id"]] = row

    def query(self, *, collection_name, filter, consistency_level, output_fields, limit):
        assert collection_name == mp.COLLECTION and consistency_level == "Strong"
        if limit == 1:
            assert filter == f'site_id == "{self.site}"' and output_fields == ["site_id"]
            return [{"site_id": self.site}] if self.rows else []
        assert limit == 101
        base, *ranges = filter.split(" and source_id ")
        assert base == (
            f'site_id == "{self.site}" and source_type == "media" '
            'and post_type == "attachment" and post_status == "inherit"'
        )
        rows = list(self.rows.values())
        for bound in ranges:
            op, value = bound.split()
            assert op in (">", "<=")
            rows = [r for r in rows if (r["source_id"] > int(value)) == (op == ">")]
        return [{key: r[key] for key in output_fields} for r in rows[:limit]]

    def search(self, *, data, **kw):
        self.calls.append(data)
        entities = self.query(**kw)
        return [
            [
                dict(
                    entity=e,
                    distance=sum(
                        x * y for x, y in zip(q, self.rows[e["source_id"]]["vector"], strict=True)
                    )
                    / math.hypot(*q),
                )
                for e in entities
            ]
            for q in data
        ]


def install(monkeypatch, site):
    backend = object.__new__(mp.Backend)
    backend.collection = mp.COLLECTION
    backend.client = Flat(site)
    monkeypatch.setattr(mp, "_backend", lambda settings: backend)
    return backend.client
