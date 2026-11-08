from typing import Callable, Any

def iterate_offset_pages(fetch_page: Callable[[int], tuple[list[Any], int | None]], *, page_size: int, max_records: int = 250000):
    offset=0; received=0
    while True:
        rows,total=fetch_page(offset)
        if not rows: break
        for row in rows:
            yield row
            received += 1
            if received >= max_records: raise RuntimeError("Pagination safety ceiling reached; narrow the query.")
        offset += len(rows)
        if len(rows)<page_size or total is not None and offset>=total: break
