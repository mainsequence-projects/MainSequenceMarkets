from __future__ import annotations

import datetime as dt
import importlib
import inspect
import tomllib
from importlib import resources
from pathlib import Path

import pytest
from sqlalchemy import DateTime, MetaData
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from metatables import (
    POSTGRES_IDENTIFIER_MAX_LENGTH,
    PlatformManagedMetaTable,
    PlatformTimeIndexMetaTable,
)
from metatables.migrations import (
    AlembicMetaTableMigration,
    load_alembic_metatable_migration_provider,
    namespace_version_location,
    namespace_version_slug,
)

from msm.base import (
    MARKETS_DEFAULT_SCHEMA,
    MARKETS_SCHEMA,
    MarketsBase,
    MarketsTimeIndexMetaTableMixin,
    markets_table_args,
    normalize_metatable_schema,
)
from msm_migrations import (
    BRANCH_ACCESS,
    MarketsAlembicVersion,
    migration,
)
from msm_migrations.registry import metatable_provider_models
from msm.models import AssetTable
from msm.settings import markets_identifier


def test_migration_provider_is_single_sdk_alembic_provider() -> None:
    assert isinstance(migration, AlembicMetaTableMigration)
    assert migration.package == "msm"
    assert migration.script_location == "msm_migrations:"
    assert migration.target_metadata is MarketsBase.metadata
    assert migration.alembic_registry is MarketsAlembicVersion
    assert MarketsAlembicVersion.__metatable_namespace__ == migration.migration_namespace
    assert MarketsAlembicVersion.__metatable_identifier__ == markets_identifier(
        "msm.alembic_version",
        namespace=migration.migration_namespace,
    )
    expected_version_table = MarketsAlembicVersion.__alembic_version_table_name__
    assert migration.version_table == expected_version_table
    assert MARKETS_SCHEMA is None
    assert migration.version_table_schema is None
    assert migration.alembic_version_table == expected_version_table
    assert migration.after_register_metatables is None
    assert list(migration.metatable_models) == metatable_provider_models()


def test_the_provider_declares_editor_for_its_branch_on_the_markets_namespace() -> None:
    # MetaTables ADR 0029: the migration Job declares the role of every workload of its branch,
    # so a recreated Job or release needs no person's grant. This is the only provider the
    # Job runs, so what it declares is everything the branch holds.
    assert BRANCH_ACCESS == {"mainsequence.markets": "editor"}
    assert migration.branch_access == BRANCH_ACCESS


def test_migration_upgrade_command_uses_metatables_cli_flags() -> None:
    from click import unstyle
    from metatables.cli.app import app
    from typer.testing import CliRunner

    upgrade_command = (
        "metatables --local migrations upgrade --provider msm_migrations:migration head"
    )
    help_result = CliRunner().invoke(
        app,
        ["migrations", "upgrade", "--help"],
        env={"COLUMNS": "200"},
    )
    # Typer forces styled Rich help under GITHUB_ACTIONS, splitting option names
    # with ANSI codes.
    help_text = unstyle(help_result.output)

    assert help_result.exit_code == 0
    assert "--provider" in help_text
    assert "--register-metatables" not in help_text
    assert "--apply" not in help_text
    assert "--register-metatables" not in upgrade_command
    assert "--apply" not in upgrade_command
    provider_reference = upgrade_command.split("--provider ", 1)[1].split()[0]
    assert load_alembic_metatable_migration_provider(provider_reference) is migration


def test_sdk_loader_resolves_msm_migration_provider() -> None:
    loaded = load_alembic_metatable_migration_provider("msm_migrations:migration")

    assert loaded is migration


def test_legacy_migrations_provider_import_is_compatibility_alias() -> None:
    from msm.migrations import migration as legacy_migration

    assert legacy_migration is migration
    assert load_alembic_metatable_migration_provider("msm.migrations:migration") is migration


def test_wheel_ships_only_namespaced_migration_package() -> None:
    pyproject = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
    wheel = pyproject["tool"]["hatch"]["build"]["targets"]["wheel"]

    assert "src/msm_migrations" in wheel["packages"]
    assert "src/migrations" not in wheel["packages"]
    assert not any(
        target.split("/", 1)[0] == "migrations"
        for target in wheel.get("force-include", {}).values()
    )


def test_migration_script_template_is_packaged() -> None:
    template = resources.files("msm_migrations").joinpath("script.py.mako")

    assert template.is_file()
    template_text = template.read_text(encoding="utf-8")
    assert "revision: str = ${repr(up_revision)}" in template_text
    assert "def upgrade() -> None:" in template_text
    assert "def downgrade() -> None:" in template_text


def test_namespace_version_slug_is_deterministic() -> None:
    assert namespace_version_slug(None) == "default"
    assert namespace_version_slug("") == "default"
    assert namespace_version_slug("mainsequence.examples") == "mainsequence_examples"
    assert namespace_version_slug("client-a.production") == "client_a_production"
    assert len(namespace_version_slug("x" * 100)) <= 48


def test_migration_provider_uses_sdk_namespace_version_location() -> None:
    expected_location = namespace_version_location(
        migration.migration_namespace,
        prefix="msm_migrations:versions",
    )

    assert migration.version_locations == [expected_location]
    assert migration.version_path == expected_location


def test_migration_version_packages_do_not_assume_generated_history() -> None:
    versions_root = resources.files("msm_migrations").joinpath("versions")

    assert not versions_root.joinpath("0001_migration.py").is_file()
    assert versions_root.joinpath("mainsequence_markets").is_dir()


def test_history_keeps_initial_schema_and_appends_ledger_fix() -> None:
    versions_root = resources.files("msm_migrations").joinpath("versions", "mainsequence_markets")
    revisions = sorted(item.name for item in versions_root.iterdir() if item.name[:4].isdigit())
    assert revisions == [
        "0017_legacy_schema_anchor.py", "0018_initial_schema.py",
        "0019_ledger_hypertable_uniqueness.py", "0020_expected_columns.json",
        "0020_merge_legacy_schema.py", "0021_portfolio_dataset_catalog.py",
        "0022_identity_named_uid_columns.py", "0023_portfolio_retired_at.py",
        "0024_account_targets_in_units.py",
        "0025_account_exposure_and_fund_targets.py",
        "0026_weights_series_lookup_indexes.py",
        "0027_calendar_rules_and_exceptions.py",
        "0028_asset_trading_calendar.py",
        "0029_portfolio_values_valuation_stale.py",
        "0030_portfolio_weights_book_shares.py",
        "0031_portfolio_dataset_series_indexes.py",
        "0032_registry_row_managers.py",
        "0033_drop_portfolio_dataset_catalog.py",
        "0034_account_history_indexes.py",
        "0035_drop_pre_3_0_uid_columns.py",
        "0036_retire_constant_notional_exposure.py",
        "0037_an_order_has_its_own_row.py",
        "0038_every_portfolio_keeps_a_ledger.py",
        "0039_markets_index_values_per_cadence.py",
        "0040_virtual_fund_names_its_target_allocation.py",
    ]
    revision = importlib.import_module(
        "msm_migrations.versions.mainsequence_markets.0018_initial_schema"
    )
    source = inspect.getsource(revision)

    # 2.0.x databases sit at 0001-0017; reusing one would mistake them for this head.
    assert int(revision.revision) > 17
    assert revision.down_revision is None
    assert "ms_markets__portfoliocalendareventsts" in source
    assert "ms_markets__portfolioeventledgerts" in source
    fix = importlib.import_module(
        "msm_migrations.versions.mainsequence_markets.0019_ledger_hypertable_uniqueness"
    )
    assert fix.revision == "0019"
    assert fix.down_revision == "0018"
    catalog = importlib.import_module(
        "msm_migrations.versions.mainsequence_markets.0021_portfolio_dataset_catalog"
    )
    assert catalog.revision == "0021"
    assert catalog.down_revision == "0020"
    uid_columns = importlib.import_module(
        "msm_migrations.versions.mainsequence_markets.0022_identity_named_uid_columns"
    )
    assert uid_columns.revision == "0022"
    assert uid_columns.down_revision == "0021"
    retired_at = importlib.import_module(
        "msm_migrations.versions.mainsequence_markets.0023_portfolio_retired_at"
    )
    assert retired_at.revision == "0023"
    assert retired_at.down_revision == "0022"
    units = importlib.import_module(
        "msm_migrations.versions.mainsequence_markets.0024_account_targets_in_units"
    )
    assert units.revision == "0024"
    assert units.down_revision == "0023"
    exposure = importlib.import_module(
        "msm_migrations.versions.mainsequence_markets.0025_account_exposure_and_fund_targets"
    )
    assert exposure.revision == "0025"
    assert exposure.down_revision == "0024"
    lookup_indexes = importlib.import_module(
        "msm_migrations.versions.mainsequence_markets.0026_weights_series_lookup_indexes"
    )
    assert lookup_indexes.revision == "0026"
    assert lookup_indexes.down_revision == "0025"
    calendars = importlib.import_module(
        "msm_migrations.versions.mainsequence_markets.0027_calendar_rules_and_exceptions"
    )
    assert calendars.revision == "0027"
    assert calendars.down_revision == "0026"
    asset_calendar = importlib.import_module(
        "msm_migrations.versions.mainsequence_markets.0028_asset_trading_calendar"
    )
    assert asset_calendar.revision == "0028"
    assert asset_calendar.down_revision == "0027"
    # ADR 0056: the revision creates the link table and links no asset.
    assert "insert" not in inspect.getsource(asset_calendar.upgrade).lower()
    stale = importlib.import_module(
        "msm_migrations.versions.mainsequence_markets.0029_portfolio_values_valuation_stale"
    )
    assert stale.revision == "0029"
    assert stale.down_revision == "0028"
    shares = importlib.import_module(
        "msm_migrations.versions.mainsequence_markets.0030_portfolio_weights_book_shares"
    )
    assert shares.revision == "0030"
    assert shares.down_revision == "0029"
    series_indexes = importlib.import_module(
        "msm_migrations.versions.mainsequence_markets.0031_portfolio_dataset_series_indexes"
    )
    assert series_indexes.revision == "0031"
    assert series_indexes.down_revision == "0030"
    managers = importlib.import_module(
        "msm_migrations.versions.mainsequence_markets.0032_registry_row_managers"
    )
    assert managers.revision == "0032"
    assert managers.down_revision == "0031"
    dropped_catalog = importlib.import_module(
        "msm_migrations.versions.mainsequence_markets.0033_drop_portfolio_dataset_catalog"
    )
    assert dropped_catalog.revision == "0033"
    assert dropped_catalog.down_revision == "0032"
    history_indexes = importlib.import_module(
        "msm_migrations.versions.mainsequence_markets.0034_account_history_indexes"
    )
    assert history_indexes.revision == "0034"
    assert history_indexes.down_revision == "0033"
    pre_3_0_columns = importlib.import_module(
        "msm_migrations.versions.mainsequence_markets.0035_drop_pre_3_0_uid_columns"
    )
    assert pre_3_0_columns.revision == "0035"
    assert pre_3_0_columns.down_revision == "0034"
    retired_amount = importlib.import_module(
        "msm_migrations.versions.mainsequence_markets.0036_retire_constant_notional_exposure"
    )
    assert retired_amount.revision == "0036"
    assert retired_amount.down_revision == "0035"
    order_registry = importlib.import_module(
        "msm_migrations.versions.mainsequence_markets.0037_an_order_has_its_own_row"
    )
    assert order_registry.revision == "0037"
    assert order_registry.down_revision == "0036"
    every_portfolio_keeps_a_ledger = importlib.import_module(
        "msm_migrations.versions.mainsequence_markets.0038_every_portfolio_keeps_a_ledger"
    )
    assert every_portfolio_keeps_a_ledger.revision == "0038"
    assert every_portfolio_keeps_a_ledger.down_revision == "0037"
    index_values = importlib.import_module(
        "msm_migrations.versions.mainsequence_markets.0039_markets_index_values_per_cadence"
    )
    assert index_values.revision == "0039"
    assert index_values.down_revision == "0038"
    fund_allocation = importlib.import_module(
        "msm_migrations.versions.mainsequence_markets.0040_virtual_fund_names_its_target_allocation"
    )
    assert fund_allocation.revision == "0040"
    assert fund_allocation.down_revision == "0039"


def test_migration_provider_filters_unrelated_tables() -> None:
    asset_table_name = AssetTable.__table__.name

    # Alembic names no schema for the default one, which MetaTables pins to `public`. A table
    # of the same name in another schema is not Markets' (MetaTables#125).
    assert migration.include_name(asset_table_name, "table", {"schema_name": None})
    assert not migration.include_name(asset_table_name, "table", {"schema_name": "another_schema"})
    assert not migration.include_name("unrelated_table", "table", {"schema_name": None})
    assert migration.include_name("unrelated_index", "index", {"schema_name": None})


def test_default_postgres_schema_is_authored_as_none() -> None:
    assert normalize_metatable_schema(None) is None
    assert normalize_metatable_schema("") is None
    assert normalize_metatable_schema(" public ") is None
    assert normalize_metatable_schema(MARKETS_DEFAULT_SCHEMA) is None
    assert normalize_metatable_schema("analytics") == "analytics"
    assert "schema" not in markets_table_args("Example")[-1]


def test_platform_managed_migration_metadata_uses_default_schema_not_explicit_public() -> None:
    row_tables = [
        model.__table__
        for model in metatable_provider_models()
        if not issubclass(model, PlatformTimeIndexMetaTable)
    ]

    assert row_tables
    assert all(table.schema is None for table in row_tables)


def test_markets_time_index_mixin_uses_sdk_table_contract_validation() -> None:
    class TestBase(DeclarativeBase):
        metadata = MetaData()

    with pytest.raises(
        ValueError,
        match="PlatformTimeIndexMetaTable index_names must all exist as table columns",
    ):

        class BrokenTimeIndexStorage(MarketsTimeIndexMetaTableMixin, TestBase):
            __metatable_identifier__ = "BrokenTimeIndexStorage"
            __time_index_name__ = "time_index"
            __index_names__ = ["time_index", "missing_identifier"]

            time_index: Mapped[dt.datetime] = mapped_column(
                DateTime(timezone=True),
                nullable=False,
            )


def test_migration_metadata_uses_deterministic_bounded_names() -> None:
    tables = list(migration.target_metadata.tables.values())
    foreign_keys = [
        constraint
        for table in tables
        for constraint in table.constraints
        if constraint.__class__.__name__ == "ForeignKeyConstraint"
    ]
    primary_keys = [
        constraint
        for table in tables
        for constraint in table.constraints
        if constraint.__class__.__name__ == "PrimaryKeyConstraint"
    ]
    indexes = [index for table in tables for index in table.indexes]
    schema_names = [
        *(constraint.name for constraint in foreign_keys),
        *(constraint.name for constraint in primary_keys),
        *(index.name for index in indexes),
    ]

    assert foreign_keys
    assert all(constraint.name is not None for constraint in foreign_keys)
    assert all(constraint.name is not None for constraint in primary_keys)
    assert all(index.name is not None for index in indexes)
    assert all(len(name) <= POSTGRES_IDENTIFIER_MAX_LENGTH for name in schema_names)
    assert len([index.name for index in indexes]) == len({index.name for index in indexes})


def test_account_holdings_single_and_composite_indexes_have_distinct_names() -> None:
    from msm.models.accounts.core import AccountHoldingsSetTable

    indexes_by_columns = {
        tuple(column.name for column in index.columns): index
        for index in AccountHoldingsSetTable.__table__.indexes
    }

    assert (
        indexes_by_columns[("account_uid",)].name
        != indexes_by_columns[("account_uid", "time_index")].name
    )


def test_alembic_env_normalizes_default_schema_reflection() -> None:
    env_text = Path("src/msm_migrations/env.py").read_text(encoding="utf-8")

    assert "run_mainsequence_alembic_env" in env_text
    assert "def _included_schema" in env_text
    assert "engine_from_config" not in env_text
    assert "run_migrations_online" not in env_text


def test_package_migration_registry_covers_all_markets_subpackages() -> None:
    model_names = {model.__name__ for model in metatable_provider_models()}

    assert "AssetTable" in model_names
    assert "PortfolioTable" in model_names
    assert "CurveTable" in model_names
    assert "OrdersStorage" in model_names
    assert "OrderEventsStorage" in model_names
    assert "TradesStorage" in model_names
    assert "ExecutionErrorTable" not in model_names
    assert "OrderTargetQuantityTable" not in model_names


def test_portfolios_and_pricing_do_not_define_separate_migration_providers() -> None:
    assert not Path("src/msm_portfolios/migrations").exists()
    assert not Path("src/msm_pricing/migrations").exists()


def test_package_migration_registry_is_deduplicated_and_sdk_managed() -> None:
    models = metatable_provider_models()
    identifiers = [model.__metatable_identifier__ for model in models]

    assert len(identifiers) == len(set(identifiers))
    assert all(issubclass(model, MarketsBase) for model in models)
    assert all(
        issubclass(model, (PlatformManagedMetaTable, PlatformTimeIndexMetaTable))
        for model in models
    )
