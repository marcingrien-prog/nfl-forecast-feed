"""Explain the regular-season forecast using the fitted model and dated context."""

import math
import warnings
from datetime import datetime
from zoneinfo import ZoneInfo

from .analysis_context import context_for
from .model_backtest import COUNTS, FEATURES


MIN_WATCH_PLAYS = 50
MIN_EXPLAINED_SHIFT_PP = 0.3


def _number(value):
    return f"{value:.1f}".replace(".", ",")


def _profile_contributions(model, x, p_model, weight):
    scaler, estimator = model.steps[0][1], model.steps[1][1]
    reference = scaler.mean_.copy()
    reference[0] = x[0, 0]
    p_reference = float(model.predict_proba([reference])[0, 1])
    logit_parts = scaler.transform(x)[0, 1:] * estimator.coef_[0, 1:]
    shift = float(logit_parts.sum())
    slope = (p_model - p_reference) / shift if abs(shift) > 1e-10 else p_model * (1 - p_model)
    groups = {"skuteczność zagrywek": 0.0, "udział podań": 0.0, "liczba zagrywek": 0.0}
    for i, effect in enumerate(logit_parts):
        j = i % (len(FEATURES) + len(COUNTS))
        if j >= len(FEATURES):
            name = "liczba zagrywek"
        elif "success" in FEATURES[j]:
            name = "skuteczność zagrywek"
        else:
            name = "udział podań"
        groups[name] += float(effect) * slope * weight * 100
    change = (p_model - p_reference) * weight * 100
    if not math.isclose(sum(groups.values()), change, abs_tol=1e-7):
        raise ValueError("Profile attribution does not reconstruct the blend")
    return change, groups


def _model_reason(game, ratings, advantage, p_elo, p_final, change, groups):
    home, away = game["home_team"], game["away_team"]
    net = ratings[home] + advantage - ratings[away]
    if abs(net) < 12:
        text = "Elo ocenia siłę obu drużyn podobnie po uwzględnieniu stadionu."
    else:
        leader = home if net > 0 else away
        chance = p_elo if net > 0 else 1 - p_elo
        venue = "po uwzględnieniu przewagi własnego boiska" if advantage else "na neutralnym stadionie"
        text = (f"Elo wskazuje {leader}, bo różnica siły drużyn {venue} wynosi "
                f"około {abs(net):.0f} pkt Elo. To daje {leader} {_number(chance * 100)}% w samym Elo.")
    if abs(change) >= MIN_EXPLAINED_SHIFT_PP:
        beneficiary = home if change > 0 else away
        align = [name for name, effect in groups.items() if effect * change > 0]
        driver = max(align, key=lambda name: abs(groups[name]))
        text += (f" W porównaniu z przeciętnymi profilami przy tym samym Elo dane o zagrywkach "
                 f"podnoszą szansę {beneficiary} o {_number(abs(change))} pkt proc. "
                 f"Największy wkład w tym kierunku ma grupa cech „{driver}”.")
    else:
        text += " Profile zagrywek mają niewielki łączny wpływ przy tym samym Elo."
    if (p_elo - 0.5) * (p_final - 0.5) < 0:
        text += " Pełna prognoza minimalną przewagę przypisuje drugiej drużynie." if abs(p_final - 0.5) < .05 else (
            " Po połączeniu obu składowych pełna prognoza wskazuje drugą drużynę.")
    return text


def _watch(game, group, p_final):
    # Contrast the underdog's early-down attack with the favorite's defense.
    # The rates describe earlier plays against different opponents.
    favorite = "home" if p_final > 0.5 else "away"
    underdog = "away" if favorite == "home" else "home"
    early = group["early_down"]
    own_plays, faced = early[f"{underdog}_off_plays"], early[f"{favorite}_def_plays"]
    if min(own_plays, faced) < MIN_WATCH_PLAYS:
        return None
    attack = early[f"{underdog}_off_success_rate"]
    defense = early[f"{favorite}_def_success_allowed_rate"]
    a, d = game[f"{underdog}_team"], game[f"{favorite}_team"]
    return (f"Zwróć uwagę, czy atak {a} zdoła ograniczyć długie trzecie próby. "
            f"Przed kolejką {a} notowało {_number(100 * attack)}% udanych zagrań na pierwszej i drugiej próbie, "
            f"a obrona {d} pozwalała rywalom na {_number(100 * defense)}% w tych samych sytuacjach.")


def build(root, game, group, ratings, home_advantage, model, x, p_elo, p_model,
          p_final, weight, *, now):
    advantage = 0 if game["location"] == "Neutral" else home_advantage
    change, groups = _profile_contributions(model, x, p_model, weight)
    result = {
        "model_reason": _model_reason(game, ratings, advantage, p_elo, p_final, change, groups),
        "profile_delta_home_pp": change,
        "version": "attribution-v1",
    }
    watch = _watch(game, group, p_final)
    if watch:
        result["watch"] = watch
    try:
        kickoff = datetime.fromisoformat(f"{game['gameday']}T{game['gametime']}")
    except (ValueError, KeyError):
        return result
    kickoff = kickoff.replace(tzinfo=ZoneInfo("America/New_York"))
    try:
        context = context_for(root, game["game_id"], now=now, kickoff=kickoff)
    except (OSError, ValueError) as error:
        warnings.warn(f"Skipping curated context for {game['game_id']}: {error}", stacklevel=2)
        context = []
    if context:
        result["context"] = context
    return result

