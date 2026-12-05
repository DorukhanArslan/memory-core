"""Historical registration fixtures for the equivalence catalog."""
import hashlib
import json

import pytest


@pytest.fixture(scope="session")
def reviewed_query_sync_catalog():
    """Validate the live families and their reviewed prefix at f31a288."""
    from equivalence import (
        host_turn_barrier, host_turn_barrier_boundaries, host_update_isolation,
        index_identity_boundaries, query_sync_boundaries, query_sync_outcomes,
    )
    from equivalence.cases import build_cases

    catalog = build_cases()
    for family in (host_turn_barrier, host_turn_barrier_boundaries, host_update_isolation,
                   index_identity_boundaries, query_sync_boundaries, query_sync_outcomes):
        family.validate_registration(catalog)
    # PR #22 (f31a288) reviewed the normalization text used by the original
    # 1,452 rows. Later families append their cases after this prefix.
    prefix = catalog[:1452]
    wire = json.dumps(prefix, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    assert hashlib.sha256(wire.encode()).hexdigest() == "b435c5267bb96721efa2e135eec5500a72ccba1dc41aaa1c6d072193b46ffb3c"
    return prefix
