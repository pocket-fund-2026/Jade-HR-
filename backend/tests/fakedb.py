"""Tiny in-memory stand-in for the supabase client (tables of dict rows) for router unit tests."""
import itertools

_ids = itertools.count(1)


class _Res:
    def __init__(self, data): self.data = data


class _Q:
    def __init__(self, db, name): self.db, self.name = db, name; self.op = "select"; self.filters = []; self.payload = None; self.single = False; self.conflict = None
    def select(self, *a, **k): return self
    def eq(self, k, v): self.filters.append((k, v)); return self
    def is_(self, k, v): self.filters.append((k, None if v == "null" else v)); return self
    def order(self, *a, **k): return self
    def limit(self, *a, **k): return self
    def maybe_single(self): self.single = True; return self
    def insert(self, row): self.op = "insert"; self.payload = row; return self
    def update(self, row): self.op = "update"; self.payload = row; return self
    def upsert(self, row, on_conflict=None): self.op = "upsert"; self.payload = row; self.conflict = on_conflict; return self
    def delete(self): self.op = "delete"; return self
    def _match(self, r): return all(r.get(k) == v for k, v in self.filters)
    def execute(self):
        rows = self.db.tables.setdefault(self.name, [])
        if self.op == "select":
            out = [dict(r) for r in rows if self._match(r)]
            return _Res((out[0] if out else None) if self.single else out)
        if self.op == "insert" and isinstance(self.payload, list):
            out = []
            for item in self.payload:
                row = {"id": f"id{next(_ids)}", **item}
                rows.append(row); out.append(dict(row))
            return _Res(out)
        if self.op == "insert":
            row = {"id": f"id{next(_ids)}", **self.payload}
            for r in rows:  # partial unique index: one open case per employee
                if self.name == "hr_abscond_cases" and r["employee_id"] == row["employee_id"] and r.get("status", "open") == "open":
                    raise Exception("duplicate key value violates unique constraint")
            row.setdefault("status", "open") if self.name == "hr_abscond_cases" else None
            rows.append(row); return _Res([dict(row)])
        if self.op == "update":
            hit = [r for r in rows if self._match(r)]
            for r in hit: r.update(self.payload)
            return _Res([dict(r) for r in hit])
        if self.op == "upsert":
            key = self.conflict
            for r in rows:
                if r.get(key) == self.payload.get(key): r.update(self.payload); return _Res([dict(r)])
            rows.append(dict(self.payload)); return _Res([dict(self.payload)])
        if self.op == "delete":
            keep = [r for r in rows if not self._match(r)]; gone = len(rows) - len(keep); self.db.tables[self.name] = keep
            return _Res([{}] * gone)


class FakeDb:
    def __init__(self, **tables): self.tables = {k: [dict(r) for r in v] for k, v in tables.items()}
    def table(self, name): return _Q(self, name)
