# Portfolios

The portfolios concept owns portfolio construction workflows. It connects
assets, signals, rebalance strategies, portfolio weights,
portfolio metadata, and portfolio value time series.

## Every portfolio keeps a ledger

Every portfolio keeps a position-aware ledger
([ADR 0065](../../../ADR/0065-every-portfolio-keeps-a-ledger.md)).
`PortfolioBuildConfiguration.accounting_configuration` is required: it states the
ledger's `initial_nav`, its `initial_state_time_index`, its valuation model and its
lifecycle models. `PortfolioEngine` books the fills `PortfolioRebalance` records and
the events the lifecycle models book; the weights and values the portfolio publishes
are projections of the ledger.

For the complete engine contract, source schemas, configuration, ledger fields,
restart semantics, extension hooks, and operational limitations, read
[Position-Aware Portfolio Accounting](accounting.md).

The design follows [ADR 0042](../../../ADR/0042-position-cash-flow-portfolio-accounting.md)
and ADR 0065:

```text
signal weights + execution-market observations
                         |
                         v
        PortfolioRebalance (the strategy's recorded fills)
                         |
                         v
lifecycle observations -> PortfolioEngine <- valuation source, FX
                         |
                         v
             PortfolioAccounting (pure reducer)
                         |
                         v
         PortfolioEventLedgerStorage (authority)
                         |
                         v
      PortfolioWeights and PortfolioValues (published to Markets)
```

`PortfolioAccounting` is intentionally usable in offline tests and examples.
`PortfolioEngine` is the `TimeIndexTableUpdater` boundary: it depends on the
portfolio's `PortfolioRebalance`, its valuation source, its FX source and the
inputs its valuation and lifecycle models declare, and publishes the long event
ledger. Portfolio execution is simulated only by the configured
`RebalanceStrategy`; no broker/account execution source is accepted. The ledger
grain is `(time_index, portfolio_identifier,
event_identifier, event_revision, record_identifier)`. The migration provider creates
that table plus additive state and completed-cash-flow projection schemas.
The pure reducer can also reconstruct positions, cash, obligations, applied
event revisions, and the latest NAV from a complete active ledger after
validating its digest and state chain.

`DividendCashFlowModel` recognizes a receivable using the position at the
entitlement time. Payment later reduces that receivable and increases settled
cash. It therefore works when the originating shares have already been sold,
and settlement does not recognize the dividend a second time.

`MarketPriceValuationModel` values signed positions, cash, and obligations in
the portfolio's currency, at the prices of the portfolio's valuation source:
`PortfolioEngine` reads `valuation_source_instance` with the build's
`valuation_column`. A price is in the portfolio's currency unless the source has a
`price_asset_identifier` column, and a row without a `source_revision` gets one
computed from its time, asset and price. Foreign values require an explicit observation
with grain `(time_index, base_asset_identifier, quote_asset_identifier)` and a
strictly positive `rate`; it does not infer an inverse pair or silently replace
a missing rate. A held asset is always valued at its last observed price, and
FX at its last observed rate, however old: past `maximum_staleness` the price or
rate is marked stale (`ValuationResult.stale_sources`, and `"stale": "true"` in
the ledger's `valuation_references`), never refused. Only a held asset with no
observed price at all raises.

A strategy that states no `execution_model_instance` trades with a default one:
every asset in fractional units, with multiplier 1 and cash settlement, priced in
the currency of its valuation rows. Costs are the strategy's
`execution_cost_model_instances`, for example
`ProportionalExecutionCostModel(rate=0.00018)`.

### Price level and asset events

A valuation source's prices are at the level its producer chose, and the source
states it in `events_in_price` (`InterpolatedPricesConfig.events_in_price`):

- `"adjusted"`, the default, means the prices include every event of the asset: a
  stock's dividends, as if reinvested, and splits; a bond's coupons and redemption.
  Nothing else books them. A source given as a `TimeIndexTableRef` is adjusted.
- A tuple names exactly the event types the prices include: `("split",)` for
  prices adjusted for splits only, `()` for unadjusted prices.

`InterpolatedPrices` adjusts nothing; the setting states the level of the bars it
reads and is not part of its update hash. An asset type lists the events its
assets can have (`AssetType.event_types`): `equity` dividend and split, `bond`
coupon and redemption, `future` expiry. A lifecycle model states the event types
it books (`booked_event_types`; `DividendCashFlowModel` books `dividend`).

- On prices that do not include an event, a run refuses, before it books
  anything, while the portfolio holds or buys an asset whose type lists that
  event and no lifecycle model books it. The refusal names each asset and event.
- A build configuration whose lifecycle model books an event its source's prices
  include is refused: the event would be counted twice.

Use the public extension boundary for unusual economics:

```python
from msm_portfolios.accounting import LifecycleEventModel, PositionCashFlowModel
```

A module-level directly injected model selects source-backed candidates and
returns a flat, columnar `EventBatch`. The engine owns canonical identifiers,
validation, state application, NAV reconciliation, and persistence. A custom
model cannot replace those operations or write a projection directly.

Three offline examples require no backend writes:

```bash
uv run --extra portfolios python \
  examples/msm_portfolios/portfolio_cashflows_and_fx_valuation_example.py
uv run --extra portfolios python \
  examples/msm_portfolios/portfolio_custom_cashflow_model_example.py

uv run --extra portfolios python \
  examples/msm_portfolios/portfolio_perpetual_funding_example.py
```

The first buys and later sells a EUR-denominated stock in a USD portfolio,
recognizes a EUR dividend before the sale, and settles it afterward. The second
defines and injects a user-owned vectorized EUR usage royalty model. The third
models a variation-margined linear perpetual whose same-time funding event is
applied before target sizing.

## Scope

Portfolios answer these questions:

- Which assets are eligible for a portfolio?
- Which valuation source provides the asset values used for returns?
- Which signals produce target weights?
- Which rebalance strategy converts signals into portfolio weights?
- Which updaters store canonical portfolio values, signal weights, and
  portfolio weights?
- Which metadata identifies portfolios, signals, and rebalance strategies?

## Primary Modules

- `msm_portfolios.configuration`: portfolio configuration models.
- `msm_portfolios.time_index`: canonical updaters for portfolios, portfolio
  weights, signal weights, storage initialization, and identity helpers.
- `msm_portfolios.api.series`: `SignalWeightsSeries`, `PortfolioWeightsSeries`
  and `PortfolioValuesSeries`, which publish and read the three published
  series in Markets' own tables (ADR 0060).
- `msm_portfolios.recipes`: what an application reuses around the series:
  publish a signal, read history, run a portfolio, end a signal, delete its
  private rows.
- `msm_portfolios.time_index.contract_instances`: the contract bases an
  application declares its private state tables on (rebalance state, calendar
  events, event ledger), in its own namespace.
- `msm_portfolios.series_history`: `SeriesHistoryPublish`, the object
  `msm series publish` runs to publish an application's existing history to
  Markets.
- `msm_portfolios.rebalance_strategy`: rebalance strategy base classes and
  built-in strategies.
- `msm.models.portfolios`: core SQLAlchemy MetaTable declaration for portfolio
  identity/reference data.
- `msm_portfolios.models.portfolios`: SQLAlchemy MetaTable declarations for
  portfolio descriptive metadata.
- `msm_portfolios.models.rebalancing` and `msm_portfolios.models.signals`:
  SQLAlchemy MetaTable declarations for rebalance strategy metadata and signal
  metadata.
- `msm.api.portfolios`: typed row API for core `Portfolio` identity rows.
- `msm_portfolios.api.portfolios`: typed row API for `PortfolioMetadata`.
- `msm_portfolios.api.market_metadata`: typed row APIs for `SignalMetadata` and
  `RebalanceStrategyMetadata`.
- `msm.services.portfolios`: service helpers for portfolio identity rows.
- `msm_portfolios.contrib`: contributed price and signal updaters.
- `msm_portfolios.utils`: small shared logging and time constants only.
- `msm_portfolios.contrib.signals.regression_utils`: regression helpers used by
  contributed replicator-style signals.

## Key Contracts

Portfolio updaters use canonical time-indexed frames. Portfolio identity should
be deterministic: configuration hashes and signal/rebalance UIDs must be stable
for equivalent configuration payloads.

Canonical markets updaters derive their published identifiers from the same
rule as MetaTables: the Markets namespace keeps bare logical identifiers, and a
producer's namespace prefixes those of its own tables. The default TimeIndexTableUpdater
`hash_namespace` is `mainsequence.markets`. An explicit one isolates update identities
for tests or experiments; it isolates no data.

Signal observation, rebalance decision, execution, valuation, and analytical
time are separate concepts. Every canonical timestamp must come from a signal,
persisted calendar event, execution bar, or valuation observation. Job time and
generic frequency strings are not economic clocks.

Use the typed row API for registry records:

```python
import msm

from msm.api.calendars import Calendar
from msm.api.portfolios import Portfolio

msm.start_engine(
    models=["Calendar", "CalendarSessionRule", "CalendarException", "Portfolio"]
)

calendar = Calendar.create_from_pandas_calendar(
    "24/7",
    "CRYPTO_24_7",
    display_name="Crypto 24/7",
)

portfolio = Portfolio.upsert(
    unique_identifier="btc-eth-target",
    calendar_uid=calendar.uid,
)
```

`PortfolioCalendarEvents` publishes the session opens or closes of a stored
calendar at their actual UTC timestamps, including early closes and DST shifts.
It computes them with `Calendar.sessions` from the calendar's session rules and
exceptions; see [Calendars](../../msm/calendars/index.md).
`CalendarEventSignal` and `ImmediateSignal` declare that published table as a
dependency. A price's `time_index` is the moment it was observed, and a trade
happens only at an observed price ([ADR 0058](../../../ADR/0058-trade-at-the-next-observed-price.md)):

- **Earliest moment.** The strategy's moment is the signal's `time_index` for
  `ImmediateSignal` and each selected open or close for `CalendarEventSignal`.
  While the portfolio's calendar is in session (`market_open <= t <=
  market_close`) the earliest moment is that moment; otherwise it is the next
  `market_open`. On `CRYPTO_24_7` every moment is in session.
- **Next observed price.** Each asset trades at the first row of the portfolio's
  valuation source at or after the earliest moment, strictly after the signal
  that set the target, and inside a session (`market_open < time_index <=
  market_close`: a bar stamped at an open is not). Rows with `interpolated=True`
  never count, and the fill column must be observed at its row's time, a close
  or a mark; `open`, `high`, `low` and `vwap` are refused.
- **Independent fills.** Each asset fills at its own next price, and only a step
  of its order writes a row (`complete`, `partial`, `cancelled` or `expired`);
  between fills the unfilled part is cash. A missing price makes the trade wait, and a newer
  target replaces the running rebalance at the first instant it could trade. A
  waiting asset looks for its price from its target's earliest moment, so a slow
  source's bar still counts when it arrives late.
- **Execution policy.** These are facts. The choices are the strategy's
  `execution_policy` (`ExecutionPolicy`, hash-bearing; every built-in strategy
  has it), whose defaults are the owner's decisions: shares sized at the decision
  (`sizing="at_decision"`, or `"at_fill"`), no negative cash
  (`negative_cash`: `not_allowed`, `fraction_of_nav`, or `fixed_amount`,
  converted with the ledger's `initial_nav`), sells before buys, buys short of
  cash at one instant filling the same fraction (`pro_rata`), a buy cash cannot
  cover filling what it can and waiting for the rebalance's pending sells, then
  cut and cancelled with the reason `insufficient_cash` (`cut_and_cancel`), and
  the portfolio calendar gating trades (`calendar_gating="none"` lifts the
  earliest-moment wait and the session check). `PortfolioRebalance` keeps the
  book's shares and cash in each row's `strategy_state` and resumes from them.
  The book is in the portfolio's currency
  (`PortfolioBuildConfiguration.valuation_asset_identifier`); with
  `fx_source_instance`, prices quoted in another currency (the valuation
  source's `price_asset_identifier`) are converted at the last observed rate,
  and without it every asset must be priced in the portfolio's currency
  ([ADR 0059](../../../ADR/0059-portfolio-currency-fx-and-drifting-weights.md)).
- **Time stamps.** A signal's `time_index` is the moment it was known, as a
  price's is; its producer is responsible for it.
- **Signal lifetime.** `signal_lifetime` (a `timedelta`, for example 30 minutes
  or 20 days) is a field of every rebalance strategy
  ([#114](https://github.com/mainsequence-projects/MainSequenceMarkets/issues/114)).
  An event at time `t` acts only on the latest signal, and not at all when
  `t - signal time_index > signal_lifetime`; a signal exactly that old is still
  valid. There is no fallback to an earlier signal, which would be older still.
  The age is measured in economic time from the signal's own `time_index`, never
  by the job's clock: an inference from the execution engine ADR's timer at the
  signal's time plus the lifetime, not a recorded decision. A target already too
  old at its earliest moment, or at its first bar for a strategy with its own
  bars, never trades and writes no row. A running rebalance whose signal passes
  its lifetime stops at its next event: the first instant one of its orders has an
  eligible price, or its next bar. It keeps what it filled, each unfinished order
  writes an `expired` row with no price and its weight unchanged, and the rest is
  dropped (`cancelled_shares`, `cancel_reason: "signal_lifetime"` in the row's
  state). The position ledger books what
  filled and records each expiry as progress. Not set (`None`), a signal never
  expires and the strategy and its identities are as before; a lifetime is part
  of the strategy's revision and the portfolio's configuration hash.

`PortfolioCalendarEvents` publishes events only up to the time it runs, so a
target set while the market is closed waits for a run after the next open has
been published. The dependency must publish both `market_open` and
`market_close`. On an incremental run the latest open and close before the
window are read explicitly, so a window that starts mid-session knows the market
is open. Strategies with their own bars (`TimeWeighted`, `VolumeParticipation`,
`LiquidityConstrained`, `TrailingAverageDailyVolumeParticipation`) trade at
them, under the same conditions (see below). Event selection and state transitions
occur in the strategy below `PortfolioRebalance`; neither `PortfolioWeights` nor
`PortfolioValues` builds a rebalance index.

`calendar_identifier` and `calendar_events_instance` are required for
`ImmediateSignal` and `CalendarEventSignal`. The event producer requires the stored
`Calendar.unique_identifier`. A calendar is found by that value only: several
stored calendars can come from one library calendar, so a `source_identifier`
does not name one. Missing and failed calendar lookups raise an error; neither
the producer nor the strategy substitutes a local pandas or synthetic calendar.

Create the calendar with its session rules and exceptions before running the
portfolio graph. A calendar created from the library runs to the last date the
library can answer for, so nothing has to be extended as time passes. The
producer's first run starts at the calendar's `valid_from` when that is later
than 2018-01-01. A window that ends after the calendar's `valid_to` fails with
`CalendarRangeError`.

`Portfolio.upsert(...)` writes only the portfolio identity row. Portfolio
constituents, weights, values, and optional index publication are separate
portfolio workflows.

### Strategies with their own bars

`TimeWeighted`, `VolumeParticipation`, `LiquidityConstrained` and
`TrailingAverageDailyVolumeParticipation` fill each order over several of their own
bars ([#90](https://github.com/mainsequence-projects/MainSequenceMarkets/issues/90)):

- **The order is fixed at the decision.** A bar trades only toward a signal observed
  strictly before it, so a new target's earliest moment is the first of the strategy's
  bars after its signal (inside the strategy's window). Its order is sized once, at the
  instant before: target weight x NAV / price, with each asset's last bar strictly
  before the earliest moment, as `ImmediateSignal` sizes its own. A newer target
  replaces the running rebalance at its earliest moment.
- **Each bar fills a slice.** The strategy decides how much of each open order a bar
  may trade; the slices never add up to more than the order, and an asset trades only
  at its own observed bar, at that bar's price. `TimeWeighted` spreads the order evenly
  from its earliest moment to `rebalance_end` that day: each bar's slice is what that
  schedule is still short of, so an asset that missed bars catches up at its next one.
  `VolumeParticipation` trades at most `max_percent_volume_in_bar` of a bar's volume,
  `LiquidityConstrained` at most `max_liquidity_fraction` of the available liquidity,
  and `TrailingAverageDailyVolumeParticipation` at most what is left of its daily cap and
  `max_bar_participation` of the bar's notional.
- **The cash setting applies.** The strategies have the same `execution_policy` as
  `ImmediateSignal`, with the same defaults: sells are booked before buys at a bar,
  buys use the cash on hand plus the allowed negative cash, buys short of cash fill
  the same fraction of their slices, and once the rebalance's sells have filled, what
  a buy cannot pay is cut and its order cancelled (`insufficient_cash`). The strategies
  read no calendar, so `calendar_gating` has nothing to gate.
- **The book.** Only a step of an order writes a row: `partial`, `complete`,
  `cancelled` or `expired`, never `pending` or `superseded`. Each row's
  `strategy_state` holds the decision, the order and the book's shares and cash, as for
  `ImmediateSignal`, plus the strategy's facts about the bar under `"bar"` (volume,
  liquidity, elapsed time, daily capacity). A resumed run rebuilds the book from the
  stored rows, and the ledger books each recorded slice.
- **Size.** The book's unit is the NAV at the portfolio's first rebalance, the
  ledger's `initial_nav` (ADR 0065). For `VolumeParticipation`,
  `LiquidityConstrained` and `TrailingAverageDailyVolumeParticipation`, a bar's
  capacity of `q` shares of the asset is `q / initial_nav` shares of the book, and a
  fixed-amount negative cash limit is converted with it. `executed_quantity` and
  `executed_notional` are in the book's unit.

## General Rebalance Architecture

[ADR 0040](../../../ADR/0040-portfolio-temporal-ownership.md) records the
implemented general strategy boundary. `ImmediateSignal`,
`CalendarEventSignal`, `TimeWeighted`, `VolumeParticipation`, and
`LiquidityConstrained` are concrete strategies below that boundary; none of
them defines the architecture itself.

```text
SignalWeights target intent --------------------------+
                                                       |
strategy-declared observed inputs ---------------------+--> PortfolioRebalance
  calendar events, bars, volume, quotes, book depth,          generic stateful updater
  available liquidity, schedules, or fills                         |
                                                                   v
                                                     PortfolioRebalanceStateStorage
                                                     active intent, partial progress,
                                                     remaining target, provenance
                                                                   |
                                                                   v
valuation source, FX, lifecycle inputs ---------------------------+--> PortfolioEngine
                                                                        event ledger
                                                                            |
                                                         +------------------+-----------------+
                                                         v                                    v
                                                 PortfolioWeights                      PortfolioValues
                                                 weights projection                    values projection
                                                         |                                    |
                                                         v                                    v
                                               PortfolioWeightsStorage                PortfoliosStorage
                                                                                              |
                                                                                              v
                                                                                       PortfolioAnalytics
```

The portfolio composes the rebalance strategy and includes its serialized
policy and declared dependency identities in portfolio/update hashing. It does
not subclass the strategy and does not copy or generate strategy dates.

The strategy contract owns dependency declaration, input validation, target
cutoff and succession, source-event selection, partial state transitions, and
completion. The generic rebalance updater contains no branch for immediate,
calendar, time, volume, or liquidity strategies. A missing future bar, quote,
liquidity observation, or fill leaves the target unfinished; it never forces a
completion timestamp.

`PortfolioTable.calendar_uid` remains required portfolio reference metadata;
it does not implicitly schedule rebalances. Calendar-aware strategies declare
their published calendar-event input explicitly. Strategies driven by bars,
volume, quotes, order-book depth, available liquidity, schedules, or fills do
not gain calendar events merely because the portfolio has a reference
calendar.

`PortfolioRebalanceStateStorage` is a portfolio-level state ledger, not a
broker order/fill ledger. `PortfolioEngine` books its recorded fills and values the
portfolio at the valuation source's observations; `PortfolioWeights` projects the
events of the ledger that changed a position, and `PortfolioValues` the NAV at each
ledger time. Missing
future bars or liquidity leave an order open, `partial` or without a row yet;
they do not create a completion timestamp.

### Trailing daily-liquidity participation

`TrailingAverageDailyVolumeParticipation` separates capacity estimation from
execution pricing. It declares two independent asset-indexed sources:

```text
completed daily liquidity bars (daily VWAP, daily volume)
  -> trailing average daily notional
  -> per-asset session cap

observable intraday execution bars (execution price, bar volume)
  -> per-bar cap
  -> actual execution price and quantity
```

For each asset, completed historical daily notional is
`daily_vwap * daily_volume`. The strategy averages the most recent configured
number of completed observations that were available strictly before the
session execution window began. A current-session or future daily VWAP is
never eligible because VWAP is an ex-post statistic. Daily input timestamps
must therefore represent the right edge/availability time of completed bars.

The order is fixed at the decision. At each intraday bar its slice is, in the
portfolio's currency, the lesser of the remaining per-session daily cap and the
configured fraction of the current observed bar's notional, and never more than
the order has open; the book's unit, the ledger's `initial_nav`, turns it into shares
of the book. The stored
`execution_price` is always the configured field from the intraday execution
source, such as `close`, `mid_price`, or an arrival-price observation. It is never
the historical daily VWAP. Daily capacity consumed counts what filled, after the
execution policy's cash rules, and is persisted per asset in
`strategy_state["bar"]`, so a restart or a same-session target supersession cannot
reset the participation limit.

The history read is bounded by `history_lookback_days`. Rolling daily capacity,
signal targets, and timestamp-to-observation groups are prepared once per run;
the transition loop does not rescan the full daily history for each intraday
bar. Apart from sorting unsorted source frames, preparation is linear in the
daily and intraday input rows, followed by the unavoidable emitted state
transitions.

Use
`examples/msm_portfolios/portfolio_trailing_adv_participation_preview.py` to
preview this state machine against registered daily-liquidity and intraday-bar
tables. The example filters both source reads to the requested assets, applies
the strategy-owned bounded history window, and prints quantities and cap
consumption without writing `PortfolioRebalanceStateStorage`. Production
portfolio workflows inject the same strategy into
`BacktestingWeightsConfig.rebalance_strategy_instance` and let
`PortfolioRebalance` persist the resulting transitions.

## Portfolio Read Services

Reusable portfolio output reads live under
`src/msm_portfolios/services/portfolio_reads.py` and are exported from
`msm_portfolios.services`:

```python
from msm_portfolios.services import (
    latest_portfolio_weights,
    portfolio_values,
    signal_weights,
)

weights = latest_portfolio_weights(
    ["btc-eth-target"],
    weights_date="2026-05-25T00:00:00Z",
    as_of=True,
    repository_context=runtime.context,
)
values = portfolio_values(
    ["equity-tracker", "income-fund", "btc-eth-target"],
    start="2026-05-01T00:00:00Z",
    end="2026-05-31T00:00:00Z",
    repository_context=runtime.context,
)
signal = signal_weights(
    "signal-uid",
    start="2026-05-01T00:00:00Z",
    repository_context=runtime.context,
)
```

Every read is compiled SQL on Markets' own tables (`PortfoliosStorage`,
`PortfolioWeightsStorage`, `SignalWeightsStorage`) and on nothing else. A
published series is stored only there, whichever application computed it.

`latest_portfolio_weights(...)` reads portfolio weights by
`PortfolioTable.unique_identifier`, which is the storage-facing
`portfolio_identifier`. Pass `as_of=True` for latest-at-or-before snapshot
selection, `as_of=False` for exact timestamp matching, and `order="asc"` for
the earliest snapshot when no `weights_date` is given.

`portfolio_values(...)` reads value rows for one or more portfolios, with
optional `start`, `end`, `latest_only` and `limit`. `signal_weights(...)`
reads one signal's rows, newest first unless `order="asc"`, with optional
`start`, `end` and `limit`. These helpers return market-domain row
dictionaries. Command Center tabular frames and dashboard formatting are
consumer concerns.

Use an explicit `repository_context` for live platform reads. Tests and
downstream adapters may pass an `executor` callable for the SQL statements, as
`tests/msm_portfolios/services/test_portfolio_reads.py` does. See
`examples/msm_portfolios/portfolio_read_services.py` for an offline example
with injected executors. An application on the `remote` row backend reads the
same rows with the series operations and recipes below.

## Published Series

Markets reads and writes only its own tables (ADR 0060). Signal weights,
portfolio weights and portfolio values of a registered signal or portfolio are
stored once, in `SignalWeightsStorage`, `PortfolioWeightsStorage` and
`PortfoliosStorage`. An application publishes their rows to Markets and reads
them back from Markets; it has no table for them and keeps no copy. The one
exception is a signal it computes: that signal is its own node, which writes the
application's own signal table and publishes the same rows
([A Computed Signal Is Its Own Node](#a-computed-signal-is-its-own-node)).
Publishing shares the rows with every reader of Markets, so a portfolio that
must not be shared is not registered. The skill
`.agents/skills/ms_markets/platform/producer_boundary/SKILL.md` teaches the
pattern to an application that builds on ms-markets.

`msm_portfolios.api` has one row class per series. Under the `runtime` backend
each operation is compiled SQL on Markets' table; under `remote` it is
`POST /api/v1/rows/{resource}/{operation}/`
([Row Operations](../../../fast_api/v1/rows.md)).

| Row class | Resource | Key | Rows |
| --- | --- | --- | --- |
| `SignalWeightsSeries` | `signal-weights` | `SignalMetadata.signal_uid` | `time_index`, `asset_identifier`, `signal_weight` |
| `PortfolioWeightsSeries` | `portfolio-weights` | `Portfolio.unique_identifier` | `time_index`, `asset_identifier`, `weight`, `weight_before`, `price_current`, `price_before`, `volume_current`, `volume_before` |
| `PortfolioValuesSeries` | `portfolio-values` | `Portfolio.unique_identifier` | `time_index`, `close`, `return`, `calculated_close`, `close_time`, `valuation_stale` |

| Operation | What it does |
| --- | --- |
| `publish(key, rows)` | Writes rows of one key in one transaction. A row equal to the stored row of the same time (and asset) is skipped; a different one refuses the call and nothing is written. At most `PUBLISH_MAX_ROWS` (10,000) rows per call. Answers a `SeriesPublication`: rows written and skipped, and the key's first time, last time and row count after the call. |
| `window(keys, start, end, columns, ...)` | Rows of several keys with `start <= time_index <= end`, one page of at most `limit` rows (default 5,000, at most `READ_MAX_ROWS`, 9,000) from `offset`; `newest_first` reverses the order. The two weights series also take `assets`. |
| `last(keys, at, ...)` | The last rows at or before `at` (before it with `inclusive=False`): per key, or per asset with `by="asset"` on the two weights series. At most 9,000 rows. |
| `bounds(keys)` | First time, last time and row count of each key, in the order given. |
| `assets(key)` | Every asset the key has ever had a row for. The values series answers the assets of the portfolio's weights. |
| `delete_after(key, time)` | Deletes the key's rows after `time`, so they can be published again. |

`publish` on signal weights applies the signal rules in Markets: times carry a
timezone, weights are finite numbers, assets are registered, an asset the
signal held and an observation leaves out is written at `0`, and an
observation at or before the signal's last stored time is refused unless it
equals what is stored. `publish` on the two portfolio series refuses rows at or
after the portfolio's retirement. With `new_only=True`, `publish` leaves out the
rows at or before the key's last stored time without comparing them. Before it
writes, it reads once: the key's row, its bounds and its rows' assets.
`SeriesRows.frame()` gives a DataFrame indexed like the table.

### Managers

`Portfolio.managed_by` and `SignalMetadata.managed_by` name the principal that
created the row (`msm.api.managers`). The Markets API records it from the
acting identity of the create call: `branch:<uid>` for a workload of a code
repository branch (every Job, release and Agent of one application in one
Environment), `user:<uid>` for a person or any other identity. A caller never
sends it: a payload that carries `managed_by` is refused.

Through the Markets API, `publish`, `delete_after` and the delete of the row
are refused with 403 for any caller but the manager. A row with no manager
accepts none of them until an Organization admin assigns one with
`Portfolio.assign_manager(uid, managed_by)` or
`SignalMetadata.assign_manager(uid, managed_by)`. Outside the Markets API (the
`runtime` backend in a script, a Job or a test) nothing is checked, because
that process reaches the tables with its own MetaTables grants, and a row it
creates has no manager.

### The Engine Publishes

`PortfolioWeights` and `PortfolioValues` are not `TimeIndexTableUpdater`s:
they are bound to no table and MetaTables keeps no update record of them
(`msm_portfolios.series_nodes`).
`run()` computes `update()` and publishes the rows through the series row
class; it runs nothing else. A node's progress is the series itself
(`bounds` and `last`). A row at or before the key's last stored time is not
published again (`publish(new_only=True)`), so running the same window twice
writes nothing. The same
code runs in an application under the `remote` backend and in the Markets
deployment under `runtime`.

`PortfolioWeights` publishes, for each event of the portfolio's ledger that changes a
position, the weight of each asset it changed: the position's value over the NAV after
the event (`weight`) and before it (`weight_before`), and the price the ledger booked
it at (`price_current`). `PortfolioValues` publishes the NAV at each ledger time over
the ledger's `initial_nav` (`close`, so a portfolio starts at 1), its change
(`return`) and `valuation_stale`. Both project the portfolio's `PortfolioEngine`.

### Running portfolios

`run_portfolios` runs every portfolio of a tick in one MetaTables invocation
(`run_updaters`, MetaTables ADR 0031, issue #133). The heads are the portfolios'
`PortfolioEngine`s. MetaTables joins their graphs by update uid, so a node
several portfolios share runs once, and every node runs after what it reads:

```text
prices, calendar events, strategy inputs, signal inputs  (each shared node once)
        -> computed signals                       (each writes its table and publishes)
        -> PortfolioRebalance of each portfolio   (reads its signal)
        -> PortfolioEngine of each portfolio      (the heads)
then, per portfolio: PortfolioWeights.run(), PortfolioValues.run()
```

A computed signal is a node of that graph: the rebalance depends on it, so it
runs first, once however many portfolios read it
([A Computed Signal Is Its Own Node](#a-computed-signal-is-its-own-node)). A
signal whose weights arrive only by publication (`ApplicationWeights`) is no
node and has no edge: the rebalance reads it from Markets.

### A Computed Signal Is Its Own Node

The owner decided on 2026-11-24 that a signal its producer computes is an
independent time series, updated by its own node, for example every minute
([ADR 0060](../../../ADR/0060-producers-publish-markets-reads-only-its-own-tables.md),
decisions 2 and 5 amended). The rebalance applies its own rules (say weekly) and
uses the latest observation at or before each rebalance date.

- **The node.** `SignalWeights` and its subclasses (`FixedWeights`, `MarketCap`,
  `ExternalWeights`, `IntradayTrend`, `ETFReplicator`) are MetaTables updaters.
  Their `output_table=` is the producer's own `SignalWeightsTS` instance, which
  holds every signal it computes, keyed by `signal_uid`. Markets' own table is
  refused: only publishing writes it.
- **Its update.** It writes the signal's `SignalMetadata` row when that is
  missing or changed. It keeps the computed rows after the signal's last row in
  its table, publishes them to Markets' `SignalWeightsTS` (`SignalWeightsSeries`,
  with the publish rules and the manager check), and returns them, and MetaTables
  writes them to the table.
- **Failures.** A failed publish writes nothing. A write that fails after the
  publish is computed again by the next run, and Markets leaves out the rows it
  has.
- **Its progress.** The table's update statistics. Its `dependencies()` are its own
  inputs, which MetaTables runs before it.
- **The rebalance.** `PortfolioRebalance.dependencies()` names it as
  `signal_weights`. The rebalance reads its window, and each asset's last row
  before it, from the signal's table, and never runs or publishes a signal.
- **A first run.** It starts at the signal's first observation, from the table's
  statistics.
- **Its identity.** Its `signal_uid` is its class and configuration, never its
  table or namespace.

```python
# my_provider/tables.py
from msm_portfolios.time_index.signals.storage import SignalWeightsInstance


class ProviderSignalWeights(SignalWeightsInstance, ProviderBase):  # its own base
    __instance_key__ = "signals"
    __metatable_namespace__ = "my-provider"
    __markets_storage_app__ = "my_provider"
```

```python
from msm_portfolios.contrib.signals import FixedWeights
from my_provider.tables import ProviderSignalWeights

signal = FixedWeights.from_signal_configuration(
    fixed_weights_configuration,
    output_table=ProviderSignalWeights,
    namespace="my-provider",
)
```

Both kinds of signal are `SignalWeightsSource`s: the `signal_uid`, how long a weight
holds (`maximum_forward_fill`), the asset list, interpolation and
`first_observation_time`. `signal_weights_instance` takes either.

A failed node stops only the portfolios that need it. `run_portfolios` answers
`ran`, a `PortfolioRun` for each portfolio that ran, and `failed`, each portfolio
the preflight refused, whose node or a dependency failed, or whose publication
failed, with its position, identifier and reason. `run_portfolio` is the same
for one portfolio and raises what stopped it.

### A Producer's Own Updaters And Parallel Runs

`run_portfolios(..., updaters=[...], node_job=None, max_parallel_nodes=-1)`
([ADR 0067](../../../ADR/0067-portfolio-runs-in-parallel.md)):

- **`updaters`.** The producer's own updaters run in the same invocation, as heads
  next to the ledgers, so what they share with a portfolio runs once. Each one's
  MetaTables `UpdaterOutcome` is in `PortfolioRuns.updaters`, in the order given.
  One that fails stops only what needs it; the portfolios still publish.
- **`node_job` and `max_parallel_nodes`.** They go to MetaTables' `run_updaters`
  unchanged, and neither is part of any identity.
  - Without `node_job`, the default, every node runs in this process, one after
    another.
  - With it, each node runs in its own run of that Job, and independent nodes run
    at the same time, up to `max_parallel_nodes` (`-1`, no limit).
  - The weights and values are published in this process after the graph, either
    way: a ledger that ran in a node Job run is read from its table.

```text
run_portfolios([A, B], updaters=[X], node_job="Updater node", max_parallel_nodes=4)

  bars ─> prices ─┬─> rebalance A ─> ledger A ─┐
  calendar events ┼─> rebalance B ─> ledger B ─┼─> publish A, then B (this process)
                  └─> X                        │
  (each box one node Job run; independent ones at the same time)
```

A node Job run is a new process. MetaTables rebuilds the node's updater from its
saved configuration and imports its classes by their address. A run in which a node
cannot be rebuilt is refused before anything starts: every portfolio fails with that
error, and every updater's outcome is `not_run`.

- **Tables.** Every table of the graph is a top-level class statement (ADR 0066).
- **Signals.** A rebalance saves a computed signal by its update and a published
  `ApplicationWeights` as its pydantic model. A node Job run rebuilds both.
- **The rebalance's portfolio.** `PortfolioRebalanceConfiguration.portfolio_identifier`
  saves the portfolio the run resolved, outside the update hash, so the rebuilt
  rebalance needs no resolver.
- **Shared reads.** One runtime lookup, one read of each calendar and the rows
  passed between nodes apply inside one Job run. Another node's result is read from
  its table.

Node Job mode needs a hosted runtime, so develop and test without `node_job`. The
producer declares the node Job in its workflow file, next to the Job that calls
`run_portfolios`, which needs `runner` access to it (`sized_runner` when a node
declares its size):

```yaml
resources:
  - key: updater-node
    kind: job
    spec:
      name: Updater node          # the node_job argument
      execution_path: jobs/run_updater_node.py
      cpu_request: "1"
      memory_request: "2"
      max_runtime_seconds: 3600
  - key: run-portfolios
    kind: job
    spec:
      name: Run portfolios
      execution_path: jobs/run_portfolios.py
    access:
      resources:
        - key: updater-node
          policy: runner
```

```python
# jobs/run_updater_node.py
from msm_portfolios.node_job import run_node

if __name__ == "__main__":
    run_node()
```

`run_node()` runs MetaTables' `run_updater_node()` inside the same per-run scopes as
`run_portfolios`. A node Job run is a workload of the producer's branch, so a
computed signal it publishes has the same manager as the Job that created it
(`branch:<uid>`, ADR 0060).

Run logs and stopped runs, for every portfolio run in a hosted Job, with or without
`node_job` (MetaTables 0.1.92):

- **Run logs are read with the reader's own access.** `get_logs()` and MetaTables'
  Admin take a hosted run's lines from the platform as the person or workload that
  reads them. A reader without `viewer` on the run's Job, or `reader` on the producer's
  branch, gets `access_required` and no lines; the run itself is not affected. The
  producer's owners give that access to people in the platform. Never give the
  MetaTables API, or any MetaTables workload, a policy on the producer's branch, Jobs or
  releases. ms-markets 6.4.2 said to attach `reader` for the MetaTables API on the
  producer's branch: that was wrong, and if it was done, detach it.
- **A stopped run ends itself.** When the platform stops a Job run (a cancel, its
  maximum runtime, a node eviction), MetaTables ends the run's update as failed and
  closes its invocation. For that to work:
  - do not catch `SystemExit` or `BaseException` around `run_portfolios` or inside an
    updater;
  - start each Job with `execution_path`, as above, not a shell command, which does
    not pass the stop signal on.
- **With `node_job`, cancel the Job run that called `run_portfolios`.** Cancelling it
  stops the node Job runs it started, ends their updates as failed and closes the
  invocation; the `runner` policy above lets it stop them. Cancel that run, not each
  node. When it stops for another reason (maximum runtime, eviction, memory), the nodes
  it started finish and the invocation stays open: close it with
  `TableUpdateRun.close_invocation(invocation_uid)` once no node is running.
- **A killed run holds its updaters until the next run frees them.** A run killed
  without reporting its end (memory exhaustion, a lost node) leaves its updaters held.
  The next run that needs them asks the platform whether the holder's Job run is alive,
  and ends it as failed if it is not. A holder in the same Job needs nothing declared.
  When two of the producer's Jobs run the same updaters, the workflow file gives each
  `viewer` on the other.

`PortfolioWeights.run()` and `PortfolioValues.run()` publish what the ledger holds
and run nothing. `PortfolioValues.run()` answers `portfolio_weights`,
`portfolio_values` (the values' `SeriesPublication`, `None` when nothing was new)
and `portfolio`, and records the portfolio's signal on its `Portfolio` row. The
nodes do not fill the `*_table_update_uid` columns of `PortfolioTable`.

### Recipes

`msm_portfolios.recipes` holds what an application reuses around the series.
Each recipe is built only on the series operations, the registry row classes
and the engine nodes, so it works the same under both backends. The
application applies its own rules (which assets or owners it accepts) before
it calls one.

| Recipe | What it does |
| --- | --- |
| `publish_signal_weights(signal_uid, observations, *, description=None)` | Creates the signal's `SignalMetadata` row on its first publication (its manager is the caller), publishes `{time: {asset: weight}}` observations, and answers rows written and skipped, the assets, and the first and last time. |
| `signal_history(signal_uids, *, latest=0)` | First and last observation of many signals in one call; with `latest`, each signal's latest observations as a time by asset matrix. |
| `portfolio_history(portfolio_identifier, *, limit=100, offset=0)` | A portfolio's values newest first, with the total count. |
| `weights_as_of(portfolio_identifiers, at=None)` | Each portfolio's latest executed weights at or before `at`. |
| `portfolio_preflight(portfolio_configuration, *, portfolio_identifier=None)` | Why a portfolio cannot run yet, for example a published signal with no observation. A computed signal is computed by the run. |
| `run_portfolios(portfolio_configurations, *, rebalance_output_table=None, event_ledger_output_table=None, namespace=None, portfolio_resolver=None, updaters=(), node_job=None, max_parallel_nodes=-1)` | Runs every portfolio's ledger, and the producer's own `updaters`, in one joined MetaTables run from each signal's first observation (shared prices, calendar events, computed signals and inputs once, each rebalance, each ledger), in this process or in node Jobs. Creates each `Portfolio` row when it does not exist (its manager is the caller), publishes the weights and values each ledger projects, and answers `ran`, `failed` and `updaters` (see "Running portfolios"). |
| `run_portfolio(portfolio_configuration, *, rebalance_output_table=None, event_ledger_output_table=None, ..., node_job=None, max_parallel_nodes=-1)` | `run_portfolios` for one portfolio: answers what was written and whether a first rebalance happened, or raises what stopped it. |
| `end_signal(signal_uid)` | Deletes a signal's weights and its metadata in one Markets call (`SignalMetadata.end`). |
| `end_signals(signal_uids)` | Ends several signals in one Markets call and one transaction (`SignalMetadata.end_many`); a missing or refused signal is listed in `failed` with the reason and never stops the others. |
| `delete_private_series(tables, *, portfolios=(), calendars=(), accounts=(), signals=())` | Deletes the application's private rows of the given keys, a table before the tables it references, before the registry delete. A computed signal's table refuses `end_signal` until its rows are deleted. |

## Private State Tables

Rebalance state, calendar events and the event ledger are private to the
application that runs the portfolio. It declares each one with a class statement
on the contract's base in `msm_portfolios.time_index.contract_instances`
(`PortfolioRebalanceStateInstance`, `PortfolioCalendarEventsInstance`,
`PortfolioEventLedgerInstance`), in its own MetaTables namespace, migrated by its
own Alembic provider. ms-markets owns each contract: columns, dtypes, nullability,
time index, index names, foreign keys, lookup indexes and storage layout.

```python
# my_provider/tables.py
from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

from metatables import sqlalchemy_naming_convention
from msm_portfolios.time_index.contract_instances import (
    PortfolioEventLedgerInstance,
    PortfolioRebalanceStateInstance,
)


class ProviderBase(DeclarativeBase):
    metadata = MetaData(naming_convention=sqlalchemy_naming_convention())


class ProviderRebalanceState(PortfolioRebalanceStateInstance, ProviderBase):
    __instance_key__ = "main"
    __metatable_namespace__ = "my-provider"
    __markets_storage_app__ = "my_provider"


class ProviderEventLedger(PortfolioEventLedgerInstance, ProviderBase):
    __instance_key__ = "main"
    __metatable_namespace__ = "my-provider"
    __markets_storage_app__ = "my_provider"
```

```python
from msm_portfolios.time_index import PortfolioValues
from my_provider.tables import ProviderEventLedger, ProviderRebalanceState

values = PortfolioValues(
    portfolio_configuration=portfolio_configuration,
    rebalance_output_table=ProviderRebalanceState,
    event_ledger_output_table=ProviderEventLedger,
)
```

Each class is a `class` statement at the top level of a module of the
application's repository, never one a function returns or one in the script that
is run: a node Job run in another process imports it by its address
(`my_provider.tables:ProviderRebalanceState`, ADR 0066). Its own attributes say
which instance it is: `__instance_key__`, `__metatable_namespace__` and
`__markets_storage_app__` are required, and none falls back to Markets' own
namespace or app. The class also inherits the application's declarative base.

Its table is `<storage_app>__<contract>__<instance_key>` and its MetaTable
identifier `<Contract>.<instance_key>`, prefixed with the namespace when it is not
the default Markets one (`my-provider.PortfolioRebalanceStateTS.main`). The
application's Alembic provider targets its base's metadata and lists the classes
as `metatable_models`. The instance's foreign keys point at Markets' own column
objects and no Markets table is copied into that metadata, so autogenerate
changes the application's tables only. `msm.storage_instances` describes the
other contracts' bases (`TradesInstance`, `SignalWeightsInstance`,
`InterpolatedPricesInstance`, `DiscountCurvesInstance` and others), each declared
the same way; `__cadence__` is for a contract that declares none.

Bind the engine to them with `rebalance_output_table=` and
`event_ledger_output_table=` on `PortfolioValues`, `PortfolioWeights` and
`run_portfolio`, and with `output_table=` on the calendar events updater and on a
computed signal (its `SignalWeightsTS` instance,
[A Computed Signal Is Its Own Node](#a-computed-signal-is-its-own-node)). `namespace=` on a node is the MetaTables
hash namespace of the chain, not a table's namespace; a private table's
namespace comes from its class. `InterpolatedPrices` requires `output_table=`,
the application's own table of that interpolation configuration
([The Table Of An Interpolation Configuration](#the-table-of-an-interpolation-configuration)).

A private table may reference a registry row with a physical foreign key (each
contract gives its instances its keys to
`Portfolio.unique_identifier`, `Asset` and `Calendar`) and declares its delete
action. That key points from the application to Markets and is the only
coupling between them. Markets does not discover, count or name the table:

- a registry delete deletes Markets' own rows and lets the database apply
  every key;
- a `RESTRICT` key that refuses answers 409 with the database's message;
- the application deletes its own rows first, with `delete_private_series`.

### Moving Existing History

Nothing moves by itself. A person runs each step, in each Environment:

1. `msm registry assign-manager --manager branch:<uid>` with `--portfolio
   <unique_identifier>`, `--signal <signal_uid>` (both repeatable) or
   `--unmanaged` (every portfolio and signal with no manager) lists the rows;
   with `--execute` it assigns the manager (`msm.api.managers.assign_managers`).
   The `msm` command imports only `msm`: to assign signals, pass
   `--attach module:callable`, a callable that attaches the runtime and imports
   `msm_portfolios.api`. Through the Markets API only an Organization admin may
   assign one.
2. `msm series publish module:callable` reads an application's own table with
   the operator's own MetaTables access and compares it with the series in
   Markets; with `--execute` it publishes the rows key by key and compares
   `bounds` again. The callable returns
   `msm_portfolios.series_history.SeriesHistoryPublish(source=<storage class>,
   series="signal-weights" | "portfolio-weights" | "portfolio-values",
   keys=[...])`; with no `keys`, every key of the source is published. The
   source is unchanged, and publishing the same history again writes nothing.
3. The application drops its own table in a later revision of its own, once
   every key is verified.

Both commands take `--json`. `msm series move` and `msm series rollback` copy
rows between two tables with the operator's own access
(`msm.storage_copies.TableSeriesMove`, `copy_time_index_rows`); Markets takes
no part in them.

## Weights An Application Publishes

`ApplicationWeights` (`msm_portfolios.contrib.signals`) is the signal for
weights an application receives rather than computes: chosen by a person, a
model or another system. The application calls `publish` whenever it has a
new set; the weights go to `SignalWeightsSeries`.

```python
import datetime as dt

from msm_portfolios.contrib.signals import ApplicationWeights, ApplicationWeightsConfig

signal_weights = ApplicationWeights.from_signal_configuration(
    ApplicationWeightsConfig(provider="my-provider", key="model-7"),
)
signal_weights.publish(
    {
        dt.datetime(2026, 11, 13, 21, tzinfo=dt.UTC): {"asset_a": 0.6, "asset_b": 0.4},
        dt.datetime(2026, 11, 20, 21, tzinfo=dt.UTC): {"asset_b": 0.5, "asset_c": 0.5},
    },
    description="Weights chosen by the model-7 committee.",
)
```

`publish` is `publish_signal_weights` for that signal: the first publication
creates its `SignalMetadata` row, described from the configuration when no
`description` is given.

The configuration names the stream and never the weights, so the signal uid
does not change when the weights do. `provider` is part of it because signal
metadata is one Markets registry: two providers that both chose `key="1"` get
different signal uids. The class path is ms-markets', so the uid does not
depend on where a provider's code lives.

| Rule | Why |
| --- | --- |
| A weight is keyed by the asset's `unique_identifier`, exactly as given. | A provider names its assets its own way; no FIGI translation. |
| An unknown asset identifier refuses the whole call (`LookupError`). | A typo must not become a missing position. |
| One observation is the whole set. An asset the previous observation held and this one leaves out is written at `0`; an empty observation closes every held asset. | Otherwise forward fill keeps the old weight and the portfolio never leaves the asset. |
| Several observations in one call are applied in time order. | A portfolio can start with a history. |
| Times must carry a timezone and are stored in UTC. | Naive times are refused. |
| An observation at or before the signal's last stored time is refused (`ValueError`) and nothing is written. | The nodes publish only rows newer than the last stored one, and a portfolio that already rebalanced on an observation is not recomputed, so a restatement would never reach it. |
| Weights are stored as given: no normalisation, negatives allowed; they must be finite numbers. | Whether weights sum to one, or may be short, is the provider's rule. |

The signal is no node: nothing computes it, it reads no price and values
nothing, and a rebalance reads it from Markets. Its weights stand until the next
observation (`maximum_forward_fill` is 36,500
days), and `get_asset_list()` is every asset it has published. When the
portfolio trades is the rebalance strategy's decision, from the latest
observation at or before each event. The signal offers no HTTP route of its
own: an application puts its own route, with its own authorisation, in front
of `publish`.

`FixedWeights` keeps weights in its configuration, with the time of its one
observation (`signal_time_index`, timezone-aware), so new weights or a new time
are a new signal. State a time after the portfolio's first observed price: a
rebalance sizes its shares with the last prices before its earliest moment, and
refuses without one. `ExternalWeights` stays the signal for weights in a CSV
artifact keyed by FIGI. Both are computed signals: each is its own node with the
producer's signal table as `output_table=`.

## Repair legacy midnight-indexed portfolio values

Portfolio values written by the former daily resampling path may carry a UTC
midnight `time_index` while `close_time` records the real exchange close. Do
not rewrite those indexed coordinates directly. Plan a portfolio-scoped tail
rollback against the persisted calendar first:

```bash
PYTHONPATH=src:. python \
  examples/msm_portfolios/portfolio_midnight_timestamp_repair.py \
  --portfolio-identifier <portfolio-identifier> \
  --start 2026-01-01T00:00:00Z \
  --end <latest-portfolio-value-timestamp>
```

The default is a read-only dry run. It checks `Portfolio.calendar_uid`, the
session closes computed from the stored calendar, the historical `close_time`,
destination conflicts, and whether `--end` reaches the latest stored value. Any
uncertainty is a blocking issue. Review the JSON plan, then apply exactly one
portfolio:

```bash
PYTHONPATH=src:. python \
  examples/msm_portfolios/portfolio_midnight_timestamp_repair.py \
  --portfolio-identifier <portfolio-identifier> \
  --start 2026-01-01T00:00:00Z \
  --end <latest-portfolio-value-timestamp> \
  --apply
```

Apply performs an inclusive `PortfoliosStorage` tail delete scoped by
`portfolio_identifier`; it does not finish the repair by itself. Pause any
scheduled writer before apply, and keep it paused while you immediately rerun
the portfolio workflow with the migrated configuration to replay that tail
from canonical valuation observations. The result compares the deleted count
with the dry-run count and exits nonzero if they differ. Run the dry plan again
after replay: it should contain no rollback. Process another portfolio only
after the previous portfolio has been replayed and verified.

## Portfolio Registry Tables

Portfolio registry tables are regular platform-managed MetaTables. They describe
portfolio identity and relationships; they do not store historical portfolio
values. Historical values, weights, and signal weights live in the published
series tables.

Portfolio identity is core reference data and lives under:

```text
src/msm/models/portfolios/
├── __init__.py
├── core.py       PortfolioTable
├── groups.py     PortfolioGroupTable, PortfolioGroupMembershipTable
└── signals.py    SignalMetadataTable
```

`PortfolioTable` is the canonical portfolio identity row. It is keyed by
`unique_identifier` and stores optional `published_index_uid` linkage to
`IndexTable`, an optional `signal_uid` linkage to `SignalMetadataTable`, and
`managed_by`, the principal that publishes to its series (see
[Managers](#managers)). `SignalMetadataTable` has `managed_by` too. The
`*_table_update_uid` columns are not filled by the engine nodes. A portfolio is not an asset. The
optional published index link is metadata for workflows that want to expose the
portfolio as an index-like observable; core portfolio weights, values, account
expansion, and virtual-fund allocation use `PortfolioTable.uid` /
`PortfolioTable.unique_identifier`.

Portfolio groups are core reference data too. `PortfolioGroupTable` stores
group identity and `PortfolioGroupMembershipTable` stores the many-to-many
relationship between groups and portfolios. There is no `portfolio_group_uid`
column on `PortfolioTable`; a portfolio can belong to several groups without
duplicating or changing the portfolio identity row.

Portfolio descriptive metadata remains in `msm_portfolios`:

```text
src/msm_portfolios/models/portfolios/
├── __init__.py
└── metadata.py   PortfolioMetadataTable
```

`PortfolioMetadataTable` is descriptive metadata keyed by portfolio
`unique_identifier`. It is intentionally not a foreign-key extension of
`PortfolioTable`; it is human-facing metadata that can be managed without
changing the portfolio identity row.

A rebalance strategy's calendar key is the `unique_identifier` of a stored core
`CalendarTable` row. A key that names no stored calendar is an error; there is
no fallback to a local calendar. Durable portfolio records must use
`PortfolioTable.calendar_uid`; this field is required and cannot be null.

## Table Relationships

Portfolio identity, required calendar linkage, and optional published-index linkage:

```text
+-----------------------------+        optional published index  +-----------------------------+
| PortfolioTable              |--------------------------------->| IndexTable                  |
|-----------------------------| published_index_uid             |-----------------------------|
| uid PK                      |                                  | uid PK                      |
| unique_identifier unique    |                                  | unique_identifier unique    |
| calendar_uid FK NOT NULL ---+----+                             | index_type                  |
| signal_uid FK nullable -----+-----------------------------+    +-----------------------------+
| managed_by                  |
| backtest_table_price_column_name|
+-----------------------------+
                                  |
                                  | required durable calendar relationship
                                  v
                         +-----------------------------+
                         | CalendarTable               |
                         |-----------------------------|
                         | uid PK                      |
                         | unique_identifier unique    |
                         | valid_from / valid_to       |
                         +-----------------------------+

                                  optional signal pointer
                                  v
                         +-----------------------------+
                         | SignalMetadataTable         |
                         |-----------------------------|
                         | uid PK                      |
                         | signal_uid unique           |
                         | signal_description          |
                         | managed_by                  |
                         +-----------------------------+
```

Portfolio metadata is a separate descriptive table:

```text
+-----------------------------+              same logical key              +-----------------------------+
| PortfolioTable              |------------------------------------------->| PortfolioMetadataTable      |
|-----------------------------| unique_identifier by convention           |-----------------------------|
| uid PK                      |              no database FK                | uid PK                      |
| unique_identifier unique    |                                           | unique_identifier unique    |
| registry/config fields      |                                           | description                 |
+-----------------------------+                                           +-----------------------------+
```

Portfolio groups are many-to-many classification metadata:

```text
+-----------------------------+        1..*        +-----------------------------------+
| PortfolioGroupTable         |------------------->| PortfolioGroupMembershipTable     |
|-----------------------------|                    |-----------------------------------|
| uid PK                      |                    | uid PK                            |
| unique_identifier unique    |                    | portfolio_group_uid FK cascade    |
| display_name                |                    | portfolio_uid FK cascade          |
| description                 |                    | unique(group, portfolio)          |
+-----------------------------+                    +------------------+----------------+
                                                                   |
                                                                   | *..1
                                                                   v
                                                        +-----------------------------+
                                                        | PortfolioTable              |
                                                        |-----------------------------|
                                                        | uid PK                      |
                                                        | unique_identifier unique    |
                                                        | calendar_uid FK NOT NULL    |
                                                        +-----------------------------+
```

Deleting a portfolio group removes only membership rows through cascade.
Deleting a portfolio removes only its membership rows through cascade. Neither
operation deletes the other side of the relationship.

Portfolio time-index-table output is separate from registry MetaTables. These storage
classes are registered through the same catalog bootstrap, after their FK target
MetaTables. The exceptions are the tables of `InterpolatedPrices` and of a computed
signal, which their producer declares and migrates:

```text
+-----------------------------+             writes             +--------------------------------------+
| PortfolioCalendarEvents     |------------------------------->| PortfolioCalendarEventsStorage       |
| PortfolioRebalance          |------------------------------->| PortfolioRebalanceStateStorage       |
| PortfolioEngine             |------------------------------->| PortfolioEventLedgerStorage          |
| PortfolioWeights            |------------------------------->| PortfolioWeightsStorage              |
| SignalWeights               |------------------------------->| producer's SignalWeightsTS           |
|                             |        and publishes to        | Markets' SignalWeightsStorage        |
| PortfolioValues             |------------------------------->| PortfoliosStorage                    |
| PortfolioAnalytics         |------------------------------->| PortfolioAnalyticsStorage           |
| External price updaters     |------------------------------->| ExternalPricesStorage                |
| InterpolatedPrices          |------------------------------->| producer's InterpolatedPricesTS      |
+-----------------------------+                                +--------------------------------------+
          engine node                                                         PlatformTimeIndexMetaTable

+-----------------------------+        required parent          +--------------------------------------+
| SignalMetadataTable         |<-------------------------------| SignalWeightsStorage                 |
|-----------------------------| signal_uid FK                  |--------------------------------------|
| uid PK                      |                                | time_index                           |
| signal_uid unique           |                                | signal_uid                           |
| signal_description          |                                | asset_identifier                     |
+-----------------------------+                                +--------------------------------------+
```

`PortfolioWeights` and `PortfolioValues` write through the series operations
([Published Series](#published-series)). The other nodes are `TimeIndexTableUpdater`s
bound to their table; a computed signal (`SignalWeights`) also publishes the rows it
writes.

`SignalMetadataTable.signal_description` is descriptive text for humans. Store
plain text or Markdown, not HTML tags; rendering belongs to the consuming UI.
`PortfolioTable.signal_uid` is nullable because portfolio rows can be registered
before a signal workflow runs. Once a portfolio run (`run_portfolios`, or
`PortfolioValues.run()`) completes, the portfolio row should store the same
`signal_uid` that identifies the signal metadata and signal-weight rows. API
reads for portfolio signal weights must use this pointer; they must not infer a
signal by scanning the shared `SignalWeightsStorage` table.

`PortfoliosStorage.portfolio_identifier`,
`PortfolioRebalanceStateStorage.portfolio_identifier`, and
`PortfolioWeightsStorage.portfolio_identifier` reference
`PortfolioTable.unique_identifier`; portfolio value and weight rows must be
written for a real portfolio identity. Rebalance state and portfolio weights
also reference `AssetTable.unique_identifier`, so neither can point to unknown
assets. `PortfolioCalendarEventsStorage.calendar_identifier` references
`CalendarTable.unique_identifier`. `PortfolioValues` resolves the portfolio identifier
from the attached `PortfolioTable` row or from the explicit runtime identifier
before normalizing rows.

`PortfolioRebalanceStateStorage.time_index` is the strategy-selected observed
event timestamp, including partial or pending events.
`PortfolioWeightsStorage.time_index` is the time of a ledger event that changed a
position: a recorded fill, or a lifecycle event that changes a position.
`PortfoliosStorage.time_index` is a ledger time: a fill, a lifecycle event or a
valuation observation. They do not need to be equal: weekly execution can feed
daily valuation. Optional
`PortfolioAnalyticsStorage.time_index` is the actual source observation chosen
for an analytical period; `period_start` and `period_end` carry bucket
boundaries without relabelling the source event.

Portfolio construction depends on a real valuation source, but portfolio logic
does not own valuation ingestion. Example workflows publish normalized OHLCV
bars to `ExternalPricesStorage` only so the example is self-contained.
Production users can point portfolio configurations at any registered
compatible valuation storage table, including one produced by another library,
vendor connector, model valuation process, or project TimeIndexTableUpdater.

## Valuation Source Resolution

Portfolio valuation inputs are not stored on `PortfolioTable`. They are provided
by the portfolio build configuration and consumed through TimeIndexTableUpdater dependencies.

`InterpolatedPrices` computes its bars from the stored calendar each asset is
linked to with `AssetCalendar`. An asset in its scope with no link fails the
whole run, and the error names it; there is no default calendar. An
`ImmediateSignal` or `CalendarEventSignal` must use the calendar of
`Portfolio.calendar_uid`, so a portfolio has one calendar.

A valuation source must stamp each row at its time of observation: a price bar
at its end, a daily bar at its session close. A bar stamped at its open is not
handled and gives the portfolio a price from the future. See
[`time_index` Is The Time Of Observation](../../msm/assets/asset_indexed_updaters.md#time_index-is-the-time-of-observation).

The current portfolio path keeps execution and valuation dependencies explicit:

```text
SignalWeights --------------------------+
strategy-declared observations ---------+--> PortfolioRebalance
  bars, volume, liquidity, fills, events       | writes/restarts from
                                              v
                                  PortfolioRebalanceStateStorage
                                              |
                                              v
ValuationSource --------------------> PortfolioEngine
  bars, fair value, NAV                       | event ledger
                                              v
                              PortfolioWeights, PortfolioValues
                                              |
                                              v
                              published weights and values
```

`PortfolioBuildConfiguration.valuation_source_instance` receives the valuation
source that portfolio construction consumes. The valuation source may be an
`InterpolatedPrices` instance, another TimeIndexTableUpdater, or an `TimeIndexTableRef` pointing at
compatible registered storage. The valuation source must expose rows keyed by
`(time_index, asset_identifier)` and include the configured numeric
`valuation_column`, for example `close`, `fair_value`, `nav`, or `mark_price`.
Execution observations are strategy inputs, not portfolio valuation inputs.
`ImmediateSignal` and `CalendarEventSignal` declare no execution bars: each asset
trades at its next observed price in the valuation source, which
`PortfolioRebalance` reads. Their only declared input is the calendar events.
`TimeWeighted` declares price bars, `VolumeParticipation` declares price and
volume bars, `TrailingAverageDailyVolumeParticipation` declares completed daily
liquidity plus observable intraday execution bars, and `LiquidityConstrained`
declares price plus available liquidity. Each uses actual observations from
its declared source; historical daily VWAP is capacity input only.

This producer boundary is intentional. Price collection, valuation modeling,
normalization, vendor mapping, and connector-specific scheduling are separate
concerns from portfolio construction. Portfolio extensions should focus on
universe selection, signals, rebalancing, execution assumptions, and portfolio
output storage. They should consume a registered valuation storage contract
instead of importing or constructing the producer that wrote it.

If persistent interpolation is needed, `InterpolatedPrices` is built before the
portfolio and then passed into `PortfolioBuildConfiguration` like any other
dependency. A price source is an updater instance or a table name (ADR 0066):
`InterpolatedPricesConfig.source_price_instance` is the source price
`TimeIndexTableUpdater` when the graph writes the bars, or a reference to another
owner's registered table by its physical name,
`TimeIndexTableRef.from_physical_identity(schema="public", table_name=...)`. The
name is the same in every Environment, and the table's UID is not.
`InterpolatedPrices` validates the registered source cadence, exposes the
resolved source from `dependencies()`, and writes only the table of its own
configuration, which it takes as `output_table=`.

Timestamp-valued bar payloads such as `open_time`, `first_trade_time`, and
`last_trade_time` remain timezone-aware datetimes throughout interpolation and
are normalized to `datetime64[ns, UTC]` before publication. They are never
round-tripped through unit-ambiguous integers. This matters with pandas 3,
where parsed datetimes commonly retain microsecond resolution and an integer
cast therefore represents microseconds rather than nanoseconds.

Upgrading the library does not rewrite previously published interpolated rows.
If inspection finds corrupt timestamp payloads, install the corrected package
first, determine the earliest affected observation per asset, apply an
inclusive `asset_identifier`-scoped tail delete through
`TimeIndexMetaTable.delete_after_date(...)`, and immediately replay the
interpolation updater and affected downstream graph. Do not update persisted
time coordinates in place.

### The Table Of An Interpolation Configuration

The interpolation policy is storage identity, not row metadata. Rows keep the normal
price-bar grain `(time_index, asset_identifier)` and repeat no policy value, so one
table holds one configuration, and another configuration is another table. Four values
key the table:

- the source's physical table name: `__table__.name` of its class in a migration,
  `physical_table_name` of its registered table at run time. Its UID is not part of
  the key, because it differs in each Environment;
- the source's cadence;
- the upsample frequency, the source's cadence when there is none;
- the interpolation rule.

An intraday source upsampled to a longer frequency, minute bars to 15-minute bars for
example, gives one bar per target interval of each session of the asset's calendar. The
intervals start at the session's open, and the last one ends at its close and can be
shorter. A source bar belongs to the interval its close falls in. The bar is stamped at
the interval's end, with `open_time` its start: the first open, the last close, the
highest high and lowest low, the summed volume and trade count, and the VWAP weighted by
volume. It is `interpolated` only when every source bar in it was filled forward. Daily
sources are not upsampled.

`interpolated_prices_instance_key` computes the key, for the migration and for the
updater alike. Cadences are read stripped and lower-case. The table belongs to the
application that interpolates: it declares the table on its own base and migrates it
with its own provider.

```python
# my_app/tables.py
from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

from metatables import sqlalchemy_naming_convention
from msm_portfolios.time_index.prices.storage import (
    InterpolatedPricesInstance,
    interpolated_prices_instance_key,
)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=sqlalchemy_naming_convention())


class MyInterpolatedPrices(InterpolatedPricesInstance, Base):
    __instance_key__ = interpolated_prices_instance_key(
        source_table_name="my_app__bars_1d",  # MyBars.__table__.name
        source_cadence="1d",
        upsample_frequency_id="1d",
        intraday_bar_interpolation_rule="ffill",
    )
    __metatable_namespace__ = "my-app"
    __markets_storage_app__ = "my_app"
    __cadence__ = "1d"  # the upsample frequency


# One class per configuration; a dictionary is fine for looking them up.
INTERPOLATED_PRICES_BY_PROFILE = {("1d", "ffill"): MyInterpolatedPrices}
```

The table is `<storage_app>__interpolatedpricests__<key>`, identified as
`<namespace>.InterpolatedPricesTS.<key>` outside Markets' namespace. MetaTables puts
`t_` before a key that starts with a digit and shortens a name longer than 63
characters, so read the name from `MyInterpolatedPrices.__table__.name`. One committed
revision creates it in every Environment.

`InterpolatedPrices(..., output_table=MyInterpolatedPrices)` writes there. It computes
the key from its own configuration and the registered source, and refuses a class of
another contract, key or cadence, and a table registered with another cadence. The
class is a `class` statement at the top level of a module of the application's
repository, so a node Job run in another process imports it by its address
(`my_app.tables:MyInterpolatedPrices`), and the application's migration provider lists
it as one of its `metatable_models`. After
correcting a class, run its provider's `metatables migrations upgrade`, which registers
the class's cadence. Its update identity does not include the table.

A change of any of the four values needs a new table: declare its class, commit its revision,
and run interpolation to fill it. A first run starts at the updater's `offset_start`,
2017-07-20 by default: give an earlier one before that run when the source holds older
bars. The key holds no data source or schema, so two sources with one table name in
different ones, interpolated by one app with one configuration, would share a table.

The equal-weight example does this in
`examples/msm_portfolios/portfolio_equal_weights_config.py`, with its provider and
committed revision in `examples/msm_portfolios/portfolio_equal_weights_migrations/`.
After Markets' own migrations, from the repository root:

```bash
metatables --local migrations upgrade --provider examples.msm_portfolios.portfolio_equal_weights_migrations:migration head
python examples/msm_portfolios/portfolio_equal_weights_run.py
```

Both write only to the local runtime; see
[Namespaces and sandboxes](../../../concepts.md#namespaces-and-sandboxes). Runtime
portfolio code uses the registered table; it never creates or migrates one.

`PortfolioBuildConfiguration.valuation_column` chooses which numeric column from
the explicit valuation source the rebalance sizes with and the ledger values with.
It is a string, not an OHLC enum. Bar-based workflows can use
`valuation_column="close"`, while model or vendor workflows can use fields such as
`fair_value`, `nav`, or `settlement_price`. The ledger values each held asset at its
last observation at or before each ledger time and never creates a timestamp.
Execution-side event selection and capacity are owned by the configured rebalance
strategy.

For a custom valuation source, register or migrate the source storage outside
portfolio core, then refer to it by its physical name with
`TimeIndexTableRef.from_physical_identity(schema="public", table_name=...)`. The
source table must keep its real
value column name; it should not be reshaped to `close` just to satisfy
portfolio core. See
`examples/msm_portfolios/portfolio_custom_valuation_column_example.py` for the
`fair_value` configuration path.
The values' start is always the latest `PortfoliosStorage` timestamp for the
resolved `PortfolioTable.unique_identifier`, stored as
`PortfoliosStorage.portfolio_identifier`, and the weights' the latest
`PortfolioWeightsStorage` timestamp. Neither is derived from signal progress,
valuation-source progress, or the table-wide maximum of a shared table.

`PortfolioEngine` replays the portfolio's ledger from its
`initial_state_time_index`: it reads the fills `PortfolioRebalance` recorded, the
valuation source's rows of the assets those fills trade, the FX source and the
lifecycle inputs, books the events, and writes only the events the ledger does not
hold yet. An exact replay writes nothing; a recorded event whose source changed is
refused. `PortfolioWeights` and `PortfolioValues` then read the ledger from their
last published time on, so a rerun before new source data arrives publishes
nothing.

In code, the important wiring is:

```python
source_bars_node = ExampleDailyBars(asset_identifiers=["asset-btc", "asset-eth"])

price_source = InterpolatedPrices(
    interpolation_config=InterpolatedPricesConfig(
        asset_list=["asset-btc", "asset-eth"],
        intraday_bar_interpolation_rule="ffill",
        source_price_instance=source_bars_node,
        upsample_frequency_id="1d",
    ),
    # Keyed by the source of these bars: see portfolio_equal_weights_config.py.
    output_table=EqualWeightInterpolatedPrices,
)

# The signal's own table: see portfolio_equal_weights_config.py.
signal_weights = FixedWeights.from_signal_configuration(
    ..., output_table=EqualWeightSignalWeights
)
calendar_events = PortfolioCalendarEvents(
    config=PortfolioCalendarEventsConfiguration(
        calendar_identifier="CRYPTO_24_7",
    )
)

portfolio_configuration = PortfolioConfiguration(
    portfolio_build_configuration=PortfolioBuildConfiguration(
        valuation_source_instance=price_source,
        valuation_column="close",
        valuation_asset_identifier="USD",
        backtesting_weights_configuration=BacktestingWeightsConfig(
            signal_weights_instance=signal_weights,
            rebalance_strategy_instance=CalendarEventSignal(
                calendar_events_instance=calendar_events,
                calendar_identifier="CRYPTO_24_7",
                rebalance_event="market_close",
                execution_cost_model_instances=(
                    ProportionalExecutionCostModel(rate=0.00018),
                ),
            ),
        ),
        accounting_configuration=PortfolioAccountingConfiguration(
            initial_nav=1_000_000.0,
            initial_state_time_index="2026-05-22T00:00:00Z",
            position_valuation_model_instance=MarketPriceValuationModel(),
        ),
    ),
    portfolio_markets_configuration=PortfolioMarketsConfig(...),
)

# One joined MetaTables run: the source bars, the interpolated prices, the calendar
# events and the signal once, then the rebalance and the ledger; then weights and values.
run = recipes.run_portfolio(portfolio_configuration, portfolio_resolver=resolver)
```

For a user-owned fair-value source, the same portfolio configuration refers to the
source table by its physical name and keeps the valuation column explicit. A source
given as a `TimeIndexTableRef` counts as adjusted
([Price level and asset events](#price-level-and-asset-events)):

```python
valuation_source = TimeIndexTableRef.from_physical_identity(
    schema="public", table_name="my_provider__fairvaluests"
)

portfolio_configuration = PortfolioConfiguration(
    portfolio_build_configuration=PortfolioBuildConfiguration(
        valuation_source_instance=valuation_source,
        valuation_column="fair_value",
        valuation_asset_identifier="USD",
        backtesting_weights_configuration=BacktestingWeightsConfig(...),
        accounting_configuration=PortfolioAccountingConfiguration(...),
    ),
    portfolio_markets_configuration=PortfolioMarketsConfig(...),
)
```

`PortfolioRebalance.dependencies()` is a computed signal (`signal_weights`), the
valuation source (and FX source) the strategy trades at, unless it has bars of its own,
and the typed sources the strategy declares. It reads the signal and never runs it: a
computed signal from its own table, a published one from Markets. It
validates those observations against the strategy's required grain and fields and
persists the resulting state. `PortfolioEngine.dependencies()` is the rebalance
state, the valuation source, the FX source and the inputs the valuation and
lifecycle models declare. `PortfolioWeights` and `PortfolioValues` project the
ledger after the run ([Running portfolios](#running-portfolios)). Valuation sources may contain
extra assets; each held asset is valued at its latest observation at or before the
ledger time, however old. Past `MarketPriceValuationModel.maximum_staleness` the
observation is marked stale, never refused: the portfolio value row has
`valuation_stale` set. Only a held asset with no observation at all raises.
`fail_on_missing_values` (default `False`) refuses a stale observation instead. The
portfolio's value is its cash plus each position at its price, so weights drift with
prices between rebalances (ADR 0059).

Use the valuation model's `maximum_staleness` for source freshness and
`PortfolioAnalytics` for daily, weekly, monthly, or other reporting frequency
conversion.

Portfolio output progress is the portfolio's own series: `bounds` and `last`
of `PortfolioValuesSeries` and `PortfolioWeightsSeries` under its
`portfolio_identifier`. A later row for another portfolio in the shared storage
table does not move this portfolio's start date; a portfolio with no rows is a
fresh portfolio.

Signal output progress is scoped by `signal_uid` because `SignalWeightsStorage`
is keyed by `(time_index, signal_uid, asset_identifier)`. `signal_uid` is a
required reference to `SignalMetadataTable.signal_uid`, and `asset_identifier`
is a required reference to `AssetTable.unique_identifier`, so signal metadata
and assets must exist before signal-weight rows are published. Contributed
signal nodes must read progress under their own `signal_uid`; a later row from
another signal in the shared table must not shorten this signal's source-data
window.

## Account Target-Position Exposure To Portfolios

Account allocation registry rows remain core `msm` account concepts:
`AccountAllocationModelTable`, `AccountTargetAllocationTable`, and
`PositionSetTable`. The timestamped target exposure rows that can reference a
constructed portfolio are also core account allocation storage. They live in
`msm.time_index.accounts.storage.TargetPositionsStorage`; portfolio workflows may read or
expand them, but they do not own the table.

```text
+-----------------------------+       position_set_uid       +-----------------------------+
| PositionSetTable            |<-----------------------------| TargetPositionsStorage      |
| owner: msm                  |                              | owner: msm                  |
|-----------------------------|                              |-----------------------------|
| uid PK                      |                              | time_index                  |
| account_target_allocation_uid|                              | target_type                 |
| position_set_time UTC       |                              | target_uid                  |
+-----------------------------+                              | asset_uid nullable FK       |
                                                               | portfolio_uid nullable FK   |
                                                               | exposure columns            |
                                                               +-------------+---------------+
                                                                             |
                                                                             | portfolio_uid
                                                                             v
                                                               +-----------------------------+
                                                               | PortfolioTable              |
                                                               | owner: msm                  |
                                                               | uid PK                      |
                                                               | unique_identifier unique    |
                                                               +-----------------------------+
```

A target row has exactly one target:

```text
target_type = asset
  target_uid = asset_uid
  asset_uid -> AssetTable.uid

target_type = portfolio
  target_uid = portfolio_uid
  portfolio_uid -> PortfolioTable.uid
```

Portfolio target rows are mandate exposure, not custody holdings and not
portfolio indices. They are expanded into asset-level exposure only when a
downstream workflow explicitly calls the portfolio expansion service and
provides a resolver for current portfolio weights.

### Retirement Keeps Account History

Target rows and virtual funds reference `PortfolioTable` with `RESTRICT`, so an
account's record of what it targeted, and of how its holdings were attributed,
outlives any change to the portfolio. A portfolio that should no longer be used
is retired: `PortfolioTable.retired_at` holds the UTC time from which it is
retired, an exclusive end, and is null while it is live
([ADR 0049](../../../ADR/0049-portfolio-lifecycle-and-account-history.md)).

- `msm.services.portfolio_lifecycle.retire_portfolio_record(context, uid=...)`
  sets it and is refused while any account's current target names the
  portfolio; `list_portfolio_account_targets_response` (in
  `msm.services.target_positions`) lists those accounts.
  `reinstate_portfolio_record` clears it.
- While retired, no target snapshot may name the portfolio, whatever its date;
  the API write and the SDK `TargetPositions` updater both refuse it. Applying a
  virtual-fund allocation at or after `retired_at` is refused.
- `PortfolioValues`, `PortfolioWeights`, `PortfolioRebalance` and
  `PortfolioEngine` clamp their update window to the last instant
  before `retired_at` and drop any row dated at or after it
  (`msm_portfolios.retirement`). A run after the portfolio has caught up reads
  only the empty window up to the boundary; `PortfolioEngine` replays up to it.
  `publish` on `PortfolioWeightsSeries` and `PortfolioValuesSeries` refuses
  rows at or after it. The storage tables do not enforce the boundary, so a
  direct table write bypasses it.
- A portfolio is deleted only when nothing references it. The delete removes
  its rows in its seven datasets with the row, in one transaction. It is
  refused while account history references it, when the caller does not manage
  it, and when the database refuses it because an application's own table
  still holds rows of it
  ([Delete Portfolio](../../../fast_api/v1/portfolio.md#delete-portfolio)).
  Only the Markets API's portfolio routes delete a portfolio; `Portfolio.delete`
  raises `MarketsOperationUnsupported` under both backends.
  `MarketsClient.delete_portfolio` and `bulk_delete_portfolios` call those routes.
- An account delete can take the portfolios only that account used, in the same
  transaction: `msm_portfolios.services.delete_account_with_portfolios` and
  `bulk_delete_accounts_with_portfolios`, which the account routes run with
  `delete_portfolios`
  ([ADR 0050](../../../ADR/0050-account-deletion.md) decision 9).

## Portfolio Construction And Account Virtual-Fund Allocation Boundary

Portfolio construction produces portfolio artifacts. It does not own
virtual-fund identity, and it does not write virtual-fund allocation rows.
Virtual funds are account-owned allocation views that target a portfolio after
that portfolio exists. Their canonical docs live in core
[`msm` account virtual funds](../../msm/accounts/virtual_funds.md).

```text
Portfolio construction produces portfolio artifacts.
It does not own virtual-fund identity and it does not connect directly to
virtual-fund allocation rows.

+---------------------+      +-----------------------------+
| SignalWeights       |----->| PortfolioRebalance          |<----- strategy-declared
+---------------------+      | generic strategy runner     |      observed sources
                             +--------------+--------------+
                                            |
                                            v
                             +-----------------------------+
                             | RebalanceStateStorage       |
                             +--------------+--------------+
                                            |
                                            v
+---------------------+      +-----------------------------+
| ValuationSource     |----->| PortfolioEngine             |
+---------------------+      | event ledger                |
                             +--------------+--------------+
                                            |
                                            v
                             +-----------------------------+
                             | PortfolioWeights and        |
                             | PortfolioValues projections |
                             +--------------+--------------+
                                            |
                                            v
        +---------------------------------------------------------+
        | PortfolioTable                                          |
        | - portfolio identity                                    |
        | - signal_uid -> SignalMetadataTable.signal_uid          |
        | - managed_by                                            |
        | - optional published_index_uid -> IndexTable.uid        |
        +---------------------------------------------------------+
```

`SignalWeights`, `PortfolioWeights` and `PortfolioValues` publish their rows
to `SignalWeightsSeries`, `PortfolioWeightsSeries` and `PortfolioValuesSeries`.
`PortfolioValues.run()` records the portfolio's signal on its `PortfolioTable` row
after the values are published, so callers do not re-upsert the portfolio row after
execution.

Virtual-fund allocation is a separate relationship over account holdings and a
target portfolio:

```text
+---------------------+        target_portfolio_uid        +---------------------+
| PortfolioTable      |<-----------------------------------| VirtualFundTable    |
| portfolio identity  |                                    | allocation identity |
+---------------------+                                    | account_uid         |
                                                           +----------+----------+
                                                                      |
                                                                      | account_uid
                                                                      v
+---------------------+        account_uid                +---------------------+
| AccountTable        |<-----------------------------------| AccountHoldingsSet |
| custody account     |                                    | source snapshot    |
+---------------------+                                    +----------+----------+
                                                                      |
                                                                      | source_account_holdings_set_uid
                                                                      v
                                                           +-----------------------------+
                                                           | VirtualFundHoldingsSetTable |
                                                           | allocation set identity     |
                                                           +-------------+---------------+
                                                                         |
                                                                         v
                                                           +-----------------------------+
                                                           | VirtualFundHoldingsStorage  |
                                                           | allocated_quantity          |
                                                           | direction                   |
                                                           | asset_identifier -> Asset   |
                                                           +-----------------------------+
```

The boundary is intentional:

- `PortfolioTable` identifies the portfolio and points at portfolio output
  storage.
- `VirtualFundTable` is core `msm` account-allocation state that binds an
  account to a target portfolio.
- `AccountHoldingsSetTable` is the source account snapshot.
- `VirtualFundHoldingsSetTable` records one allocation view from one source
  holdings set.
- `VirtualFundHoldingsStorage` stores allocated exposure rows, not custody.

Virtual funds are not assets. They should not appear as synthetic rows in
`AccountHoldingsStorage`; account-level virtual-fund exposure is reconstructed
from `VirtualFundTable`, `VirtualFundHoldingsSetTable`, and
`VirtualFundHoldingsStorage`.

Storage dimensions use explicit names instead of reusing bare
`unique_identifier`: `asset_identifier` for asset-keyed rows,
`portfolio_identifier` for rebalance state, portfolio value rows, and portfolio
weight rows. The `portfolio_identifier` value is
`PortfolioTable.unique_identifier` and is enforced by storage foreign keys.
Rebalance state and portfolio weights also enforce `asset_identifier` against
`AssetTable.unique_identifier`. Portfolio identity does not require a linked
`IndexTable` row.

See `examples/msm_portfolios/portfolio_equal_weights_migrations/` for the example's
own migrations and
`examples/msm_portfolios/portfolio_equal_weights_run.py` for the normal
portfolio run. The reusable implementation lives in
`examples/msm_portfolios/portfolio_equal_weights_example.py`; it reuses the
shared crypto `Asset` example rows, creates or reuses a `CRYPTO_24_7` calendar
from `pandas_market_calendars`, publishes example OHLCV bars to
`ExternalPricesStorage`, interpolates those prices, runs
`PortfolioCalendarEvents`, `SignalWeights`, `PortfolioRebalance`,
`PortfolioEngine`, `PortfolioWeights` and `PortfolioValues`, and upserts the
`Portfolio` row with `calendar_uid` and its signal.
The example narrates each setup, source-price
publication, and portfolio step so terminal output explains what was created.
It does not create virtual funds or virtual-fund allocation rows; those require
an explicit account funding policy and belong in the core account
virtual-funds workflow.

## Extension Notes

Add new portfolio construction configuration in `msm_portfolios.configuration`.
Add reusable updaters under `msm_portfolios.time_index` or
`msm_portfolios.contrib`. Add rebalance logic under
`msm_portfolios.rebalance_strategy`. Add portfolio identity persistence through
core `msm.models`, `msm.repositories`, `msm.services`, and `msm.api`. Add
portfolio metadata persistence through `msm_portfolios.models` and
`msm_portfolios.api`.

## Related Concepts

- [Assets](../../msm/assets/index.md)
- [Virtual Funds](../../msm/accounts/virtual_funds.md)
- [Execution](../../msm/execution/index.md)
- [Pricing](../../msm_pricing/index.md)
