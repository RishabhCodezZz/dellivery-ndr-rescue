"""A pretend TMS with the behaviour we measured in the real sandbox."""
from datetime import date, timedelta

from app.tms import TmsRejected, TmsUnavailable


class FakeTms:
    def __init__(self, today: date):
        self.today, self.writes, self.seen, self.down, self.opted_out = today, [], {}, False, False

    def serviceable(self, pincode):
        if self.down:
            raise TmsUnavailable("down")
        return len(pincode) == 6 and pincode[0] != "9"

    def write(self, awb, action, body, idem):
        if self.down:
            raise TmsUnavailable("down")
        if idem in self.seen:
            return self.seen[idem]
        if self.opted_out and action != "opt-out":
            raise TmsRejected(409, "OPTED_OUT", "")
        if action == "reattempt":
            d = date.fromisoformat(body["date"])
            if not self.today <= d <= self.today + timedelta(days=3) or d.weekday() == 6:
                raise TmsRejected(422, "BAD_DATE", "")
        if action == "address" and not self.serviceable(body["pincode"]):
            raise TmsRejected(422, "NOT_SERVICEABLE", "")
        self.opted_out |= action == "opt-out"
        self.writes.append((action, body))
        self.seen[idem] = {}
        return {}
