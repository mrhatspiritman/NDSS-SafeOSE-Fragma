"""Baseline for the evaluation: the same background-check workflow WITHOUT NLIP.

Each organisation exposes its own bespoke REST API (different paths, field
names, date formats, consent placement and error conventions), as vendors do
today, and the employer's orchestrator needs one hand-written adapter per API.
The decision logic is the same as the NLIP agents', so outcomes are comparable;
only the integration differs.
"""
