"""
Migration package for Python migration files
Each migration file should inherit from MigrationInterface (or BaseMigration) and reference SQL files

Similar to TypeORM's MigrationInterface pattern
"""

from .base import MigrationInterface, BaseMigration

__all__ = ['MigrationInterface', 'BaseMigration']

