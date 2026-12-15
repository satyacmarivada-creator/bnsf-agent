# BNSF Shipment Exceptions Agent (AgentCore prototype)

An AI assistant for BNSF customer support that answers the question customers ask most when something goes
wrong: **"Where is my railcar, why is it late, and when will it actually arrive?"** It can then find the
customer's other affected cars, draft a delay notice, and open a case, each only after the user confirms.

Built on **Amazon Bedrock AgentCore** with the same stack as the Parks & Recreation prototype: Strands Agents,
SQLite, and a local LLM through Ollama. The same code deploys to AWS AgentCore Runtime; only the model setting
changes.

**All data is fictional sample data** (customers, cars, trains, alerts). No BNSF systems are connected.

**[One-page summary](ONE_PAGER.md)** · **[Watch the demo videos](https://satyacmarivada-creator.github.io/bnsf-agent-ui/)**

![Session 2: affected cars and a customer notice](docs/demo-2-affected-cars-and-notice.jpg)

## The demo

| Ask | What the agent does |
|---|---|
| "Where is car TILX 284512?" | `find_shipment`: held at Arkansas City, KS on train M-KCKHOU, now expected 18 hours late |
| "Why is it late, and when will it get to Houston?" | `estimate_eta`: 4 h crew rest at Emporia + 14 h flooding on the Red Rock Sub, with the revised arrival time |
| "Which other Gulf Coast Polymers cars are affected?" | `list_customer_cars`: four cars late, including GATX 118205, which was bad-ordered at Argentine Yard and rebooked on the next train |
| "Notify the customer about TILX 284512 and TILX 284530" | `prepare_customer_notice`: a draft written by code from the data, to the contact on file. Nothing is sent |
| "Yes, send it" | `send_customer_notice`: only accepted in a later message than the draft |
| "Open a case for GATX 118205" → "Yes" | `prepare_case` then `open_case`; priority is set by code from the delay (24 h or more is high) |

The UI ([bnsf-agent-ui](https://github.com/satyacmarivada-creator/bnsf-agent-ui)) shows the trace of every model and tool call under each answer.

## Architecture

```mermaid
flowchart LR
    U[Support agent] --> UI["Chat UI<br/>React + Vite<br/>:5173"]
    UI -- "POST /invocations" --> APP
    subgraph AG["Agent (this repo) :8080"]
        APP["AgentCore app<br/>bedrock-agentcore SDK"] --> LOOP["Agent loop<br/>Strands Agents"]
        LOOP <--> TOOLS["Shipment tools<br/>+ guardrails"]
        TOOLS <--> DB[("SQLite<br/>customers, cars, trains,<br/>alerts, notices, cases")]
        LOOP -. hooks .-> TR["Tracer"]
    end
    LOOP <--> LLM{{"LLM"}}
    LLM --- OL["Ollama, local<br/>qwen2.5:3b"]
    LLM --- BR["Amazon Bedrock<br/>Claude"]
```

| Layer | Used here | Notes |
|---|---|---|
| Hosting contract | `bedrock-agentcore` (`BedrockAgentCoreApp`) | `POST /invocations`, `GET /ping` on :8080, locally and in AWS |
| Agent loop and tools | `strands-agents` | Same as Parks |
| Data | SQLite (`db.py`) | Stand-in for car location, train and service alert systems |
| LLM | Ollama locally, or Bedrock | `LLM_PROVIDER=ollama` (default) or `bedrock` |
| Tracing | Strands hooks (`Tracer` in `agent.py`) | Returned with each answer as `trace` |

## Tools the agent can use

| Tool | What it does |
|---|---|
| `find_shipment` | Car or waybill lookup: customer, commodity, route, last seen, train, planned and expected arrival |
| `get_car_events` | The car's movement history (arrivals, departures, holds, set-outs) |
| `estimate_eta` | Planned vs revised arrival and every reason for the difference |
| `get_service_alerts` | Active flooding, maintenance and outage alerts by subdivision |
| `list_customer_cars` | A customer's cars in transit, each with its revised arrival and delay |
| `prepare_customer_notice` | Step 1: drafts a delay notice from the data. Sends nothing |
| `send_customer_notice` | Step 2: sends it. Only accepted in a later user message |
| `prepare_case` | Step 1: drafts a case; priority set by code. Opens nothing |
| `open_case` | Step 2: opens it. Only accepted in a later user message |

### How arrival times are worked out (`db._eta`)

Revised arrival = the train's scheduled arrival + the train's own delay (e.g. crew rest) + the expected delay of
every active service alert on the part of the route still ahead. An alert counts for a train that is already
moving, or for one that leaves before the alert is expected to clear. A car that was set out and rebooked is
timed on its new train. The model only displays these results; it never calculates times.

### Sample network

- **Red Rock Sub flooding** near Perry, OK: track out of service, about 14 hours per train, clears in 12 hours.
- **Emporia Sub maintenance**: single-track operation, about 2 hours per train, clears in 20 hours.
- **Gulf Coast Polymers**: four cars in transit, all late for different reasons, and one delivered.
- **Prairie Grain Cooperative**: two wheat cars on another route, on time.
- **Desert Sun Builders Supply**: one lumber car, slightly late from the Emporia maintenance.

The sample data is reloaded every time the agent starts, relative to the current time, so the demo always
looks current. Notices and cases created in a session are cleared on restart. Set `BNSF_RESET_DATA=0` to keep
them.

## Guardrails

Same principle as Parks: **the model proposes; code decides.**

| Risk | Guardrail |
|---|---|
| Model sends a notice or opens a case without asking | Two-step tools. Step 2 is refused unless it comes in a **later** user message than step 1 |
| Model invents a recipient email | A recipient other than the customer's contact on file must appear in what the user typed |
| Model gets times, delays or reasons wrong | Arrival times, delays and reasons are calculated and formatted in code; notices are written by code from the data |
| Model picks a case priority | Priority is a rule in code (24 h or more late is high, 8 h or more medium) |
| Notice mixes customers, or includes a delivered car | Refused in `db.build_notice` |
| Duplicate cases | One open case per car, checked when drafting and again when opening |
| Small model rewords car lines wrongly | Tools return ready-made lines, and the prompt tells the model to copy them |

These rules have 26 automated tests (`tests/`), which run without an LLM.

## Run locally (no AWS needed)

Requires Python 3.10+ and [Ollama](https://ollama.com).

```bash
ollama pull qwen2.5:3b

python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

python agent.py          # agent on http://localhost:8080
```

Then talk to it in one of these ways:
- **Browser:** run [bnsf-agent-ui](https://github.com/satyacmarivada-creator/bnsf-agent-ui) and open http://localhost:5173
- **Terminal:** `python3 chat.py`
- **curl:**
  ```bash
  curl -X POST localhost:8080/invocations -H 'Content-Type: application/json' \
       -d '{"prompt":"Where is car TILX 284512?"}'
  ```

Run the tests:
```bash
pip install pytest && python -m pytest -q tests
```

Settings (environment variables):

| Variable | Default | Purpose |
|---|---|---|
| `LLM_PROVIDER` | `ollama` | `ollama` or `bedrock` |
| `OLLAMA_MODEL` | `qwen2.5:3b` | Any model pulled into Ollama |
| `OLLAMA_HOST` | `http://localhost:11434` | Where Ollama runs |
| `BEDROCK_MODEL_ID` | Claude Sonnet 4.5 (US) | Used when `LLM_PROVIDER=bedrock` |
| `BNSF_DB` | `data/bnsf.db` | SQLite database file |
| `BNSF_RESET_DATA` | `1` | Reload the sample data on every start |

The conversation and pending drafts live in the server's memory and are shared by everyone using it. That is
fine for a single-user demo; per-user sessions come with AgentCore Memory.

## Use Amazon Bedrock instead (needs AWS credentials and Bedrock model access)

```bash
LLM_PROVIDER=bedrock AWS_REGION=us-east-1 python agent.py
```

## Deploy to AgentCore Runtime

```bash
agentcore configure -e agent.py      # writes .bedrock_agentcore.yaml
agentcore launch                     # builds in AWS CodeBuild and deploys
agentcore invoke '{"prompt":"Where is car TILX 284512?"}'
```

A deployed agent cannot reach a local Ollama or keep a local SQLite file, so use Bedrock and a real data
source there.

## Roadmap

1. **A stronger model** (Claude on Bedrock) for multi-step questions and smoother conversations.
2. **Real data through AgentCore Gateway**: car location messages, train status and service alerts from the
   existing systems, read-only, in place of SQLite.
3. **Proactive alerts**: when a new service alert is posted, find every affected customer and draft notices for
   staff to approve in bulk.
4. **Email and case system integration** for `send_customer_notice` and `open_case`.
5. **Sign-in and per-user sessions** (AgentCore Identity and Memory), with roles for support staff and supervisors.
6. **Evaluations**: scripted conversations run on every change, scoring correct answers and refused actions.

## Files

- `agent.py`: the agent (AgentCore app, tools and guardrails, system prompt, model switch, tracer)
- `db.py`: SQLite schema, sample network data, ETA calculation, notice and case rules
- `tests/`: rule and guardrail tests (no LLM needed)
- `chat.py`: terminal chat client that prints the trace
