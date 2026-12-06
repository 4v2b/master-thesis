"""
Call: python_client.py <url> [locale] [mode]

pip install requests
"""
import sys

import requests

url = sys.argv[1]
requests.get(url, timeout=30).raise_for_status()