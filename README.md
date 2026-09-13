Here's a complete, professional `README.md` in markdown. Copy this and paste it as your repo's README:

# HackerRank Orchestrate — Buy or Wait?

> A deterministic Python agent that forecasts 90 days of a user's balance and decides whether a requested expense is safe to pay.

Built for **HackerRank Orchestrate September 2026**.

[![Python](https://img.shields.io/badge/Python-3.8%2B-blue)](https://www.python.org/)
[![License](https://img.shields.io/badge/License-MIT-green)](LICENSE)
[![No LLM](https://img.shields.io/badge/Runtime-No%20LLM-brightgreen)](#why-no-llm-at-runtime)
[![Deterministic](https://img.shields.io/badge/Output-Deterministic-blueviolet)](#design-philosophy)

---

## Table of Contents

- [Overview](#overview)
- [The Challenge](#the-challenge)
- [Quick Start](#quick-start)
- [Architecture](#architecture)
- [The Decision Pipeline](#the-decision-pipeline)
- [Why No LLM at Runtime](#why-no-llm-at-runtime)
- [Design Philosophy](#design-philosophy)
- [Evaluation Results](#evaluation-results)
- [Known Limitations](#known-limitations)
- [Repository Layout](#repository-layout)
- [Acknowledgments](#acknowledgments)

---

## Overview

**Buy or Wait?** is a financial decision agent that answers questions like *"Can I afford this laptop?"*

The agent does not simply check the user's current balance. It:

1. Reconstructs the user's financial state at the request date
2. Detects recurring income and expense patterns across multiple cadences
3. Simulates the balance day-by-day for the next 90 days
4. Decides whether the user should pay in full, pay partially, use installments, wait, or not proceed

For every request, the agent produces a structured recommendation:

| Column | Meaning |
|--------|---------|
| `request_id` | The request being answered |
| `amount_safe_to_pay` | Largest safe amount payable today (0 ≤ x ≤ requested_amount) |
| `affordability_status` | `affordable_now`, `affordable_with_plan`, `affordable_later`, `not_affordable` |
| `recommended_payment_method` | `full_payment`, `partial_payment`, `installments`, `wait`, `not_recommended` |
| `payment_plan` | `YYYY-MM-DD:amount` entries joined by `\|`, or `none` |
| `earliest_date_for_full_payment` | First safe date for the full amount as one payment |
| `spending_changes_needed` | `stop:<event_id>` or `reduce_to:<event_id>:<amount>` changes |
| `decision_explanation` | Short grounded explanation of the recommendation |

---

## The Challenge

Participants receive:

- **250 requests** in `dataset/requests.csv`
- **275 user financial profiles** with balances, minimums, and preferences
- **25,342 financial events** spanning 2023–2026
- **790 payment options** across 250 requests
- **Supporting evidence** in `messages.csv` and `images.csv`
- **25 solved examples** in `sample_requests.csv`

**The core safety rule:**

> A recommendation is safe only if the user can complete the full payment plan, cover essential expenses, and stay above their preferred minimum balance throughout the forecast period.

---

## Quick Start

### Prerequisites

- Python 3.8 or higher
- No external dependencies (standard library only)

### Installation

```bash
git clone https://github.com/<your-username>/hackerrank-orchestrate-buy-or-wait.git
cd hackerrank-orchestrate-buy-or-wait
```

### Run the Agent

```bash
python3 code/main.py
```

This reads from `dataset/` and writes `output.csv` in the repository root.

### Run the Evaluation

```bash
python3 code/evaluation/main.py
```

This scores the agent's predictions against the 25 solved samples across all 6 evaluation dimensions.

---

## Architecture

The entire agent lives in `code/main.py` (~460 lines) and is organized as a linear pipeline of pure functions. No classes, no external dependencies.

```
┌─────────────────────────────────────────────────────────────────┐
│  1. DATA LOADING                                                │
│     Load all 8 dataset CSVs into memory                         │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│  2. BALANCE RECONSTRUCTION                                      │
│     Reverse-time walk to compute balance at request date        │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│  3. RECURRING PATTERN DETECTION (TWO PASSES)                    │
│     Pass 1: Strict monthly (exact amount + 25-35 day gaps)      │
│     Pass 2: Variable-amount monthly fallback (median amount)    │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│  4. MESSAGE-BASED SALARY OVERRIDE                               │
│     Parse payroll messages for salary changes                   │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│  5. 90-DAY FORECAST ENGINE                                      │
│     Day-by-day balance simulation with all events applied       │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│  6. DECISION ENGINE                                             │
│     6-step pipeline: full → partial → installments → changes    │
│                      → wait → not_recommended                   │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│  7. OUTPUT WRITER                                               │
│     Write output.csv with 8 required columns                    │
└─────────────────────────────────────────────────────────────────┘
```

### Key Functions

| Function | Purpose |
|----------|---------|
| `balance_at_date()` | Reconstructs the user's balance at the request date by undoing settled events after that date |
| `detect_recurring()` | Two-pass pattern detection: strict monthly + variable-amount monthly |
| `apply_message_salary_override()` | Parses multilingual payroll messages for salary changes |
| `forecast_balance()` | 90-day day-by-day balance simulation with all events applied |
| `compute_amount_safe_to_pay()` | Binary search for maximum safe amount payable today |
| `earliest_full_payment_date()` | Linear scan for first safe date for full payment |
| `try_spending_changes()` | Attempts to rescue `not_affordable` cases by modifying flexible expenses |
| `decide_request()` | 6-step decision pipeline that picks the best safe option |

---

## The Decision Pipeline

The decision engine tests 6 scenarios **in order** and picks the first safe one:

### Step 1: Full payment today
**Condition:** `amount_safe >= requested_amount` AND `full_payment` accepted.
**Output:** `affordable_now` + `full_payment` + one payment on request date.

### Step 2: Partial payment
**Condition:** request allows partial, `partial_payment` accepted, `0 < amount_safe < requested_amount`, and `earliest_full <= desired_completion_date`.
**Output:** `affordable_with_plan` + `partial_payment` + two payments (today + earliest safe date).

*Preferred over installments because it minimizes total amount paid (no financing fees).*

### Step 3: Installments
**Condition:** `installments` accepted AND a supplied payment option's full schedule is safe AND its final payment is on/before the deadline.
**Output:** `affordable_with_plan` + `installments` + the exact schedule from `request_payment_options.csv`.

### Step 4: Spending changes
**Condition:** Stopping or reducing flexible recurring expenses makes full payment safe.
**Output:** `affordable_with_plan` + `full_payment` + `spending_changes_needed` populated.

### Step 5: Wait
**Condition:** `earliest_full` exists AND `full_payment` accepted.
**Output:** `affordable_later` + `wait` + one payment on the target date.

### Step 6: Not affordable (fallback)
**Condition:** Nothing works within the 90-day forecast.
**Output:** `not_affordable` + `not_recommended` + `none`.

---

## Why No LLM at Runtime

This was a deliberate design decision.

| Concern | How Deterministic Code Solves It |
|---------|----------------------------------|
| **Numeric accuracy is graded** | Exact, reproducible, byte-identical output for identical input |
| **Hallucination risk** | Cannot invent a plan that violates the minimum balance constraint |
| **API cost** | 250 requests × 90-day forecasts × 40 binary-search iterations = ~900K steps. Would cost real money and take hours via API |
| **Rate limits** | No external calls means no throttling |
| **Prompt injection** | Messages and images are untrusted data. Since they are never sent to an LLM at runtime, there is zero attack surface |
| **Reproducibility** | The competition spec says "keep behavior deterministic where possible" |

**DeepSeek chat** was used **only during development** as a pair-programming assistant. The submitted code is fully self-contained and network-free.

---

## Design Philosophy

### 1. Deterministic core, templated surface
All numeric decisions are pure Python. The `decision_explanation` is templated using the actual computed values (currency, balance, minimum, dates), guaranteeing the explanation never contradicts the recommendation.

### 2. Conservative bias
A 15% safety buffer over the minimum balance is applied when checking affordability. It is better to say "wait" and be wrong than to say "pay now" and have the user overdraw.

### 3. Prefer omission over fabrication
When data is incomplete (e.g., blank-amount events requiring image extraction), the event is skipped rather than assigned a guessed value.

### 4. Explicit over clever
No ML heuristics, no probabilistic inference. Every decision traces to a readable rule in the code.

### 5. Robust statistics
Medians are used for variable-amount recurring patterns — robust to outliers like one-off bonuses or one month of higher spending.

---

## Evaluation Results

Scored against `dataset/sample_requests.csv` (25 solved examples):

| Dimension | Score |
|-----------|-------|
| `affordability_status` correctness | **22 / 25** |
| `recommended_payment_method` correctness | **23 / 25** |
| **Overall weighted score** | **82.4%** |

### Per-Dimension Breakdown

| Dimension | Score |
|-----------|-------|
| `amount_safe_to_pay` accuracy | 49.2% |
| `affordability_status` | 88.0% |
| `recommended_payment_method` | 92.0% |
| `payment_plan` | 86.4% |
| `earliest_date_for_full_payment` | 76.0% |
| `spending_changes_needed` | 91.2% |
| `decision_explanation` | 94.0% |

**Full dataset:** 250 requests processed in ~3–5 minutes on a laptop.

---

## Known Limitations

1. **`amount_safe_to_pay` is our weakest dimension (~49%).** Variable-amount categories (weekly groceries, transport) are approximated by monthly aggregates rather than being fully modeled.

2. **Images are not parsed.** When a financial event has a blank amount, the spec says to extract it from a linked image. Our current version skips these events.

3. **Messages are only used for salary overrides.** Other message types (cancellations, delays, amendments) are not parsed.

4. **Duplicate records are not deduplicated.** The spec mentions duplicate records as a class to ignore.

5. **The 15% safety buffer is empirical.** It is not derived from the problem statement — it improved accuracy on the samples and generalizes heuristically.

6. **Recurring detection thresholds are tuned.** The `3+` occurrence minimum, `60%` gap matching, and `180-day` window are heuristics that work on this dataset.

7. **Overall sample accuracy is 82%, not 100%.** The remaining 18% is unexplained. Fourteen distinct fixes were tested; none improved beyond 82.4%.

---

## Repository Layout

```
.
├── AGENTS.md                  # Rules for AI coding tools
├── README.md                  # This file
├── log.txt                    # Development chat transcript (gitignored)
├── output.csv                 # Generated predictions (250 rows)
├── code/
│   ├── main.py                # The full agent (~460 lines)
│   ├── README.md              # Code-specific notes
│   └── evaluation/
│       ├── main.py            # Evaluation script (scores against samples)
│       └── usage_report.md    # Token usage: 0 calls, $0.00 cost
└── dataset/
    ├── requests.csv           # 250 evaluation requests
    ├── sample_requests.csv    # 25 solved examples
    ├── financial_profiles.csv # User balances, minimums, preferences
    ├── financial_events.csv   # Historical and future transactions
    ├── request_payment_options.csv  # Installment options
    ├── exchange_rates.csv     # Fixed dated rates
    ├── messages.csv           # Supporting messages
    ├── images.csv             # Image references
    └── media/images/          # PNG files
```

---

## Acknowledgments

- **Challenge:** [HackerRank Orchestrate September 2026](https://www.hackerrank.com/contests/hackerrank-orchestrate-september26)
- **Development assistant:** [DeepSeek chat](https://chat.deepseek.com) — used only during development, not at runtime
- **Problem statement:** See `problem_statement.md` for the full specification

---
