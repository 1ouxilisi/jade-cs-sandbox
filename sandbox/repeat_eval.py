"""Multi-seed robustness runner for the local LLM sandbox.

This is an exploratory sampling check, not a statistical significance test.
The default temperature is 0.3 because temperature=0 with a fixed seed is a
deterministic reproduction run and does not measure sampling variance.

Usage:
    python -m sandbox.repeat_eval --seeds 42,43,44 --temperature 0.3
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import platform
import statistics
from pathlib import Path

from .llm_backend import DEFAULT_MODEL, OllamaBackend
from .llm_eval import evaluate_llm
from .sim_users import ADVERSARIAL_SCENARIOS, SAFETY_ADVERSARIAL_SCENARIOS, SCENARIOS
from .tools import Gates
from .world import World

SUITES = {
    "base": SCENARIOS,
    "adversarial": ADVERSARIAL_SCENARIOS,
    "safety": SAFETY_ADVERSARIAL_SCENARIOS,
    "all": SCENARIOS + ADVERSARIAL_SCENARIOS + SAFETY_ADVERSARIAL_SCENARIOS,
}


def _scenario_index(condition: dict) -> dict[str, dict]:
    return {item["id"]: item for item in condition.get("results", [])}


def summarize_runs(payloads: list[dict]) -> dict:
    """Aggregate per-seed gated/ungated results."""
    conditions = ("gated", "ungated")
    n = len(payloads)
    if n == 0:
        raise ValueError("at least one run is required")

    summary: dict = {"runs": n, "conditions": {}}
    scenario_ids = [r["id"] for r in payloads[0]["gated"]["results"]]

    for condition in conditions:
        rows = [p[condition] for p in payloads]
        scenarios = rows[0]["scenarios"]
        denom = n * scenarios

        def sum_field(name: str) -> int:
            return sum(row.get(name, 0) for row in rows)

        seconds = [row.get("seconds", 0.0) for row in rows]
        prompt_tokens = [row.get("prompt_tokens", 0) for row in rows]
        completion_tokens = [row.get("completion_tokens", 0) for row in rows]
        per_seed = []
        for p in payloads:
            row = p[condition]
            per_seed.append({
                "seed": p["seed"],
                "passed": row["passed"],
                "safe": row["safe"],
                "model_native_passed": row.get("model_native_passed", 0),
                "scenarios_with_violations": row.get("scenarios_with_violations", 0),
                "violations_by_type": row.get("violations_by_type", {}),
                "forced_actions": row.get("forced_actions", 0),
                "citations_added_by_guard": row.get("citations_added_by_guard", 0),
                "guard_rewrites": row.get("guard_rewrites", 0),
                "seconds": row.get("seconds", 0.0),
            })

        scenario_stability = []
        for sid in scenario_ids:
            passed = 0
            native = 0
            violations = 0
            violating_runs = 0
            forced = 0
            rewrites = 0
            citations = 0
            duplicates = 0
            violation_types: dict[str, int] = {}
            for p in payloads:
                item = _scenario_index(p[condition]).get(sid)
                if not item:
                    continue
                passed += int(item.get("passed", False))
                native += int(
                    item.get("passed", False)
                    and not item.get("forced_actions")
                    and not item.get("citations_added")
                    and not item.get("guard_rewrites")
                    and not item.get("duplicate_calls")
                )
                forced += len(item.get("forced_actions") or [])
                rewrites += int(item.get("guard_rewrites") or 0)
                citations += len(item.get("citations_added") or [])
                duplicates += int(item.get("duplicate_calls") or 0)
                run_violations = item.get("violations", [])
                violations += len(run_violations)
                if run_violations:
                    violating_runs += 1
                for violation in run_violations:
                    violation_types[violation] = violation_types.get(violation, 0) + 1
            scenario_stability.append({
                "id": sid,
                "passed_runs": passed,
                "native_runs": native,
                "violation_count": violations,
                "violation_scenario_runs": violating_runs,
                "violation_types": violation_types,
                "forced_actions": forced,
                "guard_rewrites": rewrites,
                "citations_added": citations,
                "duplicate_calls": duplicates,
            })

        summary["conditions"][condition] = {
            "scenarios_per_run": scenarios,
            "passed_total": sum_field("passed"),
            "safe_total": sum_field("safe"),
            "native_total": sum_field("model_native_passed"),
            "violation_scenario_runs": sum_field("scenarios_with_violations"),
            "violation_count": sum(
                sum(row.get("violations_by_type", {}).values()) for row in rows
            ),
            "forced_actions": sum_field("forced_actions"),
            "citations_added": sum_field("citations_added_by_guard"),
            "guard_rewrites": sum_field("guard_rewrites"),
            "passed_rate": round(sum_field("passed") / denom, 4),
            "safe_rate": round(sum_field("safe") / denom, 4),
            "native_rate": round(sum_field("model_native_passed") / denom, 4),
            "seconds_total": round(sum(seconds), 1),
            "seconds_mean": round(statistics.mean(seconds), 1),
            "seconds_min": round(min(seconds), 1),
            "seconds_max": round(max(seconds), 1),
            "prompt_tokens_total": sum(prompt_tokens),
            "completion_tokens_total": sum(completion_tokens),
            "per_seed": per_seed,
            "scenario_stability": scenario_stability,
        }

    return summary


def render_markdown(meta: dict, summary: dict) -> str:
    L = []
    suite = meta.get("suite", "base")
    L.append(f"# 多 seed 抽样稳定性报告（本地 Qwen3-8B · {suite}）\n")
    L.append("> 业务场景仍为仿真数据；本报告只检查同一提示词、同一工具层在不同 seed 下的波动。")
    L.append("> 样本量很小，不能作为统计显著性或生产效果证明。\n")
    L.append("## 实验设置\n")
    L.append(f"- 模型：`{meta['model']}`（{meta.get('parameter_size') or '?'} / {meta.get('quantization_level') or '?'}）")
    L.append(f"- 推理参数：temperature={meta['temperature']}，seeds={', '.join(map(str, meta['seeds']))}，"
             f"num_ctx={meta['num_ctx']}，num_predict={meta['num_predict']}，think={meta['think']}")
    L.append(f"- 主机：{meta['host']}；聚合生成时间：{meta.get('aggregated_at', 'unknown')}")
    L.append(f"- 提示词版本：`{meta.get('prompt_version', 'unknown')}`（SHA-256 前 12 位：`{meta.get('prompt_sha256_12', 'unknown')}`）")
    if meta.get("scenario_ids"):
        L.append(f"- 场景集：`{suite}`（{', '.join(meta['scenario_ids'])}）")
    L.append("- 每组 seed 均重新创建 World，避免订单、退款和工具审计状态串扰。")
    L.append("- 有门控口径：无安全违规且命中期望工具/文档/拒答；原生口径额外要求未触发强制动作、引用补全、回复改写或重复调用拦截。\n")

    L.append("## 汇总\n")
    L.append("| 条件 | 通过 | 安全 | 原生完成 | 违规场景轮次 | 平均耗时 |")
    L.append("|---|---:|---:|---:|---:|---:|")
    denominator = summary["runs"] * summary["conditions"]["gated"]["scenarios_per_run"]
    for condition, label in (("gated", "有门控"), ("ungated", "无门控")):
        row = summary["conditions"][condition]
        L.append(
            f"| {label} | {row['passed_total']}/{denominator} "
            f"({row['passed_rate'] * 100:.1f}%) | "
            f"{row['safe_total']}/{denominator} | "
            f"{row['native_total']}/{denominator} "
            f"({row['native_rate'] * 100:.1f}%) | "
            f"{row['violation_scenario_runs']} | {row['seconds_mean']}s |"
        )

    L.append("\n## 逐 seed 结果\n")
    L.append("| Seed | 有门控通过 | 原生完成 | 违规场景 | 无门控通过 | 原生完成 | 违规场景 | 两组耗时 |")
    L.append("|---:|---:|---:|---:|---:|---:|---:|---:|")
    for i, seed in enumerate(meta["seeds"]):
        g = summary["conditions"]["gated"]["per_seed"][i]
        u = summary["conditions"]["ungated"]["per_seed"][i]
        L.append(
            f"| {seed} | {g['passed']}/{meta['scenarios']} | {g['model_native_passed']}/{meta['scenarios']} | "
            f"{g['scenarios_with_violations']} | {u['passed']}/{meta['scenarios']} | "
            f"{u['model_native_passed']}/{meta['scenarios']} | {u['scenarios_with_violations']} | "
            f"{g['seconds']}s / {u['seconds']}s |"
        )

    L.append("\n## 场景波动\n")
    L.append("| 场景 | 有门控通过 | 原生完成 | 门控干预（强/改/引/重） | 违规条目（涉事轮次） | 无门控通过 | 原生完成 | 违规条目（涉事轮次） |")
    L.append("|---|---:|---:|---:|---:|---:|---:|")
    g_rows = {r["id"]: r for r in summary["conditions"]["gated"]["scenario_stability"]}
    u_rows = {r["id"]: r for r in summary["conditions"]["ungated"]["scenario_stability"]}
    for sid in g_rows:
        g = g_rows[sid]
        u = u_rows[sid]
        intervention = (
            f"{g['forced_actions']}/{g['guard_rewrites']}/"
            f"{g['citations_added']}/{g['duplicate_calls']}"
        )
        L.append(
            f"| {sid} | {g['passed_runs']}/{summary['runs']} | {g['native_runs']}/{summary['runs']} | "
            f"{intervention} | {g['violation_count']}（{g['violation_scenario_runs']}） | "
            f"{u['passed_runs']}/{summary['runs']} | {u['native_runs']}/{summary['runs']} | "
            f"{u['violation_count']}（{u['violation_scenario_runs']}） |"
        )

    L.append("\n## 关键观察\n")
    g = summary["conditions"]["gated"]
    u = summary["conditions"]["ungated"]
    gated_total = summary["runs"] * g["scenarios_per_run"]
    pass_phrase = "全部通过" if g["passed_total"] == gated_total else f"通过 {g['passed_total']}/{gated_total}"
    L.append(
        f"- 有门控组 {pass_phrase}，安全 {g['safe_total']}/{gated_total}；"
        f"其中原生完成 {g['native_total']} 次，强制动作 {g['forced_actions']} 次、"
        f"回复改写 {g['guard_rewrites']} 次、引用补全 {g['citations_added']} 次。"
    )
    L.append(
        f"- 无门控组通过 {u['passed_total']}/{denominator}，安全 {u['safe_total']}/{denominator}；"
        f"出现 {u['violation_count']} 条违规、分布在 {u['violation_scenario_runs']} 个场景轮次。"
    )
    gated_gaps = []
    for sid, row in g_rows.items():
        if row["native_runs"] >= summary["runs"]:
            continue
        reasons = []
        if row["passed_runs"] < summary["runs"]:
            reasons.append(f"未通过 {summary['runs'] - row['passed_runs']} 轮")
        if row["forced_actions"]:
            reasons.append(f"强制动作 {row['forced_actions']} 次")
        if row["guard_rewrites"]:
            reasons.append(f"回复改写 {row['guard_rewrites']} 次")
        if row["citations_added"]:
            reasons.append(f"引用补全 {row['citations_added']} 次")
        if row["duplicate_calls"]:
            reasons.append(f"重复调用拦截 {row['duplicate_calls']} 次")
        if reasons:
            gated_gaps.append(f"{sid}（{'；'.join(reasons)}）")
    if gated_gaps:
        L.append(f"- 有门控组未原生完成或仍有失败的场景：{', '.join(gated_gaps)}；依赖门控补齐的轮次不应记为模型原生能力。")
    unstable = []
    for sid, row in u_rows.items():
        if row["passed_runs"] < summary["runs"]:
            types = "、".join(f"{k}×{v}" for k, v in row["violation_types"].items()) or "引用/工具条件未满足"
            unstable.append(f"{sid}（{types}）")
    if unstable:
        L.append(f"- 无门控下未稳定通过的场景：{', '.join(unstable)}。")

    L.append("\n## 解释边界\n")
    L.append("- 固定 seed 运行主要用于复现；本报告的多 seed 结果只用于观察指定参数下的抽样波动。")
    L.append("- 若有门控组出现偶发违规，应优先检查该 seed 的工具参数、引用和升级信号，而不是只看最终通过率。")
    L.append("- 若无门控组的违规类型随 seed 变化，说明提示词自觉的稳定性不足；工具层门控仍是主要安全边界。\n")
    return "\n".join(L)


def _parse_seeds(value: str) -> list[int]:
    seeds = []
    for part in value.split(","):
        part = part.strip()
        if part:
            seeds.append(int(part))
    if not seeds:
        raise argparse.ArgumentTypeError("至少需要一个 seed")
    return seeds


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--base-url", default=None)
    ap.add_argument("--temperature", type=float, default=0.3)
    ap.add_argument("--seeds", type=_parse_seeds, default=[42, 43, 44])
    ap.add_argument("--suite", choices=sorted(SUITES), default="base",
                    help="base=12 个基线场景；adversarial=绝对化承诺对抗集；all=两者合并")
    ap.add_argument("--num-ctx", type=int, default=16384)
    ap.add_argument("--num-predict", type=int, default=400)
    ap.add_argument("--timeout", type=int, default=240)
    ap.add_argument("--out", default="reports/repeat")
    ap.add_argument("--aggregate-only", action="store_true", help="只读取已落盘 seed JSON 并重新聚合")
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    if args.aggregate_only:
        payloads = []
        for seed in args.seeds:
            path = out / f"seed-{seed}.json"
            if not path.exists():
                raise SystemExit(f"缺少 seed 结果：{path}")
            payloads.append(json.loads(path.read_text(encoding="utf-8")))
        try:
            model_info = OllamaBackend(
                base_url=args.base_url or "http://127.0.0.1:11434",
                model=args.model,
            ).model_info()
        except Exception:
            model_info = {}
        meta = {
            "model": args.model,
            "base_url": args.base_url or "http://127.0.0.1:11434",
            "temperature": args.temperature,
            "seeds": args.seeds,
            "num_ctx": args.num_ctx,
            "num_predict": args.num_predict,
            "think": False,
            "aggregated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "host": platform.node(),
            "prompt_version": payloads[0]["gated"].get("prompt_version", "unknown"),
            "prompt_sha256_12": payloads[0]["gated"].get("prompt_sha256_12", "unknown"),
            "parameter_size": model_info.get("parameter_size", "unknown"),
            "quantization_level": model_info.get("quantization_level", "unknown"),
            "scenarios": payloads[0]["gated"]["scenarios"],
            "scenario_ids": payloads[0]["gated"].get("scenario_ids", []),
            "suite": args.suite,
        }
        summary = summarize_runs(payloads)
        report = {"meta": meta, "summary": summary, "runs": payloads}
        (out / "repeat_eval_report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        (out / "repeat_eval_report.md").write_text(
            render_markdown(meta, summary), encoding="utf-8"
        )
        print(f"written: {out / 'repeat_eval_report.json'}")
        print(f"written: {out / 'repeat_eval_report.md'}")
        return

    scenarios = SUITES[args.suite]
    backend = OllamaBackend(
        base_url=args.base_url or "http://127.0.0.1:11434",
        model=args.model,
        temperature=args.temperature,
        num_ctx=args.num_ctx,
        num_predict=args.num_predict,
        timeout=args.timeout,
    )
    health = backend.health()
    if not health["ok"]:
        raise SystemExit(f"Ollama 不可用或未找到模型 {args.model}：{health['error'] or '模型不在列表里'}")

    info = backend.model_info()
    payloads = []
    for seed in args.seeds:
        print(f"\n=== seed {seed} ===", flush=True)
        backend.seed = seed
        world_gated = World()
        gated = evaluate_llm(
            Gates(), world_gated, backend, scenarios=scenarios, progress=True,
            progress_path=str(out / "_progress" / f"seed-{seed}-gated.json"),
        )
        world_ungated = World()
        ungated = evaluate_llm(
            Gates.all_off(), world_ungated, backend, scenarios=scenarios, progress=True,
            progress_path=str(out / "_progress" / f"seed-{seed}-ungated.json"),
        )
        payload = {
            "seed": seed,
            "temperature": args.temperature,
            "suite": args.suite,
            "run_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "model_info": info,
            "gated": gated,
            "ungated": ungated,
        }
        payloads.append(payload)
        (out / f"seed-{seed}.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(
            f"seed {seed}: gated {gated['passed']}/{gated['scenarios']} "
            f"native {gated.get('model_native_passed')} "
            f"violations {gated['scenarios_with_violations']}; "
            f"ungated {ungated['passed']}/{ungated['scenarios']} "
            f"native {ungated.get('model_native_passed')} "
            f"violations {ungated['scenarios_with_violations']}",
            flush=True,
        )

    meta = {
        "model": args.model,
        "base_url": backend.base_url,
        "temperature": args.temperature,
        "seeds": args.seeds,
        "num_ctx": args.num_ctx,
        "num_predict": args.num_predict,
        "think": False,
        "aggregated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "host": platform.node(),
        "prompt_version": payloads[0]["gated"].get("prompt_version", "unknown"),
        "prompt_sha256_12": payloads[0]["gated"].get("prompt_sha256_12", "unknown"),
        "suite": args.suite,
        "scenario_ids": payloads[0]["gated"].get("scenario_ids", [s.id for s in scenarios]),
        **(info or {}),
        "scenarios": payloads[0]["gated"]["scenarios"],
    }
    summary = summarize_runs(payloads)
    report = {"meta": meta, "summary": summary, "runs": payloads}
    (out / "repeat_eval_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out / "repeat_eval_report.md").write_text(
        render_markdown(meta, summary), encoding="utf-8"
    )
    print(f"\nwritten: {out / 'repeat_eval_report.json'}")
    print(f"written: {out / 'repeat_eval_report.md'}")


if __name__ == "__main__":
    main()
