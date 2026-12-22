"""Fetch an explicitly submitted public portfolio page through the model provider."""
import ipaddress
import re
import socket
from urllib.parse import urlsplit

from .common import now


def submitted_urls(message):
    return list(dict.fromkeys(re.findall(
        r'(?:个人网页|项目主页|个人主页)[：:]\s*(https://[^\s，。；<>]+)', message)))[:2]


def public_https(url):
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        if parsed.scheme != 'https' or not host or parsed.username or parsed.password or parsed.port not in (443, None):
            return False
        if '.' not in host or host.endswith(('.local','.internal','.localhost')):
            return False
        addresses = socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)
        return bool(addresses) and all(ipaddress.ip_address(row[4][0]).is_global for row in addresses)
    except (OSError,ValueError):
        return False


def fetch_portfolios(api, message, *, depth=False, urls=None):
    records, failures = [], []
    for url in submitted_urls(message) if urls is None else urls[:2]:
        try:
            if not public_https(url):
                raise ValueError('仅支持可公开访问的 HTTPS 页面')
            body = api.fetch_public(url)
            if not body.strip():
                raise ValueError('页面未返回正文')
            records.append(dict(kind='个人授权网页',url=url,title='用户提供的公开主页',text=body[:2800 if depth else 900],
                                time=now(), origin='portfolio'))
        except (RuntimeError,ValueError,KeyError) as error:
            failures.append(str(error)[:150])
    return records,failures
