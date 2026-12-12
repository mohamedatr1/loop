"""Loop CLI. Exit codes: 0 ok, 1 check/gate failed, 2 connection/usage error."""
from __future__ import annotations
import argparse, json, os, sys
import httpx
import yaml


def _client(args):
    return httpx.Client(base_url=args.base_url.rstrip("/"), timeout=30,
                        headers={"Authorization": f"Bearer {args.api_key}"} if args.api_key else {})


def _emit(args, data, code=0):
    print(json.dumps(data, indent=2, default=str) if args.json else _human(data))
    return code


def _human(data) -> str:
    if isinstance(data, dict):
        lines = []
        for k, v in data.items():
            lines.append(f"{k}: {v if not isinstance(v, (dict, list)) else json.dumps(v, default=str)}")
        return "\n".join(lines)
    return str(data)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="loop", description="Loop — agent testing, replay & reliability CLI")
    p.add_argument("--base-url", default=os.environ.get("LOOP_BASE_URL", "http://localhost:8000"))
    p.add_argument("--api-key", default=os.environ.get("LOOP_API_KEY", ""))
    p.add_argument("--project", default=os.environ.get("LOOP_PROJECT_ID", ""))
    p.add_argument("--json", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("doctor", help="check backend health/readiness")
    sp = sub.add_parser("projects"); sp.add_subparsers(dest="sub", required=True).add_parser("list")
    sd = sub.add_parser("datasets"); sd.add_subparsers(dest="sub", required=True).add_parser("list")

    se = sub.add_parser("eval", help="run evaluations"); se_sub = se.add_subparsers(dest="sub", required=True)
    ev = se_sub.add_parser("run"); ev.add_argument("--dataset-version", required=True); ev.add_argument("--execution", action="append", required=True); ev.add_argument("--evaluator", action="append", default=[])

    sr = sub.add_parser("replay", help="replay executions"); sr_sub = sr.add_subparsers(dest="sub", required=True)
    rshow = sr_sub.add_parser("show"); rshow.add_argument("replay_id")
    rrun = sr_sub.add_parser("run"); rrun.add_argument("execution_id"); rrun.add_argument("--mode", default="recorded", choices=["recorded", "live"]); rrun.add_argument("--config", default="{}"); rrun.add_argument("--approved", action="store_true")

    sc = sub.add_parser("compare"); sc.add_argument("baseline"); sc.add_argument("candidate")

    sg = sub.add_parser("gate", help="run quality gate"); sg_sub = sg.add_subparsers(dest="sub", required=True)
    gr = sg_sub.add_parser("run"); gr.add_argument("--config", required=True, help="path to loop-gate.yaml"); gr.add_argument("--candidate-run", required=True); gr.add_argument("--baseline-run", default=None)

    st = sub.add_parser("retention"); st_sub = st.add_subparsers(dest="sub", required=True)
    rt = st_sub.add_parser("run"); rt.add_argument("--dry-run", action="store_true")

    sb = sub.add_parser("backup", help="logical backup/restore (uses DATABASE_URL directly, no server needed)")
    sb_sub = sb.add_subparsers(dest="sub", required=True)
    bc = sb_sub.add_parser("create"); bc.add_argument("--file", required=True)
    br = sb_sub.add_parser("restore"); br.add_argument("--file", required=True)

    args = p.parse_args(argv)
    proj = args.project
    if args.cmd == "backup":
        try:
            import json as _json
            from .db import make_engine
            from .backup import backup_to_file, restore_all
            engine = make_engine()
            if args.sub == "create":
                return _emit(args, backup_to_file(engine, args.file), 0)
            data = _json.load(open(args.file))
            return _emit(args, {"restored": restore_all(engine, data)}, 0)
        except Exception as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
    try:
        if args.cmd == "doctor":
            with _client(args) as c:
                h = c.get("/health"); r = c.get("/ready")
                out = {"health": h.json() if h.status_code == 200 else {"status_code": h.status_code},
                       "ready": r.json() if r.status_code == 200 else {"status_code": r.status_code, "body": r.text[:200]}}
            ok = h.status_code == 200 and r.status_code == 200
            return _emit(args, out, 0 if ok else 2)
        with _client(args) as c:
            if args.cmd == "projects":
                r = c.get("/v1/projects")
                return _emit(args, r.json(), 0 if r.status_code == 200 else 2)
            if not proj:
                print("error: --project (or LOOP_PROJECT_ID) required", file=sys.stderr); return 2
            if args.cmd == "datasets":
                r = c.get(f"/v1/projects/{proj}/datasets")
                return _emit(args, r.json(), 0 if r.status_code == 200 else 2)
            if args.cmd == "eval":
                evaluators = []
                for e in (args.evaluator or []):
                    name, _, cfg = e.partition(":")
                    evaluators.append({"type": name, "config": json.loads(cfg) if cfg else {}})
                if not evaluators:
                    evaluators = [{"type": "exact_match", "config": {}}]
                r = c.post(f"/v1/projects/{proj}/evaluations/run", json={
                    "dataset_version_id": args.dataset_version, "execution_ids": args.execution, "evaluators": evaluators})
                return _emit(args, r.json(), 0 if r.status_code == 201 else 2)
            if args.cmd == "replay" and args.sub == "show":
                r = c.get(f"/v1/projects/{proj}/replays/{args.replay_id}")
                return _emit(args, r.json(), 0 if r.status_code == 200 else 2)
            if args.cmd == "replay" and args.sub == "run":
                r = c.post(f"/v1/projects/{proj}/replays", json={
                    "execution_id": args.execution_id, "mode": args.mode,
                    "config": json.loads(args.config), "approved": args.approved})
                return _emit(args, r.json(), 0 if r.status_code == 201 else 2)
            if args.cmd == "compare":
                r = c.post(f"/v1/projects/{proj}/compare", json={
                    "baseline_execution_id": args.baseline, "candidate_execution_id": args.candidate})
                return _emit(args, r.json(), 0 if r.status_code == 201 else 2)
            if args.cmd == "gate":
                cfg = yaml.safe_load(open(args.config)) or {}
                r = c.post(f"/v1/projects/{proj}/gates/run", json={
                    "config": cfg.get("gate", cfg), "candidate_run_id": args.candidate_run, "baseline_run_id": args.baseline_run})
                data = r.json()
                if r.status_code != 200:
                    return _emit(args, data, 2)
                return _emit(args, data, 0 if data.get("passed") else 1)
            if args.cmd == "retention":
                r = c.post(f"/v1/projects/{proj}/retention/run", json={"dry_run": args.dry_run})
                return _emit(args, r.json(), 0 if r.status_code == 200 else 2)
    except Exception as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    sys.exit(main())
