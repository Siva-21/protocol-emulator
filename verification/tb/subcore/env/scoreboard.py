"""In-order scoreboard, shared by every protocol.

    sb = Scoreboard("uart_tx")
    sb.expect(item)          # what the stimulus says must come out
    sb.got(item)             # what the monitor saw; compared with the oldest expected
    sb.check()               # end of test: raises if anything mismatched, was
                             # unexpected or is still missing

Items are compared with ==; pass `fmt` to print them (e.g. hex).
"""

import logging
from collections import deque


class Scoreboard:
    def __init__(self, name, fmt=repr):
        self.name = name
        self.fmt = fmt
        self.log = logging.getLogger(f"cocotb.sb.{name}")
        self.exp = deque()
        self.errors = []
        self.matched = 0

    def expect(self, item):
        self.exp.append(item)

    def got(self, item):
        if not self.exp:
            self._error(f"unexpected {self.fmt(item)}")
        else:
            e = self.exp.popleft()
            if e == item:
                self.matched += 1
            else:
                self._error(f"item {self.matched + len(self.errors)}: expected {self.fmt(e)}, got {self.fmt(item)}")

    def _error(self, msg):
        self.errors.append(msg)
        self.log.error("%s: %s", self.name, msg)

    def check(self):
        for e in self.exp:
            self._error(f"missing {self.fmt(e)}")
        self.exp.clear()
        self.log.info("%s: %d matched, %d errors", self.name, self.matched, len(self.errors))
        if self.errors:
            raise AssertionError(f"scoreboard {self.name}: {len(self.errors)} error(s), first: {self.errors[0]}")
