"""Build data/stats/brief.json, the data behind the coach brief (brief.html).

Reads the CSV files written by vlr_stats.py and keeps, for every team and
season, the few numbers a coach can act on: pistol rounds, buy rounds, maps and
vetoes. Every rate is stored as [wins, attempts], so the page can always show
the sample size.

    python coach_brief.py            # rebuild data/stats/brief.json
    python coach_brief.py --check    # fail if the committed file is out of date
"""

import argparse
import csv
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATS = ROOT / "data" / "stats"
OUTPUT = STATS / "brief.json"
YEARS = ("2023", "2024", "2025", "2026")

MIN_SAMPLE = 30  # rounds needed before a rate is compared with the average
POOL_MATCHES = 15  # latest matches with a veto that define the current map pool
MAP_PRIOR = 100  # rounds of a 50% team mixed into every map record
RECENT = 5
SIDES = {"atk": "def", "def": "atk"}
# signal -> (label, buys of the team, buys of the opponent)
BUYS = {
    "full_full": ("Full buy against full buy", "full", "full"),
    "full_half": ("Full buy against half buy", "full", "half"),
    "half_full": ("Half buy against full buy", "half", "full"),
}
SIGNALS = {
    "atk_pistol": "Attack pistols",
    "def_pistol": "Defence pistols",
    "after_win": "Round after a won pistol",
    "after_loss": "Round after a lost pistol",
    **{key: value[0] for key, value in BUYS.items()},
}


def read(year, name):
    with open(STATS / year / f"{name}.csv", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def interval(wins, total, z=1.96):
    """95% Wilson interval for wins out of total."""
    if not total:
        return 0.0, 1.0
    p = wins / total
    scale = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / scale
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / scale
    return centre - half, centre + half


def evidence(wins, total, average):
    """'clear' when the interval excludes the average, 'open' when it does not."""
    if total < MIN_SAMPLE:
        return "few"
    low, high = interval(wins, total)
    return "clear" if average < low or average > high else "open"


def round_side(row, team):
    """Side played by team ('1' or '2') in one round."""
    won = row["winner"] == team
    return row["winner_side"] if won else SIDES[row["winner_side"]]


def add(pair, won):
    pair[0] += bool(won)
    pair[1] += 1


def new_team():
    return {
        "matches": [0, 0],
        "signals": {key: [0, 0] for key in SIGNALS},
        "maps": defaultdict(lambda: {"maps": [0, 0], "atk": [0, 0], "def": [0, 0], "rounds": [0, 0], "pick": 0, "ban": 0}),
        "vetoes": 0,
        "recent": [],
    }


def count_rounds(teams, matches, maps, rounds):
    """Add pistol, follow-up and buy rounds to every team's signals."""
    by_key = {(row["game_id"], int(row["round"])): row for row in rounds}
    game_match = {row["game_id"]: matches[row["match_id"]] for row in maps}
    for (game, number), row in by_key.items():
        match = game_match[game]
        for team, other in (("1", "2"), ("2", "1")):
            signals = teams[match[f"team{team}_id"]]["signals"]
            won = row["winner"] == team
            if number in (1, 13):
                add(signals[f"{round_side(row, team)}_pistol"], won)
                following = by_key.get((game, number + 1))
                if following:
                    add(signals["after_win" if won else "after_loss"], following["winner"] == team)
                continue
            for key, (_, mine, theirs) in BUYS.items():
                if row[f"team{team}_buy"] == mine and row[f"team{other}_buy"] == theirs:
                    add(signals[key], won)


def count_maps(teams, matches, maps):
    for row in maps:
        match = matches[row["match_id"]]
        for team, other in (("1", "2"), ("2", "1")):
            entry = teams[match[f"team{team}_id"]]["maps"][row["map"]]
            add(entry["maps"], row["winner"] == team)
            entry["rounds"][0] += int(row[f"score{team}"])
            entry["rounds"][1] += int(row["score1"]) + int(row["score2"])
            for side, against in SIDES.items():
                won, lost = int(row[f"team{team}_{side}"] or 0), int(row[f"team{other}_{against}"] or 0)
                entry[side][0] += won
                entry[side][1] += won + lost


def count_vetoes(teams, matches, vetoes):
    seen = set()
    for row in vetoes:
        if row["team"] not in ("1", "2"):
            continue
        team = matches[row["match_id"]][f"team{row['team']}_id"]
        teams[team]["maps"][row["map"]][row["action"]] += 1
        seen.add((row["match_id"], team))
    for _, team in seen:
        teams[team]["vetoes"] += 1


def map_pool(matches, vetoes):
    """Maps in the vetoes of the latest matches of the season."""
    listed = defaultdict(set)
    for row in vetoes:
        listed[row["match_id"]].add(row["map"])
    latest = sorted(listed, key=lambda key: matches[key]["start_utc"])[-POOL_MATCHES:]
    return sorted(set().union(*(listed[key] for key in latest))) if latest else []


def rank_low(teams, signal, team):
    """(place from the bottom, teams compared) among teams with enough rounds."""
    rates = {key: value["signals"][signal] for key, value in teams.items()}
    rates = {key: won / total for key, (won, total) in rates.items() if total >= MIN_SAMPLE}
    if team not in rates:
        return None
    return [1 + sum(rate < rates[team] for rate in rates.values()), len(rates)]


def build_season(year):
    matches = {row["match_id"]: row for row in read(year, "matches")}
    maps, rounds, vetoes = read(year, "maps"), read(year, "rounds"), read(year, "vetoes")
    teams = defaultdict(new_team)
    names = {}
    for match in sorted(matches.values(), key=lambda row: row["start_utc"]):
        for team, other in (("1", "2"), ("2", "1")):
            key = match[f"team{team}_id"]
            names[key] = {"name": match[f"team{team}"], "tag": match[f"team{team}_tag"]}
            add(teams[key]["matches"], match["winner"] == team)
            teams[key]["recent"].append({
                "date": match["start_utc"][:10], "vs": match[f"team{other}_id"],
                "score": f"{match[f'score{team}']}-{match[f'score{other}']}",
                "won": match["winner"] == team, "url": match["url"],
            })
    count_rounds(teams, matches, maps, rounds)
    count_maps(teams, matches, maps)
    count_vetoes(teams, matches, vetoes)

    average = {}
    for signal in SIGNALS:
        won = sum(team["signals"][signal][0] for team in teams.values())
        total = sum(team["signals"][signal][1] for team in teams.values())
        average[signal] = round(won / total, 4) if total else None

    result = {}
    for key, team in teams.items():
        signals = {}
        for signal, (won, total) in team["signals"].items():
            low, high = interval(won, total)
            signals[signal] = {
                "n": [won, total], "ci": [round(low, 4), round(high, 4)],
                "evidence": evidence(won, total, average[signal]) if average[signal] is not None else "few",
                "rank": rank_low(teams, signal, key),
            }
        result[key] = {**names[key], "matches": team["matches"], "vetoes": team["vetoes"], "signals": signals,
                       "maps": {name: team["maps"][name] for name in sorted(team["maps"])},
                       "recent": team["recent"][::-1][:RECENT]}
    return {
        "from": min(row["start_utc"] for row in matches.values())[:10],
        "to": max(row["start_utc"] for row in matches.values())[:10],
        "matches": len(matches), "pool": map_pool(matches, vetoes), "average": average,
        "teams": {key: result[key] for key in sorted(result, key=lambda key: result[key]["name"].lower())},
    }


def map_strength(won, total):
    """Share of rounds won on a map, pulled towards 50% when there is little data."""
    return (won + MAP_PRIOR / 2) / (total + MAP_PRIOR)


def backtest(years=YEARS):
    """How often the map lean named the winner, using only earlier matches of the season."""
    result = [0, 0]
    for year in years:
        matches = {row["match_id"]: row for row in read(year, "matches")}
        games = defaultdict(list)
        for row in read(year, "maps"):
            games[row["match_id"]].append(row)
        record = defaultdict(lambda: [0, 0])
        for key in sorted(games, key=lambda key: (matches[key]["start_utc"], key)):
            one, two = matches[key]["team1_id"], matches[key]["team2_id"]
            for row in games[key]:
                lean = map_strength(*record[one, row["map"]]) - map_strength(*record[two, row["map"]])
                if lean:
                    add(result, (lean > 0) == (row["winner"] == "1"))
            for row in games[key]:
                first, second = int(row["score1"]), int(row["score2"])
                for team, won in ((one, first), (two, second)):
                    record[team, row["map"]][0] += won
                    record[team, row["map"]][1] += first + second
    return result


def build():
    seasons = {year: build_season(year) for year in YEARS}
    latest = [signal["evidence"] for team in seasons[YEARS[-1]]["teams"].values() for signal in team["signals"].values()]
    return {
        "compared": [latest.count("clear"), len(latest) - latest.count("few")],
        "signals": SIGNALS, "min_sample": MIN_SAMPLE, "map_prior": MAP_PRIOR,
        "backtest": {"years": [YEARS[0], YEARS[-1]], "n": backtest()},
        "seasons": seasons,
    }


def render(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=False) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="fail if brief.json is out of date")
    args = parser.parse_args(argv)
    text = render(build())
    if args.check:
        current = OUTPUT.read_text(encoding="utf-8") if OUTPUT.exists() else ""
        if current != text:
            print("data/stats/brief.json is out of date: run python coach_brief.py", file=sys.stderr)
            return 1
        print("data/stats/brief.json is up to date")
        return 0
    OUTPUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {OUTPUT.relative_to(ROOT)} ({len(text) // 1024} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
