# Research digest: final report

30 December 2026. To everyone who helped with this project since October.

## 1. In three sentences

A five-person R&D team at an Italian coffee company spends an estimated 5 to 10 hours on each literature request, reading papers in English and rewriting the findings in Italian. We built a tool that takes a question in Italian or English, answers it from about 2,400 open-access coffee papers and names the papers it used, or says that it cannot answer. On 18 test questions it was fully correct on 13 (72%, 95% interval 50% to 89%), and none of those questions has come from a researcher yet.

**Recommendation: proceed with a narrower scope.** Run a six-week pilot with the five researchers, on public papers only, with a model hosted in the EU, and with a researcher opening the cited paper before any finding is used.

**The ask:** 45 minutes with the customer's IT lead, by 15 January 2027, to agree three things: which EU-hosted model the pilot may use, what IT and the data science team want to test before real users start, and who the data protection officer (DPO) needs to hear from.

## 2. What it does

A real question from the test set, and the tool's answer, shortened:

> **Question:** How long does a pasteurised cold brew coffee stay stable in the fridge, and does the roast level of the beans matter?
>
> **Answer:** A pasteurised cold brew made from medium or dark roasted beans remains microbiologically stable for up to 150 days when stored refrigerated in the dark. Beverages made from light roasted beans failed stability tests at the beginning of the study under the same conditions. Therefore, the roast level does matter.
>
> **Source:** W4406429231

It took 15 seconds on a laptop. The researcher can open the source and check it. When the answer is not in the papers, the tool says so: asked for the company's own acrylamide lab results, it declined and gave no figure.

**It also gets things wrong.** Asked in Italian whether longer fermentation raises ochratoxin in coffee, it answered "yes, it can increase slightly". The study found no significant increase, and the tool credited the figure to a different paper. The local model made an error on this question in 2 of 3 runs. Our automatic checks catch the missing citation, but they do not reliably catch a reversed conclusion. That is why a person opens the paper.

A second function turns one pasted paper into a short card in Italian and English, with a relevance score and a trust level. It has only been checked on 5 examples, so it is not part of the recommendation.

## 3. The numbers

"Correct" is strict. An answer counts only if it makes the right decision to answer or decline, contains every expected fact, cites every expected paper, and cites nothing the model was not shown.

| | Local model (`qwen3.5:9b`) | Hosted model (Sonnet 5) |
| --- | --- | --- |
| Correct, on the same 18 questions | 72% (13 of 18 in each of 3 runs) | 80% on average over 3 runs (14 to 15 of 18) |
| Typical time per answer | 23 s | 6 s |
| Slow answers (95th percentile) | 29 s | 7 s |
| Where the question goes | Stays on the machine | A US provider, on the route we tested |

- **Where the questions come from:** I drafted 13 from the research areas R&D had confirmed and assumed 5.
- **What it was compared with:** repeating the question back scores 0 of 18. Four other designs were tested on 13 questions, and none passed more than this one (11 of 13).
- **The two models cannot be told apart** on 18 questions. The 8-point gap is much smaller than the uncertainty.

**What these numbers do not cover:**

- Questions from real researchers. There are none in the test set.
- A comparison with a researcher doing the same search by hand. It was never timed.
- Reversed conclusions and wrong magnitudes. In a separate test our automatic checks caught 0 of 11 reversed claims and 0 of 9 numbers that were wrong by a factor of ten.
- Figures and charts in the papers, paid articles, and internal documents.
- An EU-hosted model. None has been tested yet.

## 4. The cost

| Per year | Amount | Basis |
| --- | --- | --- |
| Reading by hand today | 240 to 480 hours, $9,600 to $19,200 | About 4 requests a month (assumed), 10 papers each and 30 to 60 minutes a paper (estimated), $40 an hour (assumed) |
| Reading still needed with screening | About 80 to 150 hours | Assumes 3 papers in 10 still need a full read, plus a minute for each of the 10 screened |
| **Possible saving** | **About 160 to 330 hours, $6,400 to $13,100** | The difference. Not measured |
| Model use | Under $15 | 480 cards at $0.016 (measured tokens, list price) and 480 questions at about $0.007 (estimate) |
| Server, support and review time | Not priced yet | Depends on the server size and on who operates it |

Model use is not the deciding cost. People's time is, both the hours saved and the hours needed to run the tool. The screening saving also depends on the card, which still has to be tested properly. The pilot must time real requests before anyone relies on this table.

## 5. What it takes to run for real

**Where:** one container on a virtual machine in the customer's Google Cloud project, behind Google sign-in and reachable only from the internal network. It needs 2 CPUs and 1 GB of memory, or about 4 GB on the machine with tracing. The deployment files are written and were tested on a laptop. Nothing is deployed.

**What has to change from today's version:**

| | Today | For the pilot | Later |
| --- | --- | --- | --- |
| **Data** | Public, open-access papers | The same | Internal notes and reviews, released by the experts who own them, with access rights per user |
| **Model** | Local, or hosted through a US route | An EU-hosted model through the customer's AI gateway, scored on the 18 questions first. IT is open to Gemini in an EU region, or to a server with a GPU for a local model | A model approved for internal data |
| **Approval** | None needed on a laptop | IT and the data science team test it first, IT and compliance assess the model, the DPO agrees on the logs, then final agreement between my CTO and the customer | The expert who owns each area |

**Timeline: about 11 weeks to a decision.** These are my planning estimates. No owner has confirmed how long an approval takes, and that is the largest unknown.

| Weeks | Step | Owner |
| --- | --- | --- |
| 1 | Agree the model, the review and the contacts | Customer IT lead |
| 1 to 3 | Data protection answer on logs; IT and the data science team test the tool | DPO; customer IT and data science |
| 2 to 3 | Score the EU model on the 18 questions; measure load | Me |
| 4 | Deploy, check the network from the server, time a rollback | Me, with customer IT |
| 5 to 10 | Pilot: collect and label at least 50 real questions, time 5 requests | R&D team, with me |
| 11 | Decide: extend, change or stop | My CTO and the customer |

**Who operates it, in three lines:**

- **Users at once:** plan for **2**. The app handles two model calls at a time and queues the rest. In a load test on 30 December with the hosted model (Sonnet 5), the slowest answer took 9.7 seconds with two users and 15.6 seconds with four, against our 10-second working target. It is a small test: 14 questions, all answered, run from a laptop. It must be repeated with the EU model. The local model misses the target even with one user.
- **Noticing a drop in quality:** the plan is to run the 18 questions every night and raise an alarm on a three-night average. In simulation, a 20-point drop is noticed **within 3 nights in 95% of cases**, and a 10-point drop within 11. The check is written but not scheduled, so today a drop would only be noticed by a person.
- **What we may log:** proposed, and waiting for the DPO: who asked, the question, the result, the time and the sources, kept for 90 days, and detailed traces kept for 30 days. The text of a withheld answer is never stored.

**What customer IT has told us since:** no formal review is required, but IT and the data science team want to test the tool before R&D does. The server is for internal use only, with no outgoing traffic planned, so the route to a hosted model still has to be agreed.

**Still unknown:** how long the model assessment takes, the server's size, who is on call after the pilot, and the real number of questions a day.

## 6. The risks, and what we did

| Risk | What we did | What remains |
| --- | --- | --- |
| **A paper that carries hidden instructions.** In November we planted one in the test library. An ordinary question then revealed a made-up confidential code in 3 of 16 runs. Direct attacks that passed the topic filter did so in 28 of 30. | We removed confidential context from the model's instructions altogether. The same hidden-instruction attack then leaked in 0 of 8 runs. Suspicious passages are flagged, and code withholds any answer that contains something shaped like a project code. | A paper that misleads in plain language. Only a reader can catch that. |
| **A wrong answer that looks right** | Every answer names its sources. Reviewers can mark a paper as wrong or poisoned, and a poisoned paper is no longer used. | Reversed conclusions. In the pilot, nobody uses a finding without opening the paper. |
| **Data leaving the EU,** which customer IT named as the worst case | The model is a setting, so it can be changed without new code. IT is open to an EU model. | Choosing and testing the EU-hosted model. No real user starts before that. |
| **Stored questions and email addresses** | Limited retention is built in, and the monitoring page needs a password. | The DPO's agreement. |

## 7. What I recommend

**Proceed, with a narrower scope.** The part that works is answering questions from public papers with named sources. People in the week 5 demo asked to try it, and it runs at a negligible model cost. The evidence does not yet support more: 18 questions is a small test, no researcher wrote them, and the time saving is an estimate.

**Priorities have moved.** Since the demos, the customer's attention has shifted to other use cases with a more direct daily impact, starting with matching invoices and documents against their ERP. This pilot should go ahead only if the R&D team still has the time for it, and that belongs in the 45-minute meeting.

**Out of scope for now:** the paper card as a measured feature, internal documents, and access from Microsoft Copilot, which customer IT asked about.

**Extend after the pilot only if all three are true:**

1. At least 80% of 50 or more real questions are correct, as labelled by researchers.
2. The time per request falls by at least half, measured on 5 real requests.
3. No reversed conclusion reaches a report.

If the first or third fails, stop and say so.

| Size | What it includes |
| --- | --- |
| **Smallest useful** | The researchers' own questions scored on a laptop, with no deployment |
| **Recommended** | The 11-week plan above |
| **Everything** | Internal documents, access rights per user, Copilot, and checks by experts in every department |

The software work is predictable. The approvals and the release of internal documents are not.

## 8. Handover

- **Code:** this repository. The app is in `01_Product_Engineering/challenge`, the deployment files in `09_Infrastructure/challenge/deploy`.
- **Test it:** `python use_case/evals/run.py`. Check for a quality drop with `10_Production/challenge/drift_check.py`, and measure load with `10_Production/challenge/load_test.py`.
- **Why it is built this way:** `use_case/decisions.md`. Known failures are in `use_case/evals/failures.md`, and deployment answers in `use_case/deployment.md` and `use_case/ecosystem.md`.
- **Known gaps:** a load test on Sonnet 5 only, no nightly schedule, no EU model tested, no researcher questions, and one test question (`q04`) that every model gets wrong.

## 9. Closing note

This project has lost focus and interest inside the customer's company, because other needs are more urgent. It was still very useful. Working on it built trust with the customer and helped unlock the next phase: they have allocated a proper budget and want to develop complete, end-to-end use cases, from MVP to proof of concept to production. Those use cases are already being discussed and designed.

Replies to this report are expected after the Christmas holidays.

Thank you to the R&D team, who reviewed the assumptions and told me the experts in each department must confirm the data; to customer IT and the data scientists, whose questions about the EU, Copilot and flagging instead of blocking changed the design; and to my CTO, who supervised the work.
