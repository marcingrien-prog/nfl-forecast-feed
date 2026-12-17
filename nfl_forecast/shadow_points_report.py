"""Paired point scores on forecasts issued before kickoff."""

from statistics import mean


def paired_scorecard(completed):
    result = {"games": len(completed)}
    for label, key in (("baseline", "baseline"), ("candidate", "candidate_points")):
        errors = []
        exact = 0
        for row, home, away in completed:
            values = row[key]
            h, a = values["home_points"], values["away_points"]
            errors.append((h+a-home-away, h-a-home+away))
            exact += int(round(h) == home and round(a) == away)
        result[label] = {"total_mae": mean(abs(x[0]) for x in errors) if errors else None,
                         "margin_mae": mean(abs(x[1]) for x in errors) if errors else None,
                         "total_bias": mean(x[0] for x in errors) if errors else None,
                         "margin_bias": mean(x[1] for x in errors) if errors else None,
                         "exact_rounded_scores": exact}
    return result

