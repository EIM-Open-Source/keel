"""Template tool: replace main() with what your tool does."""

from keel.toolkit import fail, run


def main(query: str, limit: int = 10):
    if not query.strip():
        fail("query is empty")
    # ... call an API, read a file, query a database ...
    return {"query": query, "results": []}


run(main)
