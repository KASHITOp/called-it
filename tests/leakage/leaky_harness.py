"""A deliberately wrong walk-forward harness.

It exists ONLY to prove that ``tests/leakage/test_backtest_training_rows.py`` can fail: the
training-row leakage check must flag this variant. It is wrong in exactly one way, like the
readers in ``leaky_readers.py``: training labels are read one second after the fold instant,
so a label row available at exactly the fold instant is treated as known (``<=`` instead of
``<``).

It must never be imported by ``src/`` code. Nothing under ``data/src`` or ``nowcaster/src``
may reference this module, and the production harness is untouched: the leak lives entirely
in this subclass's override of the ``_label_reader`` hook.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from calledit_data.pit.reader import PointInTimeReader
from nowcaster.backtest import WalkForward


class LeakyLabelWalkForward(WalkForward):
    """Labels read with ``<=``: the label reader sits one second after the fold instant."""

    def _label_reader(self, as_of: datetime) -> PointInTimeReader:
        return self.reader_factory(as_of + timedelta(seconds=1))
