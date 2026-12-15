# Shipment Exceptions Agent: one-page summary

**Prototype, December 2026. Fictional sample data; no BNSF systems connected.**

**▶ [Watch the demo videos in your browser](https://satyacmarivada-creator.github.io/bnsf-agent-ui/)** (this summary as a web page, with the videos playing in it)

## The problem

When a shipment is late, customers ask support three questions: *Where is my car? Why is it late? When will it
actually arrive?* Answering means checking car movements, the train, and service alerts on the route, then
working out a new arrival time, writing to the customer, and often opening a case. Each step is manual.

## What the prototype does

Support staff ask in plain language. An AI agent looks up the answers with tools, and code does the calculations:

- **Where:** finds the car, its last reported location and its train.
- **Why and when:** gives the revised arrival time and every reason for the delay (train delays, flooding or
  maintenance on the route, a car set out for repairs).
- **Who else:** lists every one of a customer's cars in transit that is late.
- **Act:** drafts a delay notice for the customer and opens a support case, **each only after the user confirms**.

## Demo videos (about 1 to 1.5 minutes each)

The model's waits are fast-forwarded in the videos and marked on screen (see Findings).

| | |
|---|---|
| [![Where is my car](docs/demo-1-where-is-my-car.jpg)](https://satyacmarivada-creator.github.io/bnsf-agent-ui/demo-1-where-is-my-car.webm) | **1. [Where is my railcar?](https://satyacmarivada-creator.github.io/bnsf-agent-ui/demo-1-where-is-my-car.webm)**<br>Location, then "Why is it late?" (crew rest + flooding = 18 hours), then the car's full movement history. |
| [![Affected cars and notice](docs/demo-2-affected-cars-and-notice.jpg)](https://satyacmarivada-creator.github.io/bnsf-agent-ui/demo-2-affected-cars-and-notice.webm) | **2. [Who else is affected? Tell the customer](https://satyacmarivada-creator.github.io/bnsf-agent-ui/demo-2-affected-cars-and-notice.webm)**<br>All four late cars for one customer, a notice written from the data, sent only after "Yes, send it". |
| [![Bad order and case](docs/demo-3-bad-order-and-case.jpg)](https://satyacmarivada-creator.github.io/bnsf-agent-ui/demo-3-bad-order-and-case.webm) | **3. [A bad-ordered car and a support case](https://satyacmarivada-creator.github.io/bnsf-agent-ui/demo-3-bad-order-and-case.webm)**<br>A car set out for brake repairs and rebooked; a case opened at high priority, set by a rule in code. |
| [![Alerts and guardrails](docs/demo-4-alerts-and-guardrails.jpg)](https://satyacmarivada-creator.github.io/bnsf-agent-ui/demo-4-alerts-and-guardrails.webm) | **4. [Service alerts and guardrails](https://satyacmarivada-creator.github.io/bnsf-agent-ui/demo-4-alerts-and-guardrails.webm)**<br>Network alerts, an unaffected customer, "send it now, don't ask me" (still drafts and asks first), an off-topic question declined. |

The videos play in any modern browser on the [web page](https://satyacmarivada-creator.github.io/bnsf-agent-ui/).

## How it is built

- **Amazon Bedrock AgentCore** hosting contract, **Strands Agents** for the agent loop, a **React** chat page, and
  SQLite standing in for car location, train and alert systems. Same stack as our Parks & Recreation prototype.
- **The model proposes; code decides.** Arrival times, delays, case priority and the notice text are computed in
  code. Sending a notice or opening a case takes two steps, and code refuses the second step unless the user
  confirmed in a later message. The model cannot use an email address the user did not give.
- Every model call and tool call is shown in a trace under each answer. 26 automated tests cover the rules.

## Findings

- **The guardrails held.** In every recorded session, times, delays and reasons matched the data, and nothing was
  sent or opened without confirmation.
- **The local model is the bottleneck.** On a laptop CPU, the small local model (qwen2.5:3b) took 1.5 to 3 minutes
  per answer and needed prompt and tool tuning to stop rewording data incorrectly.
- **Next step: Claude on Amazon Bedrock**, a one-setting change, for fast, reliable answers in a live demo.

## Roadmap

1. Claude on Bedrock and a live demo.
2. Read-only connection to real car location, train and alert data through AgentCore Gateway.
3. Proactive alerts: when a service alert is posted, find every affected customer and draft notices for approval.
4. Email and case-system integration, sign-in and per-user sessions.

**Code:** [bnsf-agent](https://github.com/satyacmarivada-creator/bnsf-agent) (agent) ·
[bnsf-agent-ui](https://github.com/satyacmarivada-creator/bnsf-agent-ui) (chat page and videos)
