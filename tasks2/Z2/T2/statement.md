# Expected amount in the API's schedule list

Scripts that read schedules through the API get each schedule's amount exactly as it
was entered (a number, or a `{ num1, num2 }` range) plus its operator. To know what a
schedule will actually post they have to re-implement Actual's rules themselves, and
they keep getting it wrong.

Add a field `expectedAmount` to every schedule returned by the API's schedule list: the
single amount Actual expects that schedule to post, in the same integer units as
`amount`. It must be resolved exactly as the rest of Actual resolves it: a ranged amount
gives the same figure Actual uses everywhere else for that schedule, a single amount
gives itself, and a schedule without an amount gives 0.

All existing fields of the schedule list stay as they are.
