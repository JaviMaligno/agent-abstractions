# Plan variable schedules for the worst case

Some schedules don't have a fixed amount: their amount "is between" two values, for
a bill that changes from one month to the next. Whenever Actual needs a single figure
for such a schedule (the amount it expects the schedule to post), it currently takes
the middle of the range. For planning that is the wrong choice: people budgeting for a
variable bill want to be covered for the worst case.

Change the rule: a ranged schedule amount is taken as **the end of the range furthest
from zero**, whichever order the two values were entered in.

- A bill between -101.00 and -200.00 is expected at -200.00 (also when it was entered
  as between -200.00 and -101.00).
- Income between 101.00 and 200.00 is expected at 200.00.

Schedules with a single amount, and schedules without an amount, behave as before.

The rule must hold consistently: nothing in Actual that works with the amount a
schedule is expected to post may still use the middle of the range.
