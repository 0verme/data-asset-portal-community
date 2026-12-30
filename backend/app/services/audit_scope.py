"""Actor predicates for personal audit reads."""

from sqlalchemy import and_, case, false, or_

from ..application import current_request_context
from ..db.code_ownership import ExactCode


def audit_actor_matches(column, user):
    if not isinstance(user, str) or not user.strip():
        return false()
    # Keep the ordinary equality usable by an index. Its collation alone
    # need not distinguish two different account names.
    return and_(column == user, ExactCode(column) == user)


def log_actor_id(user):
    """The operation log stores a 64-character snapshot of the actor ID."""
    return (user or "")[:64]


def audit_replay(query, key_column, actor_id, make_key, matches_owner):
    """Write under the current account, retry an old signed request in place."""
    key = make_key(actor_id)
    match = key_column == key
    if actor_id:
        match = and_(match, matches_owner(actor_id))
    context = current_request_context()
    previous = (context.previous_session_user or "").strip() if context else ""
    if previous and previous != actor_id:
        # This is the original spelling of this very session, never a search
        # for account aliases. Its original receipt wins on a reused key.
        # Always derive keys from the full spelling, even when the receiving
        # table stored a shorter audit snapshot.
        prior = and_(key_column == make_key(previous), matches_owner(previous))
        match = or_(prior, match)
        query = query.order_by(case((prior, 0), else_=1))
    return key, query.where(match)
