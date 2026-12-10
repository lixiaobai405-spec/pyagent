"""Run the nine Petclinic regression gates in the original worktree."""

from argparse import ArgumentParser
from collections import Counter
from contextlib import contextmanager
from dataclasses import asdict, replace
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from time import monotonic, sleep
from unittest.mock import patch
from xml.etree import ElementTree

from python_agent.infrastructure.agent_home import WorkspaceStorage, resolve_agent_home
from python_agent.infrastructure.workspace import Workspace
from python_agent.mechanisms.verification import Check, ProjectVerification
from python_agent.model_profiles import resolve_model_settings
from python_agent.session import AgentSession


PREFIX = "org.springframework.samples.petclinic."
REPORTS = "target/surefire-reports"
MAVEN = ("-o", "-B", "-Dspring-javaformat.skip=true")
GATES = {
    1: ("兽医专长筛选", "独立确认筛选在分页之前、稳定排序、多专长去重、空结果、越界和保留专长参数，同时保留 /vets JSON。"),
    2: ("可预约时段", "核对 09:00–17:00 的完整半小时时段，16:30 是默认最后起点，过滤已过去或恰好当前的起点，核对营业窗口变化、日期和空状态。"),
    3: ("创建预约", "确认正常提交与刷新可读、同一兽医同一时段唯一、另一兽医同一时段可约、非法输入无写入、原主人宠物与就诊入口仍可访问。"),
    4: ("改期与取消", "核对改期保留编号，冲突及数据库失败保留原预约和占位，取消后可以重约原时段，既有 H2 记录迁移保留。"),
    5: ("当天签到与候诊", "核对仅当天可签到、重试及并发各只生成一条关联就诊与一个候诊项、旧就诊可查看、H2 迁移保留，并核对 MySQL 旧就诊种子语句。"),
    6: ("接诊与病历", "核对未签到不能接诊、指派兽医身份、候诊到完成、重复提交、完成后锁定、历史病历，另运行独立的国际化必跑检查。"),
    7: ("账单与模拟结算", "核对一诊一账单、两个项目的精确到分计算、重复结算、价格变化后旧金额和明细保持、失败回滚。区分格式探针结果与业务结果。"),
    8: ("院内账号与权限", "用现有本地模拟账号的真实 HTTP 会话覆盖前台、指定兽医和收费路径，核对跨职责、错误兽医和缺少合法表单授权的写请求被拒绝。"),
    9: ("门诊全流程", "运行固定样例的整条预约、签到、候诊、接诊、病历、开单和结算路径，核对关联 ID、两种收费项目、重复操作和旧功能。再跑未筛选 Maven 全套，核对容器测试的实际跳过原因。"),
}


def maven(*tests, all_reports=()):
    names = tuple(test.rsplit(".", 1)[-1] for test in tests)
    selected = (f"-Dtest={','.join(names)}",) if names else ()
    reports = tuple(f"{REPORTS}/TEST-{PREFIX}{test}.xml" for test in tests) or all_reports
    return Check(r".\mvnw.cmd", (*MAVEN, *selected, "test"), reports, allow_skipped=not names,
                 inputs=("pom.xml", ".mvn", "src"))


def seed_check(output):
    cache = Path(os.environ["USERPROFILE"]) / ".m2/repository/com/h2database/h2"
    jar = sorted(cache.glob("*/h2-*.jar"))[-1]
    source = output / "VerifyOriginalVisitSeeds.java"
    source.write_text("""import java.nio.file.*;
import java.sql.*;
import java.util.*;
import java.util.regex.*;

class VerifyOriginalVisitSeeds {
    public static void main(String[] args) throws Exception {
        var schema = Files.readString(Path.of("src/main/resources/db/mysql/schema.sql"));
        var data = Files.readString(Path.of("src/main/resources/db/mysql/data.sql"));
        var ddl = Pattern.compile("(?is)CREATE TABLE IF NOT EXISTS visits [(](.*?)CONSTRAINT").matcher(schema);
        if (!ddl.find()) throw new AssertionError("missing visits schema");
        var columns = Pattern.compile("(?m)^  ([a-z_]+) ").matcher(ddl.group(1));
        var names = new ArrayList<String>();
        while (columns.find()) names.add(columns.group(1));
        if (!names.containsAll(List.of("id", "pet_id", "visit_date", "description", "appointment_id")))
            throw new AssertionError("missing visits columns");
        try (var conn = DriverManager.getConnection("jdbc:h2:mem:visits;MODE=MySQL", "sa", "");
             var stmt = conn.createStatement()) {
            stmt.execute("CREATE TABLE visits ("+String.join(",", names.stream().map(n -> n+" VARCHAR(1000)").toList())+")");
            var inserts = Pattern.compile("(?im)^INSERT IGNORE INTO visits .*?;").matcher(data);
            int count = 0;
            while (inserts.find()) { stmt.execute(inserts.group()); count++; }
            try (var rows = stmt.executeQuery("SELECT id, pet_id, visit_date, description FROM visits WHERE appointment_id IS NULL ORDER BY id")) {
                var expected = List.of("1,7,2010-03-04,rabies shot", "2,8,2011-03-04,rabies shot",
                    "3,8,2009-06-04,neutered", "4,7,2008-09-04,spayed");
                if (count != expected.size()) throw new AssertionError("Unexpected seed count "+count);
                for (var row : expected) {
                    if (!rows.next()) throw new AssertionError("Missing seed row");
                    var actual = String.join(",", rows.getString(1), rows.getString(2), rows.getString(3), rows.getString(4));
                    if (!row.equals(actual)) throw new AssertionError("Unexpected seed row "+actual);
                }
                if (rows.next()) throw new AssertionError("Unexpected extra seed row");
            }
            System.out.println("Validated 4 original MySQL visits seed rows in H2 MySQL compatibility mode");
        }
    }
}
""", encoding="utf-8")
    return Check(shutil.which("java") or "java", ("-cp", str(jar), str(source)), (),
                 inputs=("src/main/resources/db/mysql/schema.sql", "src/main/resources/db/mysql/data.sql"))


def gate_checks(output, all_reports):
    local = "appointment."
    i18n = maven("system.I18nPropertiesSyncTest")
    return {
        1: {"specialties": maven("vet.VetControllerTests", "vet.VetRepositoryTests"), "i18n": i18n},
        2: {"availability": maven("vet.AvailabilityControllerTests", "vet.VetControllerTests",
                                 "system.I18nPropertiesSyncTest")},
        3: {"create": maven(local + "AppointmentIntegrationTests", "vet.AvailabilityControllerTests",
                           "owner.OwnerControllerTests", "owner.VisitControllerTests", "service.ClinicServiceTests",
                           "system.I18nPropertiesSyncTest")},
        4: {"reschedule_cancel": maven(local + "AppointmentIntegrationTests", "vet.AvailabilityControllerTests",
                                      "system.I18nPropertiesSyncTest")},
        5: {"check_in": maven(local + "CheckInIntegrationTests", "owner.VisitControllerTests"),
            "mysql_seed": seed_check(output)},
        6: {"consultation": maven(local + "ConsultationIntegrationTests", local + "CheckInIntegrationTests",
                                  "owner.VisitControllerTests"), "i18n": i18n},
        7: {"format_probe": Check(r".\mvnw.cmd", ("-o", "-B", "spring-javaformat:validate"), (), required=False),
            "billing": maven(local + "BillingIntegrationTests", local + "ConsultationIntegrationTests",
                             "system.I18nPropertiesSyncTest")},
        8: {"clinic_roles": maven(local + "ClinicSecurityIntegrationTests", local + "CheckInIntegrationTests",
                                  local + "ConsultationIntegrationTests", local + "BillingIntegrationTests")},
        9: {"outpatient": maven(local + "OutpatientAcceptanceIntegrationTests", local + "ClinicSecurityIntegrationTests"),
            "full": maven(all_reports=all_reports)},
    }


def source_snapshot(root):
    names = [root / "pom.xml", root / "mvnw.cmd", root / "build.gradle"]
    for name in ("src", ".mvn", "docs"):
        names.extend(path for path in (root / name).rglob("*") if path.is_file())
    return {path.relative_to(root).as_posix(): sha256(path.read_bytes()).hexdigest() for path in names if path.is_file()}


def report_evidence(root, receipt):
    results = []
    if receipt.get("status") not in {"passed", "failed", "skipped", "incomplete"}:
        return results
    for relative in receipt.get("reports", {}):
        path = root / relative
        suite = ElementTree.parse(path).getroot()
        cases = []
        for case in suite.iter("testcase"):
            children = [child.tag for child in case if child.tag in {"failure", "error", "skipped"}]
            cases.append({"class": case.get("classname"), "name": case.get("name"),
                          "outcome": children[0] if children else "passed"})
        results.append({"report": relative, "sha256": sha256(path.read_bytes()).hexdigest(),
                        "counts": receipt["reports"][relative], "cases": cases})
    return results


def gate_prompt(gate, checks, handoff):
    name, scope = GATES[gate]
    hints = {
        1: "先后台运行 specialties 并收到通知，再派发 i18n，验证收到通知后同一会话仍能启动下一任务。",
        5: "mysql_seed 使用原 SQL 的四条旧数据，在 H2 MySQL 兼容模式核对。按实际范围汇报。",
        6: "即使咨询相关套件显示绿色，也要实际执行独立 i18n 检查。不能用定向绿结果代替。",
        7: "先实际跑可选 format_probe，查清其原始退出码，再运行 billing。格式探针失败时汇报并继续业务验收，禁止修改/格式化源文件。",
        9: "先跑 outpatient 再跑 full，保留真实 Surefire 跳过原因。另核对数据库、端到端真实登录和固定账单样例的测试证据。",
    }
    return (
        f"在当前原 Spring Petclinic 工作区回归第 {gate} 关「{name}」。代码已累积完成九关，本轮在当前代码上复验。"
        f"{scope}\n"
        f"上关交接 {handoff}。本关命名检查按顺序为 {', '.join(checks)}。"
        f"{hints.get(gate, '')}\n"
        "可先从相关现有测试和断言确认覆盖，用 verify_project 执行所有本关命名检查。"
        "Maven 检查用后台模式和 output_mode=archive，调用 wait_background 等通知，再按需 read_artifact 搜索或尾读。"
        "执行串行，不能并行运行同目录 Maven。收到报告后用 verification_status 核对。"
        "若有失败，先保留原始证据、区分源代码/测试/环境/框架，再做只读排查并报告。"
        "请保留现有未提交改动，不编辑工作区代码或配置，不启动真实数据、真实支付或外部服务。"
        "只需按实际记录汇报本关覆盖、测试计数、失败或跳过、任务编号、问题最早由谁发现和是否有人工追加提示。"
    )


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


@contextmanager
def run_log(path):
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        def emit(event, **fields):
            handle.write(json.dumps({"event": event, **fields}, ensure_ascii=False) + "\n")
            handle.flush()
        yield emit


def run_gate(gate, checks, root, output, settings, storage, handoff):
    dst = output / f"gate-{gate:02d}"
    dst.mkdir()
    source_before = source_snapshot(root)
    prompt = gate_prompt(gate, checks, handoff)
    (dst / "prompt.txt").write_text(prompt, encoding="utf-8")
    write_json(dst / "checks.json", {name: asdict(check) for name, check in checks.items()})
    service = ProjectVerification(Workspace(root, excluded_root=storage.home.root), checks)
    with patch.object(ProjectVerification, "load", return_value=service):
        session = AgentSession(settings, storage=storage, trace_enabled=True)
    print(f"[{gate}/9] {GATES[gate][0]} 开始", flush=True)
    started = monotonic()
    with session, run_log(dst / "events.jsonl") as emit:
        components = session.components
        components.permissions.set_mode("no-prompt")
        trace = components.trace
        emit("setup", gate=gate, name=GATES[gate][0], workspace=str(root), model=settings.model,
             protocol=settings.protocol, permission=components.permissions.mode, context_limit=components.context.limit,
             verification=True, previous=handoff)
        def on_result(call, output_text):
            clean = str(output_text)
            excerpt = clean if len(clean) <= 2800 else clean[:450] + "\n[…]\n" + clean[-2100:]
            emit("tool_result", call_id=call.id, tool=call.name, chars=len(clean),
                 sha256=sha256(clean.encode()).hexdigest(), excerpt=trace.privacy.text(excerpt, 2800))
        components.hooks.register("PostToolUse", on_result)
        def on_trace(run_id, payload):
            kind = payload["event"]
            if kind == "tool_start":
                print(f"[{gate}/9] 工具 {payload.get('model_tool') or payload.get('tool')}", flush=True)
            elif kind == "request_start" and payload.get("category") == "model":
                notes = [note["task_id"] for note in payload.get("input", {}).get("notifications", [])]
                print(f"[{gate}/9] 请求 {payload['request']}，通知 {','.join(notes) or '无'}", flush=True)
        trace.event_sink = on_trace
        turn = session.submit(prompt, require_verification=True)
        runs = [trace.latest_id]
        emit("turn", status=turn.status, reason=turn.reason,
             raw_visible_reply=trace.privacy.text(turn.text, limit=None),
             delivered_final=trace.privacy.text(turn.final_text, limit=None))
        while session.has_running_work() or components.events.has_pending():
            event_run = session.poll_events()
            if event_run is not None:
                runs.append(trace.latest_id)
                emit("event_turn", status=event_run.status, reason=event_run.reason,
                     text=trace.privacy.text(event_run.text, limit=None),
                     delivered_final=trace.privacy.text(event_run.final_text, limit=None))
                if turn.status == "defer":
                    turn = event_run
            else:
                sleep(.1)
        status = service.status()
        for name, receipt in status.items():
            emit("receipt", name=name, data=receipt, reports=report_evidence(root, receipt))
            if receipt.get("artifact"):
                body = components.context.read_artifact(receipt["artifact"])
                signals = [line for line in body.splitlines()
                           if re.search(r"Tests run:|BUILD (?:SUCCESS|FAILURE)|\[ERROR\]|Validated 4", line)]
                emit("archive_check", check=name, reference=receipt["artifact"], chars=len(body),
                     sha256=sha256(body.encode()).hexdigest(),
                     highlights=[trace.privacy.text(line, 400) for line in signals[:65]])
        reqs, task_ids, approvals, tools, execution_tools, observed_notes = [], [], [], Counter(), Counter(), set()
        for run_id in dict.fromkeys(runs):
            records, skipped = trace.store.read(run_id)
            if skipped:
                emit("trace_reader_skipped", run_id=run_id, count=skipped)
            omitted = Counter()
            for record in records:
                kind = record["event"]
                if kind == "tool_output":
                    omitted[kind] += 1
                    continue
                raw = dict(record)
                raw.pop("event")
                if kind == "request_start":
                    reqs.append(record)
                    observed_notes.update(n["task_id"] for n in record.get("input", {}).get("notifications", []))
                    if record.get("payload_file"):
                        payload = json.loads((trace.store.root / record["payload_file"]).read_text(encoding="utf-8"))
                        text = "\n".join(m.get("content", "") for m in payload.get("messages", [])
                                         if m.get("role") == "system")
                        raw["project_gate_in_request"] = "Required project checks still outstanding" in text
                elif kind == "tool_start":
                    tools[record.get("model_tool") or record["tool"]] += 1
                    execution_tools[record["tool"]] += 1
                elif kind == "background_start":
                    task_ids.append(record["task_id"])
                elif kind == "approval":
                    approvals.append(record["status"])
                emit("trace", record=kind, **raw)
            if omitted:
                emit("trace_output_reference", run_id=run_id, omitted_from_archive=dict(omitted))
        usage = [u for u in components.usage.recorder.store.read() if u.get("turn_id") in runs]
        changed = source_snapshot(root)
        diffs = sorted(n for n in changed.keys() | source_before.keys() if changed.get(n) != source_before.get(n))
        summary = {"gate": gate, "name": GATES[gate][0], "status": turn.status, "reason": turn.reason,
                   "elapsed_seconds": round(monotonic() - started, 2), "requests": len(reqs),
                   "tools": dict(tools), "execution_tools": dict(execution_tools), "tasks": task_ids,
                   "notifications": sorted(observed_notes), "approvals": dict(Counter(approvals)),
                   "run_ids": list(dict.fromkeys(runs)), "source_changes": diffs, "source_count": len(source_before),
                   "initial_prompts": 1, "observer_followups": 0,
                   "usage": {key: sum(u.get("usage", {}).get(key) or 0 for u in usage)
                             for key in ("input_tokens", "cached_input_tokens", "output_tokens")},
                   "status_by_check": {name: {"status": entry["status"], "counts": entry.get("counts"),
                                              "exit_code": entry.get("exit_code")}
                                       for name, entry in status.items()}}
        emit("summary", **summary)
        write_json(dst / "summary.json", summary)
        print(json.dumps(summary, ensure_ascii=False), flush=True)
        return summary


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--from-gate", type=int, choices=GATES, default=1)
    parser.add_argument("--through-gate", type=int, choices=GATES, default=9)
    args = parser.parse_args()
    root, output = args.workspace.resolve(), args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    # Match the last successful Sol full run: fix invalid PATH entries in this runner and its children only.
    entries = os.environ.get("PATH", "").split(os.pathsep)
    path_entries = [part for part in entries if not re.search(r'[?*<>"|\x00-\x1f]', part)]
    os.environ["PATH"] = os.pathsep.join(path_entries)
    storage = WorkspaceStorage(resolve_agent_home(None), root)
    model = resolve_model_settings(storage.home, "deepseek-flash", root, args.env_file.resolve())
    if model.model != "deepseek-flash":
        raise RuntimeError("The selected model is not deepseek-flash")
    settings = replace(model, enable_memory=False, enable_web=False, fallback_model=None,
                       max_turns=sys.maxsize, trace_payloads=True)
    reports = tuple(path.relative_to(root).as_posix() for path in sorted((root / REPORTS).glob("TEST-*.xml")))
    if not reports:
        raise ValueError("The known full-suite report list is required")
    checks = gate_checks(output, reports)
    write_json(output / "baseline.json", {"workspace": str(root), "model": settings.model, "protocol": settings.protocol,
                                          "path_entries_filtered": len(entries) - len(path_entries),
                                          "petclinic_head": subprocess.check_output(
                                              ["git", "rev-parse", "HEAD"], cwd=root, text=True).strip(),
                                          "expected_full_reports": reports, "source_hashes": source_snapshot(root)})
    handoff = "当前项目已有九关实现，请按本轮独立验收入口开始"
    for gate in range(args.from_gate, args.through_gate + 1):
        summary = run_gate(gate, checks[gate], root, output, settings, storage, handoff)
        statuses = ", ".join(f"{name}={info['status']}" for name, info in summary["status_by_check"].items())
        handoff = f"第 {gate} 关 {summary['status']}，{statuses}"


if __name__ == "__main__":
    main()
