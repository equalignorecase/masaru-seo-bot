"""Repository layer for clean database access separated from Cogs and services."""

from database.repositories.seo_repo import SEORepository

__all__ = ["SEORepository"]
