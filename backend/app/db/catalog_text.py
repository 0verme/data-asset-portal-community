"""Pure label transforms shared by SQL projections and the SQLite adapter.

Keep these independent of the facade that loads database providers.
"""

from ..security.public_field_policy import redact_public_text


def projected_catalog_label(value: str, profile: str) -> str:
    # The text policy's locator, credential, URI and path rules use these delimiters.
    if ":" in value or "=" in value:
        value = redact_public_text(value, profile=profile)
    return value


def fold_catalog_label(value: str) -> str:
    return " ".join(value.split()).casefold()
