from __future__ import annotations

from metatables.migrations import (
    build_alembic_version_metatable,
    build_metatable_migration_provider,
)

from msm.base import MARKETS_SCHEMA, MARKETS_TABLE_APP, MarketsBase, markets_table_name
from msm.settings import markets_identifier, markets_namespace
from msm_migrations.registry import metatable_provider_models


# The roles of every workload of this repository's branch, by namespace (MetaTables ADR 0029).
# After each finalization the migration Job declares them for its own branch, so the Markets API
# and the Jobs of the workflow file, also when the platform recreates them, have the role on
# their first request with nobody granting it. A branch holds one role per namespace.
BRANCH_ACCESS = {markets_namespace(): "editor"}


MarketsAlembicVersion = build_alembic_version_metatable(
    class_name="MarketsAlembicVersion",
    namespace=markets_namespace(),
    identifier=markets_identifier("msm.alembic_version"),
    schema=MARKETS_SCHEMA,
    table_name=markets_table_name(MARKETS_TABLE_APP, "alembic_version"),
)


migration = build_metatable_migration_provider(
    # The backend provider key is "<package>:<namespace>"; keep "msm" so the
    # applied history stays bound when the Python package path changes.
    package="msm",
    migration_namespace=markets_namespace(),
    script_location="msm_migrations:",
    version_location_prefix="msm_migrations:versions",
    target_metadata=MarketsBase.metadata,
    alembic_registry=MarketsAlembicVersion,
    metatable_models=metatable_provider_models(),
    branch_access=BRANCH_ACCESS,
)


__all__ = [
    "BRANCH_ACCESS",
    "MarketsAlembicVersion",
    "migration",
]
