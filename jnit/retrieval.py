"""Bounded retrieval policies for the four business agents."""
from copy import deepcopy
from datetime import datetime, timezone
from time import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .prompts import J, I, L


def canonical(url):
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not k.lower().startswith('utm_') and k.lower() != 'gclid']
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip('/') or '/',
                       urlencode(sorted(query)), ''))


def merge(rankings, limit=5):
    """Fuse rankings by URL while preferring full text to a duplicate summary."""
    scores, pages = {}, {}
    for ranking in rankings:
        seen = set()
        for rank, page in enumerate(ranking, 1):
            key = canonical(page['url'])
            if key in seen:
                continue
            seen.add(key)
            scores[key] = scores.get(key, 0) + 1 / (60 + rank)
            if key not in pages or (pages[key]['kind'] == '摘要' and page['kind'] != '摘要'):
                pages[key] = page
    keys = sorted(scores, key=lambda key: (pages[key]['kind'] == '摘要', -scores[key], key))
    return [pages[key] for key in keys[:limit]]


def retrieve(api, role, query, alternative, local_search, cache, mode='adaptive', interrupted=lambda: False, *, fresh=False):
    stats = dict(policy=mode, queries=[], web_calls=0, cache_hits=0, errors=[], local_hits=0)

    def search_web(q):
        key = ' '.join(q.casefold().split())
        stats['queries'].append(q)
        entry = cache.get(key)
        if role == J and mode == 'adaptive' and not fresh and entry and time()-entry[0] <= 900:
            stats['cache_hits'] += 1
            pages = deepcopy(entry[1])
            for page in pages:
                page['cache_reused'] = True
            return pages
        stats['web_calls'] += 1
        try:
            pages = api.web(q)
        except (RuntimeError, ValueError, KeyError) as error:
            stats['errors'].append(str(error)[:160])
            return []
        if role == J and mode == 'adaptive' and any(p.get('kind') == '正文' for p in pages):
            if len(cache) >= 40:
                cache.pop(next(iter(cache)))
            cache[key] = (time(), deepcopy(pages))
        return pages

    if role == L:
        topics = [query] + ([alternative] if alternative and alternative != query else [])
        local = merge([local_search(topic, limit=4) for topic in topics], limit=6)
        stats['local_hits'] = len(local)
        # In adaptive mode a second skill is used to widen local coverage.
        if (len(local) >= 2 and mode == 'adaptive') or interrupted():
            return local, stats
        web = search_web(query)
        known = {canonical(page['url']) for page in local}
        return (local + [page for page in web if canonical(page['url']) not in known])[:8], stats

    first = search_web(query)
    enough = len({canonical(p['url']) for p in first if p['kind'] == '正文'}) >= 2
    if role == J and mode == 'adaptive' and not enough and alternative and alternative != query and not interrupted():
        return merge([first, search_web(alternative)]), stats
    if role == I:
        for page in first:
            try:
                day = datetime.fromisoformat(str(page.get('date') or '')[:10]).date()
                page['publication_age_days'] = (datetime.now(timezone.utc).date()-day).days
            except ValueError:
                page['publication_age_days'] = None
    return first, stats
