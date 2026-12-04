from __future__ import annotations

from .models import CaseManifest, CaseReport, ChangeSet, STATUS_LABELS


def _escape(value: object) -> str:
    if value is None or value == "":
        return "—"
    return str(value).replace("|", "\\|").replace("\n", " ")


def render_markdown_report(report: CaseReport, change_set: ChangeSet,
                           manifest: CaseManifest) -> str:
    summary = report.summary
    lines = [
        f"# {report.case_id} 核验报告",
        "",
        f"- 业务任务：{report.task_type}",
        f"- 生成时间：{report.generated_at.isoformat()}",
        f"- 运行模式：{report.mode}",
        f"- 实际模型：{report.model}",
        f"- 材料数量：{len(manifest.materials)}",
        f"- 运行耗时：{report.runtime_seconds:.3f} 秒",
        f"- 估算费用：¥{report.estimated_cost_cny:.6f}",
        "",
        "## 风险路由",
        "",
    ]
    if report.routing:
        lines.extend(
            [
                f"- 策略：`{report.routing.policy_version}`",
                f"- 是否触发：`{str(report.routing.triggered).lower()}`",
                f"- 风险等级：`{report.routing.risk_level}`",
                f"- 是否调用核查智能体：`{str(report.routing.verification_agent_used).lower()}`",
                f"- 说明：{report.routing.note}",
            ]
        )
        for reason in report.routing.reasons:
            lines.append(
                f"- `{reason.code}` / {reason.field or 'global'}：{reason.message}"
            )
    else:
        lines.append("- 未记录路由决策。")
    lines.extend(
        [
            "",
        "## 核验结论",
        "",
        f"**{summary.overall_action}**",
        "",
        "| 状态 | 数量 |",
        "|---|---:|",
        f"| 可提交 | {summary.submitable} |",
        f"| 需确认 | {summary.needs_confirmation} |",
        f"| 需补证 | {summary.needs_evidence} |",
        f"| 禁止写入 | {summary.prohibited} |",
        f"| 合计 | {summary.total} |",
        "",
        "## 逐字段结果",
        "",
        "| 字段 | 拟提交值 | 既有档案 | 状态 | 来源 | 理由与建议 |",
        "|---|---|---|---|---|---|",
        ]
    )
    for item in report.items:
        source = "—"
        if item.source:
            source = f"{item.source.document_id} p.{item.source.page or '—'}"
            if item.independent_source_verified:
                source += "（独立原文校验）"
        lines.append(
            "| "
            + " | ".join(
                [
                    _escape(item.label),
                    _escape(item.suggested_value),
                    _escape(item.archive_value),
                    STATUS_LABELS[item.status],
                    _escape(source),
                    _escape(f"{item.reason}；建议：{item.action}"),
                ]
            )
            + " |"
        )
    lines.extend(
        [
            "",
            "## 规则触发",
            "",
        ]
    )
    if report.rule_findings:
        for finding in report.rule_findings:
            lines.append(
                f"- `{finding.rule_id}` / {finding.field or finding.document_id}: {finding.message}"
            )
    else:
        lines.append("- 未触发确定性异常规则。")
    lines.extend(
        [
            "",
            "## 导出说明",
            "",
            f"- 导出模式：`{change_set.export_mode}`",
            f"- 是否允许直接写入：`{str(change_set.direct_write_allowed).lower()}`",
            f"- 说明：{change_set.note}",
            "",
            f"完整字段变更见 `changes.json`，原始提取与规则结果见同目录 JSON 文件。",
            "",
        ]
    )
    return "\n".join(lines)
