"""Command line.

  tune-experiment                         start the app
  tune-experiment analyze <session> …     (re)analyse recorded sessions → <session>/results/
  tune-experiment simulate [-p protocol] [-o outdir] [--reps N]
                                  run a whole protocol with the simulated device,
                                  as fast as possible (for trying analyses / tests)
"""
from __future__ import annotations

import argparse
import sys


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tune-experiment", description="TUNE-experiment")
    sub = ap.add_subparsers(dest="cmd")
    a = sub.add_parser("analyze", help="記録フォルダを解析して results/ に保存")
    a.add_argument("sessions", nargs="+")
    s = sub.add_parser("simulate", help="デモ信号でプロトコルを最後まで高速に実行")
    s.add_argument("-p", "--protocol", help="プロトコル YAML（省略時は食品の例）")
    s.add_argument("-o", "--out", default="data", help="保存先フォルダ")
    s.add_argument("--reps", type=int, help="繰り返し回数を上書き")
    s.add_argument("--seed", type=int, default=0)
    s.add_argument("--participant", default="SIM")
    args = ap.parse_args(argv)

    if args.cmd == "analyze":
        from .analysis import analyze_session
        for f in args.sessions:
            _, results, summary = analyze_session(f)
            print(f"{f}: {len(results)} 試行を解析 → {f}/results/  (n = {summary.n_trials})")
        return 0
    if args.cmd == "simulate":
        from .simulate import run_simulated
        folder = run_simulated(args.protocol, args.out, reps=args.reps, seed=args.seed, participant=args.participant)
        print(f"記録: {folder}")
        from .analysis import analyze_session
        analyze_session(folder)
        print(f"解析: {folder}/results/")
        return 0
    from .gui.app import run
    return run()


if __name__ == "__main__":
    sys.exit(main())
