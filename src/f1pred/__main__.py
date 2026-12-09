"""CLI entry point: python -m f1pred <command>."""
import argparse

from f1pred import config
from f1pred.features import FEATURE_SETS, FEATURES


def main() -> None:
    parser = argparse.ArgumentParser(prog="f1pred")
    sub = parser.add_subparsers(dest="command", required=True)

    p_fetch = sub.add_parser("fetch", help="Download session data (no telemetry) to data/raw")
    p_fetch.add_argument("--seasons", type=int, nargs="+", default=config.seasons(),
                         help="Fetched in the order given; default is newest first")
    p_fetch.add_argument("--rounds", type=int, nargs="+", help="Only these round numbers")
    p_fetch.add_argument("--dry-run", action="store_true", help="Only the first 2 events per season")
    p_fetch.add_argument("--keep-cache", action="store_true", help="Do not delete FastF1 cache after each event")

    sub.add_parser("build", help="Combine raw parquet into data/processed")

    p_back = sub.add_parser("backtest", help="Walk-forward backtest vs grid baseline")
    p_back.add_argument("--season", type=int, help="Default: latest season with results")
    p_back.add_argument("--start-round", type=int, default=4)
    p_back.add_argument("--features", nargs="+", choices=list(FEATURE_SETS),
                        help="Compare feature sets side by side")
    p_back.add_argument("--probabilities", action="store_true", help="Also report win/podium calibration")

    p_pred = sub.add_parser("predict", help="Predict a race after qualifying")
    p_pred.add_argument("season", type=int)
    p_pred.add_argument("event", help="Round number or event name, e.g. Singapore")
    p_pred.add_argument("--no-refresh", action="store_true", help="Skip fetch/build")
    p_pred.add_argument("--penalty", nargs="+", metavar="DRIVER=PLACES", help="Grid place penalties, e.g. VER=5 NOR=3")
    p_pred.add_argument("--pitlane", nargs="+", metavar="DRIVER", help="Pit lane starters, e.g. STR")
    p_pred.add_argument("--grid", nargs="+", metavar="DRIVER=SLOT", help="Exact starting slots, e.g. RUS=19")
    p_pred.add_argument("--backfill", action="store_true",
                        help="Allow predicting a race that already has a result (not counted by score)")

    p_sprint = sub.add_parser("sprint", help="Predict a sprint after sprint qualifying")
    p_sprint.add_argument("season", type=int)
    p_sprint.add_argument("event", help="Round number or event name, e.g. Miami")
    p_sprint.add_argument("--no-refresh", action="store_true", help="Skip fetch/build")
    p_sprint.add_argument("--backfill", action="store_true", help="Allow a sprint that already has a result")

    p_sback = sub.add_parser("sprint-backtest", help="Walk-forward sprint backtest: race model, sprint-only, grid")
    p_sback.add_argument("--seasons", type=int, nargs="+", default=[2023, 2024, 2025, 2026])

    p_quali = sub.add_parser("quali", help="Predict qualifying after the last practice session")
    p_quali.add_argument("season", type=int)
    p_quali.add_argument("event", help="Round number or event name, e.g. Miami")
    p_quali.add_argument("--no-refresh", action="store_true", help="Skip fetch/build")
    p_quali.add_argument("--backfill", action="store_true", help="Allow a session that already has a result")

    p_qback = sub.add_parser("quali-backtest", help="Walk-forward qualifying backtest: model vs practice order")
    p_qback.add_argument("--seasons", type=int, nargs="+", default=[2024, 2025, 2026])

    p_week = sub.add_parser("weekend", help="Fetch, build, predict and report a race in one go")
    p_week.add_argument("season", type=int)
    p_week.add_argument("event", help="Round number or event name, e.g. 16")
    p_week.add_argument("--penalty", nargs="+", metavar="DRIVER=PLACES", help="Grid place penalties, e.g. VER=5 NOR=3")
    p_week.add_argument("--pitlane", nargs="+", metavar="DRIVER", help="Pit lane starters, e.g. STR")
    p_week.add_argument("--grid", nargs="+", metavar="DRIVER=SLOT", help="Exact starting slots, e.g. RUS=19")
    p_week.add_argument("--wait", type=int, default=0, metavar="MINUTES",
                        help="Keep retrying every 5 min for up to this long if qualifying isn't out yet")

    p_next = sub.add_parser("next", help="Run whatever this race weekend needs next (predict, regrid or score)")
    p_next.add_argument("--season", type=int, help="Default: this year")
    p_next.add_argument("--wait", type=int, default=0, metavar="MINUTES",
                        help="When predicting, keep retrying every 5 min for up to this long if qualifying isn't out")
    p_next.add_argument("--penalty", nargs="+", metavar="DRIVER=PLACES", help="Grid place penalties, e.g. VER=5 NOR=3")
    p_next.add_argument("--pitlane", nargs="+", metavar="DRIVER", help="Pit lane starters, e.g. STR")
    p_next.add_argument("--grid", nargs="+", metavar="DRIVER=SLOT", help="Exact starting slots, e.g. RUS=19")
    p_next.add_argument("--publish", action="store_true", help="Commit and push site/ afterwards (only on main)")
    p_next.add_argument("--notify", action="store_true", help="Windows toast when a step finishes or fails")
    p_next.add_argument("--log", metavar="PATH", help="Append all output to this file, for scheduled runs")

    p_report = sub.add_parser("report", help="Build a shareable HTML page from a saved prediction")
    p_report.add_argument("season", type=int)
    p_report.add_argument("round", type=int)

    p_season = sub.add_parser("season", help="Build a season scorecard page from every scored prediction")
    p_season.add_argument("season", type=int)

    sub.add_parser("site", help="Build the static website from every saved prediction into site/")

    p_market = sub.add_parser("market", help="Save Polymarket winner odds from an hour before each race")
    p_market.add_argument("season", type=int)
    p_market.add_argument("--rounds", type=int, nargs="+", help="Only these round numbers")
    p_market.add_argument("--refresh", action="store_true", help="Re-download rounds already saved")

    p_score = sub.add_parser("score",help="Score saved predictions against race results")
    p_score.add_argument("--season", type=int)
    p_score.add_argument("--refresh", action="store_true", help="Fetch results for predicted races first")
    p_score.add_argument("--include-backfilled", action="store_true", help="Also score predictions made after the race")

    args = parser.parse_args()

    if args.command == "score":
        from f1pred import score
        from f1pred.web import build as web
        card = score.run(args.season, args.refresh, args.include_backfilled)
        if not card.empty and not args.include_backfilled:
            web.build_site()

    if args.command == "build":
        from f1pred import build
        build.run()

    if args.command == "report":
        from f1pred import report
        report.run(args.season, args.round)

    if args.command == "season":
        from f1pred import season
        season.run(args.season)

    if args.command == "site":
        from f1pred.web import build as web
        web.build_site()

    if args.command == "backtest":
        from f1pred import build, evaluate
        from f1pred.features import build_features
        feats = build_features(*build.load_processed())
        season = args.season or int(feats.loc[feats["FinishPosition"].notna(), "Season"].max())
        if args.features:
            print(evaluate.compare(feats, season, args.start_round, args.features).round(3).to_string())
        else:
            results = evaluate.backtest(feats, season, args.start_round)
            print(results.round(3).to_string(index=False))
            print("\n" + evaluate.summarize(results).to_string())

        if args.probabilities:
            import pandas as pd

            from f1pred import probabilities
            indices = evaluate.season_race_indices(feats, season, args.start_round)
            done = feats.loc[feats["FinishPosition"].notna() & (feats["RaceIdx"] < indices[0]), "RaceIdx"]
            warmup = [int(i) for i in sorted(done.unique()) if i >= 3][-probabilities.CALIBRATION_WINDOW:]
            per_race = {}
            sets = {n: FEATURE_SETS[n] for n in args.features} if args.features else {"default": FEATURES}
            for name, features in sets.items():
                races = list(evaluate.walk_forward(feats, warmup + indices, features))
                per_race[name] = probabilities.race_metrics(
                    probabilities.rolling_probabilities(races, feats, warmup=len(warmup)))
            print("\nProbability calibration (walk-forward):")
            print(pd.DataFrame({n: m.mean() for n, m in per_race.items()}).round(3).to_string())
            base, *others = per_race
            if others:
                noise = {n: probabilities.paired_bootstrap(
                    per_race[n]["WinnerLogLoss"] - per_race[base]["WinnerLogLoss"]) for n in others}
                print(f"\nWinner log loss vs {base} per race (95% paired bootstrap):")
                print(pd.DataFrame(noise).T.round(3).to_string())

    if args.command == "predict":
        from f1pred import predict
        predict.run(args.season, args.event, refresh=not args.no_refresh,
                    penalties=predict.parse_penalties(args.penalty), pitlane=args.pitlane,
                    backfill=args.backfill, slots=predict.parse_penalties(args.grid))

    if args.command == "sprint":
        from f1pred import sprint
        sprint.run(args.season, args.event, refresh=not args.no_refresh, backfill=args.backfill)

    if args.command == "sprint-backtest":
        from f1pred import build, sprint
        from f1pred.features import build_features
        feats = build_features(*build.load_processed())
        results = sprint.backtest(feats, sprint.sprint_rows(feats), args.seasons)
        means, noise = sprint.summarize(results)
        print(f"{len(results['grid'])} sprints, means per sprint:")
        print(means.round(3).to_string())
        print("\nDifference vs sprint grid, lower is better (95% paired bootstrap):")
        print(noise.round(3).to_string())

    if args.command == "quali":
        from f1pred import quali
        quali.run(args.season, args.event, refresh=not args.no_refresh, backfill=args.backfill)

    if args.command == "quali-backtest":
        from f1pred import build, quali
        from f1pred.features import build_features
        rows = quali.quali_rows(build_features(*build.load_processed()))
        means, noise = quali.summarize(quali.backtest(rows, args.seasons))
        print("Means per session:")
        print(means.round(3).to_string())
        print("\nDifference vs practice order, lower is better (95% paired bootstrap):")
        print(noise.round(3).to_string())

    if args.command == "weekend":
        from f1pred import predict, weekend
        weekend.run(args.season, args.event, penalties=predict.parse_penalties(args.penalty), pitlane=args.pitlane,
                    wait_minutes=args.wait, slots=predict.parse_penalties(args.grid))

    if args.command == "next":
        from f1pred import predict, runner
        runner.run(args.season, args.wait, publish_site=args.publish, log=args.log,
                   penalties=predict.parse_penalties(args.penalty), pitlane=args.pitlane,
                   slots=predict.parse_penalties(args.grid), notify_me=args.notify)

    if args.command == "market":
        from f1pred import market
        market.run(args.season, args.rounds, args.refresh)

    if args.command == "fetch":
        from f1pred import fetch
        fetch.run(
            seasons=args.seasons,
            max_events=2 if args.dry_run else None,
            rounds=args.rounds,
            keep_cache=args.keep_cache,
        )


if __name__ == "__main__":
    main()
