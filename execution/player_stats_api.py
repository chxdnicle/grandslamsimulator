"""
player_stats_api.py
Adds a /api/player_stats?name=<player_name> endpoint to return:
  - peak_age: age where avg(p_serve + p_return) across all surfaces is highest
  - best_surface: surface where (p_serve + p_return) sum is highest
  - serve_pct, return_pct, total_matches, avg_aces, avg_dfs, avg_winners, avg_errors
    all computed from the player's rows on the best_surface
"""

import json
import os
from pathlib import Path

# ── Load data once at module import ──────────────────────────────────────────
_DATA_PATH = Path(__file__).parent / "player_profiles_master.json"

with open(_DATA_PATH, "r", encoding="utf-8") as _f:
    PLAYER_DATA: dict = json.load(_f)


def compute_player_stats(player_name: str) -> dict | None:
    """
    Returns a stats dict for the given player name (case-insensitive).
    Returns None if the player is not found.
    """
    key = player_name.lower().strip()
    profile = PLAYER_DATA.get(key)
    if not profile:
        return None

    ages_data: dict = profile.get("ages", {})
    SURFACES = ["Hard", "Clay", "Grass"]

    # ── 1. Find PEAK AGE ─────────────────────────────────────────────────────
    # For each age, average (p_serve + p_return) across available surfaces,
    # then pick the age with the highest average.
    peak_age = None
    peak_age_score = -1.0

    for age_str, surfaces in ages_data.items():
        surface_scores = []
        for surf in SURFACES:
            if surf in surfaces:
                s = surfaces[surf]
                surface_scores.append(s.get("p_serve", 0) + s.get("p_return", 0))
        if not surface_scores:
            continue
        avg_score = sum(surface_scores) / len(surface_scores)
        if avg_score > peak_age_score:
            peak_age_score = avg_score
            peak_age = int(age_str)

    # ── 2. Find BEST SURFACE ─────────────────────────────────────────────────
    # Sum (p_serve + p_return) across ALL ages for each surface, pick highest.
    surface_totals: dict[str, list] = {s: [] for s in SURFACES}

    for age_str, surfaces in ages_data.items():
        for surf in SURFACES:
            if surf in surfaces:
                s = surfaces[surf]
                surface_totals[surf].append(s.get("p_serve", 0) + s.get("p_return", 0))

    best_surface = None
    best_surface_score = -1.0
    for surf, scores in surface_totals.items():
        if scores:
            avg = sum(scores) / len(scores)
            if avg > best_surface_score:
                best_surface_score = avg
                best_surface = surf

    # ── 3. Aggregate stats ON best_surface across ALL ages ───────────────────
    serve_vals, return_vals = [], []
    total_matches = 0
    aces_list, dfs_list, winners_list, errors_list = [], [], [], []

    if best_surface:
        for age_str, surfaces in ages_data.items():
            if best_surface in surfaces:
                s = surfaces[best_surface]
                serve_vals.append(s.get("p_serve", 0))
                return_vals.append(s.get("p_return", 0))
                total_matches += s.get("matches", 0)
                aces_list.append(s.get("avg_aces", 0))
                dfs_list.append(s.get("avg_dfs", 0))
                winners_list.append(s.get("avg_winners", 0))
                errors_list.append(s.get("avg_errors", 0))

    def _avg(lst): return round(sum(lst) / len(lst), 4) if lst else 0.0

    return {
        "name": player_name,
        "tour": profile.get("tour", ""),
        "peak_age": peak_age,
        "best_surface": best_surface or "N/A",
        "serve_pct": round(_avg(serve_vals) * 100, 1),
        "return_pct": round(_avg(return_vals) * 100, 1),
        "total_matches": total_matches,
        "avg_aces": round(_avg(aces_list)),
        "avg_dfs": round(_avg(dfs_list)),
        "avg_winners": round(_avg(winners_list)),
        "avg_errors": round(_avg(errors_list)),
    }
