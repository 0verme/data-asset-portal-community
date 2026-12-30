"""Frozen credential store for 0033 and Core queries. Never store plaintext here."""

from sqlalchemy import Column, String, Table, Text

from .metadata import metadata

ai_credential = Table(
    "p_ai_credential", metadata,
    Column("kind", String(16), primary_key=True),
    Column("ciphertext", Text, nullable=False),
    mysql_engine="InnoDB",
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)
