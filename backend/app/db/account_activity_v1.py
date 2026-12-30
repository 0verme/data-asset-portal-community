"""Frozen 0032 account activity table, also used for current Core queries."""

from sqlalchemy import BigInteger, Column, String, Table

from .metadata import metadata

account_activity = Table(
    "p_account_activity", metadata,
    Column("user_id", BigInteger, primary_key=True),
    Column("category", String(16), primary_key=True),
    Column("resource", String(16), primary_key=True),
    Column("resource_id", String(64), primary_key=True),
    Column("sequence_no", BigInteger, nullable=False),
    mysql_engine="InnoDB",
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_0900_ai_ci",
)
