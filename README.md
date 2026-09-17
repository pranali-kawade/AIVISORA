# AIVISORA

### AI Search Visibility Intelligence & Optimization System

> **Mapping How Brands Are Seen, Cited, and Recommended Across AI Search**

AIVISORA is an **AI Search Visibility Auditor** that evaluates how a brand appears in AI-generated search answers. It measures brand mentions, recommendations, positions, citations, and Share of Voice across multiple AI environments, compares visibility with competitors, analyzes website evidence for probable gaps, and converts those findings into actionable optimization recommendations.

---

## Overview

Traditional SEO focuses primarily on how a website ranks in search-engine results. AIVISORA focuses on:

> **How is a brand represented inside AI-generated answers?**

The system follows:

**TRACK → DIAGNOSE → OPTIMIZE**

* **TRACK** — Measure brand visibility and competitor presence across AI-generated responses.
* **DIAGNOSE** — Identify probable content, evidence, citation, product-information, FAQ, structured-data, and competitor gaps.
* **OPTIMIZE** — Convert identified gaps into specific, prioritized actions.

---

## Key Features

### TRACK

* Brand Mention Rate
* Recommendation Rate
* Average Mention Position
* Citation Rate
* Share of Voice
* Cross-model visibility
* Competitor comparison

### DIAGNOSE

Identifies probable:

* Content gaps
* Product information gaps
* FAQ gaps
* Evidence gaps
* Citation gaps
* Structured-data gaps
* Competitor content gaps

### OPTIMIZE

Generates recommendations explaining:

* **WHAT** should be improved
* **WHERE** it should be improved
* **HOW** it can be implemented
* **WHY** the action is relevant

---

## System Workflow

```text
User Input
    ↓
Prompt Generation
    ↓
AI Response Collection
    ↓
Response Analysis
    ↓
Visibility Metrics
    ↓
Website Acquisition & Parsing
    ↓
Attribution Analysis
    ↓
Gap Detection
    ↓
Optimization Actions
    ↓
Dashboard
```

---

## AI Environments

* **Google Gemini**
* **OpenRouter Free Model**
* **Google AI Overview — Observed Data**

Google AI Overview data is handled as **manually observed data**, rather than through an unsupported live API or scraping mechanism.

---

## Technology Stack

| Component           | Technology        |
| ------------------- | ----------------- |
| Language            | Python            |
| Interface           | Streamlit         |
| Workflow            | LangGraph         |
| AI Model            | Google Gemini     |
| AI Gateway / Model  | OpenRouter        |
| Website Acquisition | Tavily            |
| Website Fallback    | Python `urllib`   |
| Data Validation     | Pydantic          |
| Storage             | JSON / Local Data |
| Monitoring          | LangSmith         |

---

## Architecture

```text
                    AIVISORA
                       │
                Streamlit UI
                       │
                Prompt Generator
                       │
                 LangGraph Core
                       │
          ┌────────────┼────────────┐
          ↓            ↓            ↓
       Gemini      OpenRouter    Google AIO
          │            │        Observed Data
          └────────────┼────────────┘
                       ↓
             Response Normalization
                       ↓
              Response / Brand Analysis
                       ↓
                Visibility Analysis
                       ↓
               Website Acquisition
                       ↓
            Website Parsing & Schema
                 Detection
                       ↓
              Attribution Analysis
                       ↓
                 Gap Analysis
                       ↓
              Action Optimization
                       ↓
                Streamlit Dashboard
```

---

## Project Structure

```text
aeo-radar/
│
├── app.py
├── config.py
│
├── agents/
│   ├── graph.py
│   ├── nodes.py
│   └── state.py
│
├── collectors/
│   ├── base.py
│   ├── gemini.py
│   ├── openrouter.py
│   └── google_aio_observed.py
│
├── prompts/
│   ├── templates.py
│   └── generator.py
│
├── crawler/
│   ├── tavily.py
│   ├── parser.py
│   └── schema_detector.py
│
├── analysis/
│   ├── response_analyzer.py
│   ├── visibility.py
│   ├── attribution.py
│   └── gaps.py
│
├── optimizer/
│   └── action_planner.py
│
├── schemas/
│   └── models.py
│
├── utils/
│   ├── normalization.py
│   └── helpers.py
│
├── data/
│   ├── prompts.json
│   ├── observations.json
│   └── results/
│
├── requirements.txt
├── .env.example
└── README.md
```

---

## Prompt Generation

AIVISORA uses **deterministic intent-based prompt generation**.

Prompts cover five intents:

1. **Informational**
2. **Recommendation**
3. **Comparison**
4. **Use Case**
5. **Commercial**

Multiple templates within each intent provide diverse search queries while keeping generation reproducible.

---

## Website Analysis

The target website is acquired using **Tavily**, with a lightweight direct HTTP fallback when Tavily does not provide usable pages.

The parser extracts:

* Page title
* Meta information
* Headings
* Content sections
* Links
* Canonical information
* Robots information
* JSON-LD
* Structured-data types

The system does not fabricate missing website evidence.

---

## Design Principles

* **Provider agnostic**
* **Deterministic analysis**
* **Evidence-based diagnosis**
* **No fabricated observations**
* **No access to private AI reasoning**
* **Clear distinction between unavailable and observed data**
* **Specific, actionable recommendations**
* **Free-tier compatible architecture**

---

## Limitations

AIVISORA evaluates **observable AI outputs and available website evidence**. It cannot access or infer the private reasoning process of AI models.

Google AI Overview is treated as **manually observed data**, not as a live programmatic API source.

Optimization recommendations identify potential improvements based on available evidence; they do **not guarantee** that an AI system will subsequently mention or recommend a brand.

---

## Getting Started

### Install dependencies

```bash
pip install -r requirements.txt
```

### Configure environment variables

```env
GEMINI_API_KEY=your-gemini-key
OPENROUTER_API_KEY=your-openrouter-key
TAVILY_API_KEY=your-tavily-key
```

### Run

```bash
streamlit run app.py
```
