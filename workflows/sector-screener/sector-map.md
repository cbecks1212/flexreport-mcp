# Macro-to-sector map

Use this in step 2 (Sector scorecard) to set each sector's **macro fit**. These are priors: what a condition has *tended* to favour or hurt, not rules. A sector earns Overweight only when price, participation and earnings breadth confirm the prior. When they disagree, believe the market data and say the prior has not played out.

| Macro condition | Read it from | Tends to favour | Tends to hurt |
|---|---|---|---|
| Curve steepening | `rates_curve` | Financial Services (banks' net interest margin), Industrials, Basic Materials | Utilities, Real Estate |
| Curve flat or inverting | `rates_curve` | Consumer Defensive, Healthcare, Utilities | Financial Services, Consumer Cyclical |
| Rising real rates | `rates_curve`, `inflation` | Financial Services, Energy | Technology and other long-duration growth, Real Estate, Utilities |
| Falling real rates | `rates_curve`, `inflation` | Technology, Communication Services, Real Estate, Utilities | Financial Services |
| Inflation above target | `inflation` | Energy, Basic Materials | Consumer Cyclical, Consumer Defensive (margin squeeze), long-duration growth |
| Inflation at or below target | `inflation` | Technology, Consumer Cyclical | Energy, Basic Materials |
| Credit spreads widening | `credit_risk` | Consumer Defensive, Healthcare, Utilities | Financial Services, Consumer Cyclical, small caps generally |
| Tight financial conditions | `financial_conditions`, `money_liquidity` | Consumer Defensive, Healthcare | Real Estate, Consumer Cyclical, speculative growth |
| Loose financial conditions | `financial_conditions`, `money_liquidity` | Technology, Consumer Cyclical, Industrials | Consumer Defensive (relative) |
| Strong USD | `usd_fx` | Domestic-revenue names: Utilities, Real Estate, Financial Services | Exporters and multinationals: Technology, Industrials, Basic Materials, Energy |
| Weak USD | `usd_fx` | Basic Materials, Energy, Industrials, Technology | Importers in Consumer Cyclical and Consumer Defensive (input costs) |
| Softening labor | `labor`, `growth_activity` | Consumer Defensive, Healthcare, Utilities | Consumer Cyclical, Industrials, Financial Services |

## How to apply it

- Several conditions usually hold at once. Net them per sector: a sector favoured by two conditions and hurt by one scores +, favoured by one and hurt by one scores 0.
- Weight a condition by how far it has moved, not just its direction: a `zscore_2y` beyond ±1.5 or a large `chg_3m` counts more than a drift.
- Name the condition behind each + or - in the scorecard, so the user can disagree with the prior rather than the rating.
- `commodities`, `equity`, `fiscal`, `volatility_uncertainty` and `other` have no row of their own: use them as context (an oil spike backs Energy; a volatility spike backs the defensive column).
