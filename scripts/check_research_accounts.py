"""Exercise the three public bibliographic indexes with no keys or saved accounts."""
from concurrent.futures import ThreadPoolExecutor
from everythingmcp.sources import ADAPTERS


def check(name):
    source = ADAPTERS[name]
    try:
        _, settings = source.authorize({}, '', None)
        rows, _ = source.search(settings, 'general relativity', None)
        if not rows:
            raise ValueError
        result = source.read(settings, rows[0]['native_id'])
        if not (result.get('url') and result['title'] and result['summary']):
            raise ValueError
    except Exception:
        print(name, 'unavailable')
        return False
    print(name, 'search and exact read passed', result['native_id'])
    return True


if __name__ == '__main__':
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(check, ('crossref', 'openalex', 'arxiv')))
    raise SystemExit(0 if all(results) else 1)
