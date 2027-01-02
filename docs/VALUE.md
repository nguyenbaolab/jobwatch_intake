# Value measures (v0.6)

Three numbers say whether Jobwatch helps the person using it. The app works them out from what it stored:

```powershell
python -m jobwatch_intake value --data data
```

| Measure | How it is worked out | What it does not show |
|---|---|---|
| Minutes per application | Median time from the first view of a review to **Mark as submitted**. Gaps over 120 minutes are left out and counted | Pauses are inside it. Reading the posting elsewhere and filling in the employer's form are outside it |
| Applications per week | Applications marked submitted, divided by the calendar weeks (UTC, Monday first) from the first one to now, empty weeks included | Applications made without Jobwatch |
| Interview rate | Submitted applications that reached `interview` or `offer`, divided by all submitted ones | It depends on the jobs, the CV, and the season far more than on the tool. Answers still to come can only raise it |

## Results

No real data has been collected. The cells stay empty until there is some; demo and test records are made up and are not results.

| Measure | Without Jobwatch (timed by hand) | With Jobwatch | Number of applications |
|---|---|---|---|
| Minutes per application | | | |
| Applications per week | | | |
| Interview rate | | | |

The app cannot measure the first column. To fill it, time at least ten applications by hand before using the tool, from opening the posting to sending. Compare like with like: the tool does not time the employer's form, so time it in both or in neither. With a handful of applications the interview rate says nothing either way.
