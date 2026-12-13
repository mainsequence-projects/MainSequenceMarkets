# Architecture Decision Records

This folder records important implementation decisions for `ms-markets`.

Use one Markdown file per decision:

```text
0001-short-title.md
```

Recommended sections:

- Status
- Context
- Decision
- Consequences

## Core Decisions

- [0005. Pricing Package Refactor](0005-pricing-package-refactor.md)
- [0006. Asset Package Boundary](0006-asset-package-boundary.md)
- [0008. MetaTable Table And API Model Split](0008-metatable-table-and-api-model-split.md)
- [0019. msm_portfolios Package Boundary](0019-msm-portfolios-package-boundary.md)
- [0022. Thin Alembic MetaTable Migration Integration](0022-alembic-metatable-migration-alignment.md)
- [0023. Deterministic Alembic Schema And Identifier Naming](0023-deterministic-alembic-naming.md)
- [0024. Namespace-Scoped Alembic Version Locations](0024-namespace-scoped-alembic-version-locations.md)
- [0025. Direct MetaTable Runtime Binding](0025-direct-metatable-runtime-binding.md)
- [0026. Explicit Pricing Market Data Sets](0026-explicit-pricing-market-data-sets.md)
- [0027. Account Target Position Portfolio Exposure](0027-account-target-position-portfolio-exposure.md)
- [0028. Core Calendar Reference Data Model](0028-core-calendar-reference-data.md)
- [0029. Account Holdings To Virtual Fund Allocation Policy](0029-account-holdings-virtual-fund-allocation-policy.md)
- [0030. Explicit Portfolio Price Source Dependency](0030-explicit-portfolio-price-source-dependency.md)
- [0031. Generic Portfolio Valuation Source](0031-generic-portfolio-valuation-source.md)
- [0032. Portfolio Groups As Many-To-Many Classification](0032-portfolio-group-many-to-many.md)
- [0033. Pricing Valuation Position Boundary](0033-pricing-valuation-position-boundary.md)
- [0035. Pricing Curve Identity And Market-Data Curve Bindings](0035-pricing-curve-identity-and-market-data-curve-bindings.md)
- [0036. Prepared Pricing Valuation Context](0036-prepared-pricing-valuation-context.md)
- [0037. Index Formula And Custom Calculation Framework](0037-index-formula-and-custom-calculation-framework.md)
- [0038. Index User API And FastAPI Exploration](0038-index-user-api-and-fastapi-exploration.md)
- [0039. SDK 8 Hard Cut And 1.0 Package Contract](0039-sdk-8-hard-cut-and-1-0-package-contract.md)
- [0040. Portfolio Temporal Ownership And General Rebalance Execution](0040-portfolio-temporal-ownership.md)
- [0041. Installable Provider HTTP Toolkit](0041-installable-provider-http-toolkit.md)
- [0042. Position Cash Flows In Portfolio Accounting](0042-position-cash-flow-portfolio-accounting.md)
- [0043. SDK 9 And MetaTables Client Hard Cut For The 2.0 Package Contract](0043-sdk-9-metatables-client-hard-cut.md)
- [0044. Namespaced Migration Provider Package](0044-namespaced-migration-provider-package.md)
- [0045. Squashed Initial Schema And Namespaced Packages](0045-squashed-initial-schema-and-namespaced-packages.md)
- [0046. Preserve The Populated Legacy 0017 Schema](0046-legacy-0017-schema-bridge.md)
- [0047. Markets API As The Application Boundary](0047-markets-api-application-boundary.md)
- [0048. Rename DataNode To The MetaTables Time-Index Vocabulary](0048-time-index-vocabulary-rename.md)
- [0049. Portfolio Lifecycle And Account History](0049-portfolio-lifecycle-and-account-history.md)
- [0050. Account Deletion](0050-account-deletion.md)
- [0051. Account Registration In One Transaction](0051-account-registration-in-one-transaction.md)
- [0052. Account Targets In Units](0052-account-targets-in-units.md)
- [0053. Virtual-Fund Allocation Routes And Described Policies](0053-virtual-fund-allocation-routes-and-described-policies.md)
- [0054. Account Exposure To Portfolios And Sized Fund Targets At The Sync](0054-account-exposure-and-sized-fund-targets.md)
- [0055. Calendars As Rules And Exceptions](0055-calendars-as-rules-and-exceptions.md)
- [0056. Asset Trading Calendar Link](0056-asset-trading-calendar-link.md)
- [0057. Asset Calendar Links In Bulk And At Registration](0057-asset-calendar-links-in-bulk-and-at-registration.md)
- [0058. Trade At The Next Observed Price](0058-trade-at-the-next-observed-price.md)
- [0059. Portfolio Currency, FX, Cash Limits And Drifting Weights](0059-portfolio-currency-fx-and-drifting-weights.md)
- [0060. Producers Publish, Markets Reads Only Its Own Tables](0060-producers-publish-markets-reads-only-its-own-tables.md)
- [0061. Retire The Constant Notional Exposure](0061-retire-constant-notional-exposure.md)
- [0062. Capital Given To A Virtual Fund](0062-capital-given-to-a-virtual-fund.md)
- [0063. Policies And Rebalance Strategies For Portfolios And Accounts](0063-a-policy-base-for-portfolios-and-accounts.md)
- [0064. An Order Has Its Own Row](0064-an-order-has-its-own-row.md)
- [0065. Every Portfolio Keeps A Ledger](0065-every-portfolio-keeps-a-ledger.md)
- [0066. A Producer Declares Its Tables As Classes](0066-a-producer-declares-its-tables-as-classes.md)
- [0067. Portfolio Runs In Parallel](0067-portfolio-runs-in-parallel.md)
- [0068. Progress Events On A Long Request](0068-connector-operation-progress.md)

## Command Center Decisions

- [0034. Command Center Asset Monitor Helpers](0034-command-center-asset-monitor-helpers.md)

## Execution Engine Decisions

- [0001. Execution Engine Architecture](execution_engine/0001-execution-engine-architecture.md)

## FastAPI v1 Decisions

- [0001. Calendar CRUD And Summary Route](fast_api/v1/0001-calendar-crud-route.md)
- [0002. Command Center Adapter Discovery](fast_api/v1/0002-command-center-adapter-discovery.md)
- [0003. Fixed Income Pricer API](fast_api/v1/0003-fixed-income-pricer-api.md)
- [0004. Reusable Delete Impact Contract](fast_api/v1/0004-delete-impact-contract.md)

