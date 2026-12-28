"""Extended quarterly revenue history for Phase 3 backtests (``data/history``).

Kept apart from ``calledit_data.seed`` on purpose: the live baseline reads only the frozen
seed (``data/seed/quarterly_revenue.csv``). Nothing under ``nowcaster/src`` imports this
package, and a test proves a lock is byte-identical whether or not the history is present.
"""

from calledit_data.history.loader import (
    COLUMNS,
    HISTORY_CSV,
    HistoryError,
    HistoryRow,
    history_observations,
    load_history,
    parse_history_csv,
)

__all__ = [
    "COLUMNS",
    "HISTORY_CSV",
    "HistoryError",
    "HistoryRow",
    "history_observations",
    "load_history",
    "parse_history_csv",
]
