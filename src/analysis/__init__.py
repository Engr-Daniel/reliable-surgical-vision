"""Pre-registered analyses (preregistration v1.1 §6–8) on the per-step study table.

Study table: one row per (procedure, condition, 1-fps step) with
``proc``, ``cond`` (keys; ``cond`` is used only for splitting and reporting, never as a feature),
``step``, ``y`` (true phase), ``F`` (frame failure), ``prob_0..prob_6`` (model probabilities),
and feature columns prefixed ``v0_``, ``v1_``, ``n1_``, ``n2_`` (src/features/assemble.py).
Windowed features exist once per window W; monitors receive ``{W: table}`` with identical rows.
"""
