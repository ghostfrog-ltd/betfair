# STRATEGIES.md

## Shadow Strategy System

Exchange Radar will evaluate multiple strategies in shadow mode before any strategy is allowed near live execution.

The system flow is:

```text
market snapshots
  -> strategy shadowing
  -> paper trades
  -> settlement/results
  -> fitness scoring
  -> future execution candidates
  -> live gate, if approved later
```

## Initial Strategy Families

- Steam follow: back runners whose price shortens quickly under liquidity/spread constraints.
- Drift follow: lay runners whose price lengthens quickly under liquidity/spread constraints.
- Volume confirmation: trade only when price movement is confirmed by volume.
- Late money: focus on movement near race start.
- Mean reversion: fade extreme late moves if they overextend and liquidity is healthy.

## Implemented V1 Strategies

- `steam_follow:v1`: backs `STEAM` signals.
- `steam_follow_mid_window:v1`: backs `STEAM` signals only 15-30 minutes before race start.
- `steam_follow_mid_odds_6_10:v1`: backs `STEAM` signals only 15-30 minutes before race start when entry odds are 6.0-9.99.
- `drift_lay:v1`: lays `DRIFT` signals only if the lay liability fits one slot.
- `volume_confirmed_momentum:v1`: trades `VOLUME_SPIKE` signals only when price movement confirms direction.
- `volume_spike_back_baseline:v1`: naive baseline that backs every `VOLUME_SPIKE`; useful as a dumb benchmark, not a trusted edge.

All decisions are persisted to `shadow_decisions`. These are simulated strategy opinions, not live bets.

## Historical Replay

Imported BASIC historical data can be replayed with:

```bash
.venv/bin/python main.py replay-historical --max-signals 50000
```

The replay uses `last_traded_price` when historical best-back/lay ladders are
not present and intentionally bypasses the live liquidity floor because BASIC
data does not include the same liquidity fields as live market books. This
makes replay useful for price-movement strategy triage, but not sufficient for
volume-spike validation. Advanced historical data is still needed for serious
volume/liquidity strategy work.

Replay summaries now include strategy-by-month, strategy-by-odds-band,
strategy-by-time-band, meeting, inferred race type, inferred market type,
runner count, liquidity/volume band, and average closing-line value.
Historical CLV is reported as favorable implied-probability movement from entry
to the final available pre-start price. Positive CLV means the market moved in
the simulated decision's favor before the off; negative CLV means the entry
price degraded.

Live settled shadow evidence can be compared with:

```bash
.venv/bin/python main.py compare-live-strategies
```

By default this compares `steam_follow_mid_odds_6_10:v1` against the broader
`steam_follow:v1` baseline from the narrow strategy's first live settled
decision onward. The report reads persisted `shadow_decisions` only and does
not create paper trades, send Slack inspection alerts, or alter fitness gates.

Diagnostic pockets can be anti-overfit checked with:

```bash
.venv/bin/python main.py validate-pocket
```

The default validation checks the `steam_follow_mid_odds_6_10:v1` 2,000-9,999
liquidity/volume pocket for sample-size, profit concentration, temporal
stability, top market/runner contributors, and comparison controls. Passing or
failing this report is evidence only; it is not strategy approval.

## Settlement

The paper-trading pipeline checks read-only Betfair market books for markets
that have started and still have open simulated records.

- Closed markets settle local `paper_trades` and `shadow_decisions`.
- `BACK` wins profit `stake * (entry_price - 1)` and losses lose stake.
- `LAY` wins earn stake and losses lose liability, `stake * (entry_price - 1)`.
- Removed runners are treated as void in the first implementation.
- Open or unavailable markets remain unsettled until a later pass.

## Fitness Inputs

Fitness should consider:

- sample size;
- simulated P/L;
- return on exposure;
- hit rate;
- max drawdown;
- closing-line value;
- average time in market;
- exposure usage;
- rule stability across days and meetings.

The current V1 scorer persists rows to `strategy_fitness_scores` using settled
shadow decisions. Closing-line value is stored as `0.0` with an explicit score
component note until live collection captures a reliable closing-price baseline.
Historical replay has a separate CLV diagnostic using imported pre-start prices.

## Promotion Rule

No strategy can be promoted from shadow mode unless it has a meaningful sample size and a positive risk-adjusted fitness score. Promotion to “execution candidate” is still not permission for live betting. Live betting requires the separate live-execution decision gate in `CONSTRAINTS.md`.
