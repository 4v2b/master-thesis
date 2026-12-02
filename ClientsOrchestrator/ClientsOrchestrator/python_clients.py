"""Spoofed HTTP clients (no JS).  
Call: python_clients.py <url> <locale> <mode>

requests-chrome   : Chrome-like headers, but Python's TLS stack  -> UA/TLS mismatch
curl-cffi-chrome  : Chrome TLS/HTTP2 impersonation              -> UA and TLS agree, still no JS

pip install requests curl_cffi
"""
import sys

url, locale, mode = sys.argv[1], sys.argv[2], sys.argv[3]

LANG = {
    "en-US": "en-US,en;q=0.9",
    "uk-UA": "uk-UA,uk;q=0.9,en;q=0.8",
}.get(locale, "en-US,en;q=0.9")

CHROME_MAJOR = 141  # set to a current stable Chrome major
CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    f"(KHTML, like Gecko) Chrome/{CHROME_MAJOR}.0.0.0 Safari/537.36"
)

if mode == "requests-chrome":
    import requests

    headers = {
        "User-Agent": CHROME_UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": LANG,
        "Accept-Encoding": "gzip, deflate",
        "Sec-CH-UA": f'"Chromium";v="{CHROME_MAJOR}", "Not_A Brand";v="24", "Google Chrome";v="{CHROME_MAJOR}"',
        "Sec-CH-UA-Mobile": "?0",
        "Sec-CH-UA-Platform": '"Windows"',
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "none",
        "Sec-Fetch-User": "?1",
        "Upgrade-Insecure-Requests": "1",
    }
    requests.get(url, headers=headers, timeout=30).raise_for_status()

elif mode == "curl-cffi-chrome":
    from curl_cffi import requests as cffi_requests

    cffi_requests.get(
        url,
        impersonate="chrome",
        headers={"Accept-Language": LANG},
        timeout=30,
    ).raise_for_status()

else:
    sys.exit(f"unknown mode: {mode}")
