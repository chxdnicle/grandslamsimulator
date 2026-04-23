import random
import math
import json
import os

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import uvicorn

app = FastAPI(title="Grand Slam Simulator API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

script_dir = os.path.dirname(os.path.abspath(__file__))
json_path = os.path.join(script_dir, 'player_profiles_master.json')
with open(json_path, 'r') as file:
    database = json.load(file)

@app.get("/api/players")
def get_players():
    players_list = []
    for name, data in database.items():
        players_list.append({
            "name": name.title(),
            "tour": data.get("tour", "ATP"),
            "ages": list(data.get("ages", {}).keys())
        })
    return {"players": players_list}

@app.get("/api/player_stats")
def get_player_stats(name: str):
    """
    Returns peak_age, best_surface and aggregated stats for a player.
    Peak age  = age where avg(p_serve + p_return) across all available surfaces is highest.
    Best surf = surface where avg(p_serve + p_return) across all ages is highest.
    Stats 3-9 are computed from the player's data on best_surface across all ages.
    """
    key = name.lower().strip()
    profile = database.get(key)
    if not profile:
        raise HTTPException(status_code=404, detail=f"Player '{name}' not found")

    ages_data: dict = profile.get("ages", {})
    SURFACES = ["Hard", "Clay", "Grass"]

    # ── Peak Age ──────────────────────────────────────────────────────────────
    peak_age = None
    peak_age_score = -1.0
    for age_str, surfaces in ages_data.items():
        scores = [surfaces[s]["p_serve"] + surfaces[s]["p_return"]
                  for s in SURFACES if s in surfaces]
        if scores:
            avg = sum(scores) / len(scores)
            if avg > peak_age_score:
                peak_age_score = avg
                peak_age = int(age_str)

    # ── Best Surface ──────────────────────────────────────────────────────────
    surface_totals: dict[str, list] = {s: [] for s in SURFACES}
    for age_str, surfaces in ages_data.items():
        for surf in SURFACES:
            if surf in surfaces:
                s = surfaces[surf]
                surface_totals[surf].append(s["p_serve"] + s["p_return"])

    best_surface = None
    best_surface_score = -1.0
    for surf, scores in surface_totals.items():
        if scores:
            avg = sum(scores) / len(scores)
            if avg > best_surface_score:
                best_surface_score = avg
                best_surface = surf

    # ── Aggregate stats on best_surface ──────────────────────────────────────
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

    def _avg(lst): return (sum(lst) / len(lst)) if lst else 0.0

    return {
        "name": name.title(),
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


class SimulateRequest(BaseModel):
    p1_name: str
    p1_age: int
    p2_name: str
    p2_age: int
    surface: str

class MatchSimulator:
    # UPGRADE: The engine now demands ages to calculate custom stamina decay
    def __init__(self, p1_serve: float, p1_return: float, p1_age: int, 
                 p2_serve: float, p2_return: float, p2_age: int, base_lam: float = 0.0015):
        self.p1_serve = p1_serve
        self.p1_return = p1_return
        self.p2_serve = p2_serve
        self.p2_return = p2_return
        
        # FATIGUE FIX: Calculate custom lambda based on biological age
        # Every year over 25 increases fatigue decay rate by 5%
        self.lam_A = base_lam * (1.0 + max(0, p1_age - 25) * 0.05)
        self.lam_B = base_lam * (1.0 + max(0, p2_age - 25) * 0.05)
        
        self.dt = 0
        self.momentum_modifier = 0.0
        self.p_history = []
        self.num_7pt_tiebreaks = 0
        self.num_10pt_tiebreaks = 0

    def update_momentum(self, winner: str):
        decay_factor = 0.90 
        if winner == 'A':
            self.momentum_modifier = (self.momentum_modifier * decay_factor) + 0.01
        else:
            self.momentum_modifier = (self.momentum_modifier * decay_factor) - 0.01
        self.dt += 1

    def simulate_point(self, server: str) -> str:
        # 1. Base Tug-of-War
        if server == 'A':
            base_p_a = (self.p1_serve + (1.0 - self.p2_return)) / 2.0
        else:
            base_p_a = (self.p1_return + (1.0 - self.p2_serve)) / 2.0

        # 2. Dual Fatigue Calculation (Exp decays from 1.0 down toward 0.0)
        f_A = math.exp(-self.lam_A * self.dt)
        f_B = math.exp(-self.lam_B * self.dt)

        # 3. The Subtle Shift: Compare their exhaustion
        # If A is fresher, diff is positive. If B is fresher, diff is negative.
        fatigue_diff = f_A - f_B 
        
        # Max stamina penalty is capped at a 10% swing in probability
        fatigue_modifier = fatigue_diff * 0.10 

        # 4. Apply modifiers linearly to avoid catastrophic normalization collapse
        current_pa = base_p_a + fatigue_modifier + self.momentum_modifier
        
        # Cap to prevent impossible math
        current_pa = max(0.10, min(0.90, current_pa)) 
        
        self.p_history.append(current_pa)
        
        rand_val = random.random()
        winner = 'A' if rand_val < current_pa else 'B'
        
        self.update_momentum(winner)
        return winner

    def simulate_game(self, server: str) -> str:
        pts_A = 0
        pts_B = 0
        while True:
            winner = self.simulate_point(server)
            if winner == 'A': pts_A += 1
            else: pts_B += 1
                
            if pts_A >= 4 and pts_A - pts_B >= 2: return 'A'
            if pts_B >= 4 and pts_B - pts_A >= 2: return 'B'

    def simulate_tiebreak(self, first_server: str, points_to_win: int) -> str:
        pts_A = 0
        pts_B = 0
        current_server = first_server
        points_played = 0
        
        while True:
            winner = self.simulate_point(current_server)
            if winner == 'A': pts_A += 1
            else: pts_B += 1
                
            if pts_A >= points_to_win and pts_A - pts_B >= 2: return 'A'
            if pts_B >= points_to_win and pts_B - pts_A >= 2: return 'B'
                
            points_played += 1
            if points_played % 2 == 1:
                current_server = 'B' if current_server == 'A' else 'A'

    def simulate_set(self, first_server: str, is_fifth_set: bool) -> tuple[str, str]:
        games_A = 0
        games_B = 0
        current_server = first_server
        
        while True:
            if games_A == 6 and games_B == 6:
                points_to_win = 10 if is_fifth_set else 7
                if is_fifth_set: self.num_10pt_tiebreaks += 1
                else: self.num_7pt_tiebreaks += 1
                
                winner = self.simulate_tiebreak(current_server, points_to_win)
                next_server = 'B' if current_server == 'A' else 'A'
                return (winner, next_server)
                
            winner = self.simulate_game(current_server)
            if winner == 'A': games_A += 1
            else: games_B += 1
                
            current_server = 'B' if current_server == 'A' else 'A'
            
            if games_A >= 6 and games_A - games_B >= 2: return ('A', current_server)
            if games_B >= 6 and games_B - games_A >= 2: return ('B', current_server)

    def simulate_match(self) -> tuple[str, int, int]:
        sets_A = 0
        sets_B = 0
        current_server = 'A'
        
        for set_num in range(1, 6):
            is_fifth_set = (set_num == 5)
            winner, next_server = self.simulate_set(current_server, is_fifth_set)
            
            if winner == 'A': sets_A += 1
            else: sets_B += 1
                
            current_server = next_server
                
            if sets_A == 3: return ('A', sets_A, sets_B)
            if sets_B == 3: return ('B', sets_A, sets_B)
                
        return ('B', sets_A, sets_B)

# ==========================================
# PHASE 3.5: THE EXTREME SCENARIO STRESS TEST
# ==========================================

def get_closest_stats(database, player_name, target_age, surface):
    if player_name not in database:
        return None, f"Player '{player_name}' not found in database."
        
    ages_dict = database[player_name]["ages"]
    
    if str(target_age) in ages_dict and surface in ages_dict[str(target_age)]:
        return ages_dict[str(target_age)][surface], target_age
        
    available_ages = []
    for age_str, surfaces in ages_dict.items():
        if surface in surfaces:
            available_ages.append(int(age_str))
            
    if not available_ages:
        return None, f"No {surface} data found for '{player_name}' at any age."
        
    closest_age = min(available_ages, key=lambda x: abs(x - target_age))
    return ages_dict[str(closest_age)][surface], closest_age

# ==========================================
# PHASE 3.5: FASTAPI SIMULATION ENDPOINT
# ==========================================

@app.post("/api/simulate")
def run_simulation(req: SimulateRequest):
    p1_stats, actual_age1 = get_closest_stats(database, req.p1_name.lower(), req.p1_age, req.surface)
    p2_stats, actual_age2 = get_closest_stats(database, req.p2_name.lower(), req.p2_age, req.surface)

    if not p1_stats or not p2_stats:
        raise HTTPException(status_code=400, detail="Missing data for this matchup configuration.")

    num_simulations = 10000
    a_wins = 0
    b_wins = 0

    score_A = {0: 0, 1: 0, 2: 0}
    score_B = {0: 0, 1: 0, 2: 0}

    for _ in range(num_simulations):
        simulator = MatchSimulator(
            p1_serve=p1_stats['p_serve'], p1_return=p1_stats['p_return'], p1_age=actual_age1,
            p2_serve=p2_stats['p_serve'], p2_return=p2_stats['p_return'], p2_age=actual_age2
        )
        winner, sets_A, sets_B = simulator.simulate_match()

        if winner == 'A':
            a_wins += 1
            score_A[sets_B] += 1
        else:
            b_wins += 1
            score_B[sets_A] += 1

    p1_win_prob = (a_wins / num_simulations) * 100
    p2_win_prob = (b_wins / num_simulations) * 100

    if p1_win_prob >= p2_win_prob:
        overall_winner = "Player 1"
        win_prob = p1_win_prob
        target_scores = score_A
        total_target_wins = a_wins
    else:
        overall_winner = "Player 2"
        win_prob = p2_win_prob
        target_scores = score_B
        total_target_wins = b_wins

    odds_3_0 = (target_scores[0] / total_target_wins) * 100 if total_target_wins > 0 else 0
    odds_3_1 = (target_scores[1] / total_target_wins) * 100 if total_target_wins > 0 else 0
    odds_3_2 = (target_scores[2] / total_target_wins) * 100 if total_target_wins > 0 else 0

    return {
        "p1_name": req.p1_name.title(),
        "p2_name": req.p2_name.title(),
        "p1_age": actual_age1,
        "p2_age": actual_age2,
        "surface": req.surface,
        "overall_winner": overall_winner,
        "win_prob": round(win_prob, 1),
        "odds_3_0": round(odds_3_0, 1),
        "odds_3_1": round(odds_3_1, 1),
        "odds_3_2": round(odds_3_2, 1),
        "p1_serve": round(p1_stats['p_serve'] * 100, 1),
        "p1_return": round(p1_stats['p_return'] * 100, 1),
        "p2_serve": round(p2_stats['p_serve'] * 100, 1),
        "p2_return": round(p2_stats['p_return'] * 100, 1),
        
        # Flavor Stats
        "p1_flavor": {
            "avg_aces": p1_stats.get("avg_aces", 0),
            "avg_dfs": p1_stats.get("avg_dfs", 0),
            "avg_winners": p1_stats.get("avg_winners", 0),
            "avg_errors": p1_stats.get("avg_errors", 0),
            "bp_conversion_pct": p1_stats.get("bp_conversion_pct", 0)
        },
        "p2_flavor": {
            "avg_aces": p2_stats.get("avg_aces", 0),
            "avg_dfs": p2_stats.get("avg_dfs", 0),
            "avg_winners": p2_stats.get("avg_winners", 0),
            "avg_errors": p2_stats.get("avg_errors", 0),
            "bp_conversion_pct": p2_stats.get("bp_conversion_pct", 0)
        }
    }

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)