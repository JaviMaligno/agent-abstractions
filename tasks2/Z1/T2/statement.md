# New month-wide budget action: budget last month's spending

Add a month-wide budget action that sets each category's budget for a month to what the category spent in the previous calendar month. It sits next to the existing month-wide actions (copying last month's budget, setting budgets to zero, setting budgets to an average of past spending).

- Expose it as the budget method `budget/set-last-month-spending`, next to the other budget methods. It takes `{ month }` (`YYYY-MM`), the month being budgeted.
- Amount: for an expense category, its net spending in the month before `month`, as a positive budget (spent 30.00, budget 30.00). A category that spent nothing in that month is budgeted 0. For an income category, when income categories are filled, the amount received in that month.
- Which categories: exactly the ones the other month-wide actions fill. Every category those actions leave untouched, this one leaves untouched too (its budget keeps the value it had).
- In every other respect it behaves like the other month-wide actions (for example, it can be undone).
