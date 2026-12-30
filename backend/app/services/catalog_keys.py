"""Bound the parameters of catalog lookups without truncating the result."""


def key_batches(values):
    keys = sorted(set(values))
    for start in range(0, len(keys), 400):
        yield keys[start:start + 400]


def bigint_keys(values):
    # Historical JSON may include numbers outside signed BIGINT. Such snapshots
    # have no matching primary key, but must remain visible as unknown.
    return (key for key in values if key is not None and -(2**63) <= key < 2**63)


def rows_by_key(fetch, statement, column, keys):
    for batch in key_batches(keys):
        yield from fetch(statement.where(column.in_(batch)))
