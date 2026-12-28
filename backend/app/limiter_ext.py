"""Shared SlowAPI limiter (avoids import cycles with main vs routers)."""

from slowapi import Limiter

from app.client_address import rate_limit_key

limiter = Limiter(key_func=rate_limit_key)
