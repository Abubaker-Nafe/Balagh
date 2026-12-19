# Balagh — AI implementation summary

Balagh combines pretrained AI models, local semantic search, municipal policy rules, and staff-controlled decision-making.

I reviewed the current implementation at commit `a2cd37c` and cross-checked it against the [README](https://github.com/Abubaker-Nafe/Balagh/blob/main/README.md) and [handoff documentation](https://github.com/Abubaker-Nafe/Balagh/blob/main/docs/HANDOFF.md).

## 1. AI capabilities

| Capability | Input | Output | Model or technique | Execution |
|---|---|---|---|---|
| **Voice transcription** | Citizen's Telegram voice note | Editable Arabic text for confirmation | Whisper Large V3 | Groq API |
| **Photo analysis** | Uploaded report photos | Description of visible evidence from each image | `qwen/qwen3.8-27b` | Groq API |
| **Report triage** | Confirmed description, photo observations, category and policy rules | Evidence, priority, category and department recommendations | Qwen and LangGraph with deterministic policy evaluation | Hybrid |
| **Duplicate detection** | Report descriptions, locations, categories and submission times | Ranked list of potentially duplicate reports | Multilingual MiniLM, cosine similarity, lexical and geographic matching | Local Worker |
| **Municipal Q&A** | Citizen's question and relevant approved municipal documents | Cited answer or insufficient-evidence response | Multilingual E5, MiniLM and GPT-OSS 120B | Hybrid |
| **Staff policy search** | Staff question and authorized Knowledge Base documents | Relevant excerpts and citations | Semantic retrieval and deterministic text matching | Local Worker and PostgreSQL |
| **Staff analytics** | Staff question, permissions and reporting filters | Structured statistics, workload comparisons and feedback summaries | Rule-based tool selection and predefined SQL queries | Local Worker and Supabase |

### Relevant source files

- Voice and vision — [media.py](https://github.com/Abubaker-Nafe/Balagh/blob/main/backend/balagh/media.py)
- Triage — [workflow.py](https://github.com/Abubaker-Nafe/Balagh/blob/main/backend/balagh/triage/workflow.py)
- Duplicate detection — [duplicates.py](https://github.com/Abubaker-Nafe/Balagh/blob/main/backend/balagh/triage/duplicates.py)
- Municipal Q&A — [jenin_answers.py](https://github.com/Abubaker-Nafe/Balagh/blob/main/backend/balagh/jenin_answers.py)
- Staff policy search — [staff_policy.py](https://github.com/Abubaker-Nafe/Balagh/blob/main/backend/balagh/staff_policy.py)
- Analytics — [analytics_agent.py](https://github.com/Abubaker-Nafe/Balagh/blob/main/backend/balagh/analytics_agent.py)

## 2. How many agents did we build?

**Two agent-style components.**

### Agent 1 — Report Triage Agent

Uses **LangGraph** to coordinate three processing stages.

```mermaid
flowchart TD
    A[Submitted report] --> B[Evidence extraction]
    A --> C[Duplicate detection]
    B --> D[Policy and priority evaluation]
    D --> E[Combined recommendations]
    C --> E
    E --> F[Staff review and approval]
```

- **Evidence extraction:** Qwen identifies supported facts from the description and photo observations.
- **Policy evaluation:** Application rules determine whether the evidence supports a particular priority.
- **Duplicate detection:** Local embeddings and location/time constraints identify similar incidents.

The workflow also checks category consistency and uses the category-to-department mapping for routing recommendations.

Authorized staff make the official decisions.

[LangGraph implementation](https://github.com/Abubaker-Nafe/Balagh/blob/main/backend/balagh/triage/workflow.py#L220)

### Agent 2 — Staff Analytics Agent

Interprets staff questions and selects one of seven predefined reporting tools.

- Report statistics
- Department workload
- Date-range comparison
- Overdue reports
- Geographic hotspots
- Category distribution
- Citizen feedback analysis

It uses deterministic language matching and read-only database queries. Its tool selection is rule-based and requires no LLM API call.

[Analytics tools](https://github.com/Abubaker-Nafe/Balagh/blob/main/backend/balagh/analytics.py) · [Agent implementation](https://github.com/Abubaker-Nafe/Balagh/blob/main/backend/balagh/analytics_agent.py)

### Counting criteria

The two agents are task-level components that coordinate processing and produce decisions or recommendations. The Triage Agent is LLM-assisted, while the Analytics Agent is deterministic.

Voice transcription and photo analysis are standalone model calls. Duplicate detection is a triage stage, municipal Q&A is a RAG pipeline, and the Worker executes background jobs.

## 3. How municipal RAG works

```mermaid
flowchart LR
    A[Citizen question] --> B[Hybrid retrieval]
    D[Approved municipal documents] --> B
    B --> C[GPT-OSS selects supporting excerpts]
    C --> E[Answer with citations]
```

The system indexes municipal documents using local embeddings, retrieves relevant passages from Supabase, and uses Groq to select supported excerpts. If the evidence is insufficient, it abstains.

[Retrieval implementation](https://github.com/Abubaker-Nafe/Balagh/blob/main/backend/balagh/jenin_retrieval.py) · [E5 model](https://github.com/Abubaker-Nafe/Balagh/blob/main/backend/balagh/jenin_embeddings.py)

## 4. Current pilot status

I verified the running Worker's configuration and stored municipal AI settings. All seven capabilities listed above are enabled.

- **Three distinct API-hosted models** — Whisper, Qwen and GPT-OSS.
- **Two local embedding models** — Multilingual E5 and Multilingual MiniLM.
- Additional municipal knowledge publication remains subject to approval.
- The proposed broader multi-agent architecture is represented by the bounded triage workflow and Analytics Agent. Separate autonomous routing, priority and duplicate agents are absent from the current implementation.

## 5. Thirty-second presentation explanation

> Balagh uses artificial intelligence to transform municipal complaints into actionable reports. Whisper transcribes Arabic voice messages, and Qwen analyzes photos and extracts evidence. Our LangGraph Triage Agent combines this evidence with municipal policies and duplicate detection to generate recommendations for staff approval. We also built a RAG system that answers citizen questions using approved municipal documents, and a read-only Analytics Agent that helps staff understand workloads and reporting trends. Official decisions remain under human control.
