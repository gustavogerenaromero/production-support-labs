# Payment flow

A study guide to follow a bank payment from start to end with ISO 20022 messages, and to know where to look when it is stuck.

```mermaid
flowchart LR
  A[Received<br/>RCVD] --> B[Technical check<br/>ACTC] --> C[Customer check<br/>ACCP] --> D[Settlement in process<br/>ACSP] --> E[Settlement completed<br/>ACSC] --> F[Beneficiary credited<br/>ACCC]
  B -. error .-> R[Rejected<br/>RJCT]
  C -. hold .-> P[Pending<br/>PDNG]
```

## Messages

| Message | Meaning |
|---|---|
| pain.001 | The customer asks the bank to pay |
| pain.002 | The bank informs the customer about the status |
| pacs.008 | One bank sends the payment to another bank |
| pacs.002 | Status between banks |
| camt.056 | Request to cancel a payment already sent |
| pacs.004 | Return of the money |
| camt.053 | End of day statement |

The **UETR** is a unique 36-character ID. It is the best way to follow one payment through all the systems.

## "A payment is stuck"

First ask: is it one payment or many? Since when? Is it after the cut-off time?

| Last status | What can happen | What to check |
|---|---|---|
| Not received | The file or API call did not arrive, or the input queue is down | Input logs, queue depth, connection |
| RCVD | Format error, missing field or duplicate | Error and reason code, compare a good message with a bad one |
| ACTC | Sanctions review, no funds, limits or cut-off | Hold queue, balance and limits. Never release a sanctions hold without approval |
| ACCP | Booking failure, slow database or blocked output queue | Core logs, blocking sessions, output queue |
| ACSP / ACSC | The other bank has not credited the money | Tracker by UETR, pacs.002 received |

**Before sending a payment again, confirm that it did not leave the first time.** If not, you can pay twice.

## Common reason codes

| Code | Meaning |
|---|---|
| AC01 | Incorrect account number |
| AC04 | Closed account |
| AM04 | Insufficient funds |
| DUPL | Duplicate payment |

## Practice

A customer says that 40 payments sent at 10:00 are still in ACCP at 10:30. Other customers have the same problem. What do you do?

<details><summary>One possible answer</summary>

1. Many payments and many customers, so I open an incident and communicate the impact.
2. They passed the customer check but did not go to settlement. I check the output queue, the core logs and the database.
3. If the queue is growing and the database has a blocking session, I ask the DBA to review it with that evidence.
4. When the service is back, I confirm that the queue goes down and that no payment was sent twice.
</details>
