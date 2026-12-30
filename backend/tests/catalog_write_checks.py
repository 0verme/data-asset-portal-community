"""Lock checks for audited catalog writes on the real provider fixture."""

from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select

from backend.app.db.core import fetch_all_core
from backend.app.db.facade import active_transaction_connection, database_transaction


def assert_row_locked(case, primary_key, value):
    """A distinct connection must fail immediately before the first write."""

    def compete():
        with database_transaction():
            if case.provider == "sqlite":
                connection = active_transaction_connection(case.profile)
                connection.execute("PRAGMA busy_timeout = 0")
                connection.execute("BEGIN IMMEDIATE")
            else:
                query = select(primary_key).where(primary_key == value).with_for_update(nowait=True)
                fetch_all_core(case.profile, query)
            raise AssertionError("Competing writer acquired the target")

    with ThreadPoolExecutor(max_workers=1) as pool:
        error = pool.submit(compete).exception(timeout=10)
    original = getattr(error, "orig", error)
    if case.provider == "sqlite":
        case.assertIn("locked", str(original))
    elif case.provider == "postgres":
        case.assertEqual("55P03", getattr(original, "sqlstate", None), repr(error))
    else:
        case.assertEqual(3572, original.args[0], repr(error))
