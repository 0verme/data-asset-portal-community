"""Actor predicates for personal audit reads."""

from sqlalchemy import and_, false

from ..db.code_ownership import ExactCode


def audit_actor_matches(column, user):
    if not isinstance(user, str) or not user.strip():
        return false()
    # Keep the ordinary equality usable by an index. Its collation alone
    # need not distinguish two different account names.
    return and_(column == user, ExactCode(column) == user)
