# SKILL.md

## Verified Capability Playbooks

Agents should follow these workflows when implementing Exchange Radar features.

## Skill Format

Each new skill should include:

- Goal
- Inputs
- Deterministic logic
- Safety checks
- Audit and logging requirements
- Verification steps

## Skill: Read-Only Betfair Market Collection

Goal:
- Fetch upcoming horse racing markets and market books without modifying Betfair account state.

Inputs:
- Betfair app key and session credentials from environment variables.
- Sport, market type, time window, and liquidity filters.

Deterministic Logic:
1. Validate required credentials are present without printing them.
2. Request market catalogue for configured horse racing events.
3. Filter by start time, market type, status, and configured market count limits.
4. Request market book data for selected market IDs.
5. Normalize market, runner, price, spread, and volume fields.
6. Persist markets, runners, and odds snapshots.

Safety Checks:
- Only read-only Betfair endpoints are allowed.
- No order, account mutation, or funds endpoint may be called.
- Failed persistence must halt the collection tick.

Audit and Logging:
- Store scan timestamp, market IDs, runner IDs, snapshot count, API status, and error summaries.
- Do not log credentials or full session tokens.

Verification:
- Unit tests should cover normalization, missing prices, empty books, and duplicate snapshots.
- A manual dry run should show stored snapshots before any detector is enabled.

## Skill: Movement Detection

Goal:
- Detect steam, drift, volume spikes, and implied-probability movement from persisted snapshots.

Inputs:
- At least two snapshots for the same market runner.
- Configured odds range, time-to-start window, liquidity floor, spread ceiling, and movement thresholds.

Deterministic Logic:
1. Load recent snapshots for eligible runners.
2. Reject runners without enough snapshots.
3. Calculate best available price movement and implied probability movement.
4. Calculate volume delta and spread.
5. Apply filters before scoring.
6. Emit a structured signal candidate with rule flags.

Safety Checks:
- The detector must not send alerts directly; it returns candidates to the alert workflow.
- Movement must never be described as guaranteed predictive value.

Audit and Logging:
- Persist rule inputs, pass/fail flags, price_from, price_to, probability_from, probability_to, volume delta, and signal strength.

Verification:
- Tests should cover shortening, drifting, unchanged prices, bad spreads, low liquidity, and insufficient snapshots.

## Skill: Slack Inspection Alert Creation

Goal:
- Send a Slack alert that prompts human inspection and creates a paper-trade candidate.

Inputs:
- A validated signal candidate from the movement detector.
- Slack bot token and channel IDs from environment variables.

Deterministic Logic:
1. Validate the candidate passed all required detector filters.
2. Build alert copy using factual fields only.
3. Persist the alert before attempting external notification.
4. Send Slack notification if enabled.
5. Record send status and error summary.

Safety Checks:
- Alert text must say "inspect" or equivalent, never "bet".
- Alerting failure must not erase the persisted signal.
- Slack credentials must not be printed or persisted.

Audit and Logging:
- Store alert type, message, rule flags, signal strength, prices, probabilities, and notification status.

Verification:
- Tests should assert alert wording, persistence-before-send behavior, and disabled Slack mode.

## Skill: Paper Trade Lifecycle

Goal:
- Track simulated outcomes for every alert using fake stakes.

Inputs:
- Persisted alert.
- Fake stake configuration.
- Entry price and later exit or settlement data.

Deterministic Logic:
1. Create a paper trade from the alert with explicit `is_simulated = true`.
2. Store side, fake stake, entry price, and creation time.
3. Update exit price and result when settlement or evaluation data is available.
4. Calculate simulated profit/loss from deterministic formulas.

Safety Checks:
- Paper trades must never call Betfair order endpoints.
- UI labels and exports must identify paper results as simulated.

Audit and Logging:
- Store entry, exit, outcome, simulated profit/loss, and rule version.

Verification:
- Tests should cover win, loss, void, missing result, and price edge cases.

## Skill: Shadow Strategy Evaluation

Goal:
- Run multiple strategies against the same market data without placing real bets.

Inputs:
- Recent market snapshots.
- Strategy definitions and versions.
- Risk envelope settings.

Deterministic Logic:
1. Load eligible market/runner snapshot windows.
2. Run every enabled strategy in shadow mode.
3. Validate each proposed action against the risk envelope.
4. Persist each simulated decision with strategy name, version, side, entry price, exposure, and rule flags.
5. Create paper trades only for decisions that pass simulation gates.

Safety Checks:
- Shadow strategies must never call live betting endpoints.
- Strategy output must say `simulated` unless a future live phase is explicitly approved.
- `LAY` decisions must use liability, not stake, for exposure checks.

Audit and Logging:
- Store strategy name, version, decision inputs, rule flags, proposed side, proposed exposure, and decision timestamp.

Verification:
- Tests should compare at least two strategies on the same snapshot fixture and assert deterministic decisions.

## Skill: Strategy Fitness Gate

Goal:
- Score shadow strategies and select which, if any, are eligible for future execution consideration.

Inputs:
- Paper-trade results.
- Strategy decision logs.
- Risk metrics.

Deterministic Logic:
1. Require a minimum sample size before scoring a strategy as eligible.
2. Calculate simulated P/L, drawdown, hit rate, average return, closing-line value, and exposure usage.
3. Penalize strategies with high drawdown, low sample size, or unstable results.
4. Persist a fitness score and promotion status.
5. Only fitness-approved strategies may produce future live execution candidates.

Safety Checks:
- Fitness approval is not live-betting approval.
- A human-approved live execution decision and safety gate remain mandatory.

Audit and Logging:
- Store score components, sample size, evaluation window, strategy version, and approval status.

Verification:
- Tests should include profitable, losing, low-sample, and high-drawdown strategy fixtures.
