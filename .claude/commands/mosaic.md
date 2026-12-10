---
description: Mosaic brief - S1 state, holdings, Scout top 5 and Best drops via the mosaic MCP tools (read-only, terse)
---

Use the `mosaic` MCP server (repo `.mcp.json`; `pip install -e mosaic-terminal`). Call, in this order, and nothing else:

1. `mosaic_s1_state` - state, exit line and distance, next check, data_check.
2. `mosaic_holdings` - positions, P&L, tax if sold.
3. `mosaic_scout` with `n=5` - top 5 ranked names.
4. `mosaic_drops` - the dip list.

Print a terse brief (under 25 lines): S1 line, holdings line, a 5-row Scout table (symbol, score, 52w drawdown, trend, 1%-loss size), the drops (symbol, drop %, 1d change with sign). Quote the as-of date of each block and surface any warnings or DATA CHECK WARN/FAIL.

Honesty: Scout and drops are an unproven ranked screen (screener out-of-sample result is NO-EDGE); say "ranked screen, unproven; sizing/risk checks only", never call them buy signals. A tool error is reported as such, not filled in. For context call `mosaic_project_map`, `mosaic_findings` or `mosaic_plan` only if asked. Never place orders; an S1 flip is a ticket for Soren to place by hand.
