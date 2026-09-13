# Buy or Wait? - Financial Affordability Agent

A deterministic Python agent that decides whether a user can safely afford a requested expense.

## Setup

No dependencies. Pure Python 3 standard library.

Run from the repository root:

    python3 code/main.py

This reads from dataset/ and writes output.csv in the repository root.

## Approach

1. Load data - 8 CSV files from dataset/
2. Reconstruct balance - rewind settled events to the request date
3. Detect recurring patterns - weekly / bi-weekly / monthly / quarterly
4. Forecast 90 days - day-by-day balance simulation
5. Binary search - find max safe amount payable today
6. Decide - full_payment -> installments -> partial_payment -> spending changes -> wait -> not_recommended
7. Write output.csv - 250 predictions

## Design choices

- No LLM at runtime. All decisions are deterministic Python.
  This avoids hallucination, API cost, rate limits, and non-determinism.
- 90-day safety check matches the problem statement requirement.
- Spending changes only target flexible recurring events.
- Installments must exactly match a supplied payment option.
- Partial payments use exactly two payments: today plus earliest safe date.

## Files

- code/main.py - the full agent
- code/evaluation/main.py - evaluation stub
- code/evaluation/usage_report.md - token usage (0 tokens, 0 dollars)

## Sample performance

Status matches: ~17-19 of 25 on sample_requests.csv
Method matches: ~18-21 of 25 on sample_requests.csv
