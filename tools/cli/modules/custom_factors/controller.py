"""Custom factors home-module CLI controller."""

from __future__ import annotations

import json
import ast
import os
import re
from typing import Any

import click

from tools.cli.core.context import client_from_config
from tools.cli.core.errors import friendly_errors
from tools.cli.factor_library_access import require_user_factor_library_write
from tools.cli.factor_subject_refs import split_owner_qualified_factor_family
from tools.cli.modules.custom_factors.factor_library import factor_library
from tools.cli.table import render_table


@factor_library.command("operators")
@click.option("--group", "group_filter", default="", help="只显示某个算子组 key。")
@click.option("--json", "as_json", is_flag=True, help="输出机器可读 JSON。")
@friendly_errors
def factor_expr_operators(group_filter: str, as_json: bool) -> None:
    """列出后端注册的 FactorExpr 算子，供因子工作区编写源码时参考。"""
    import json

    payload = client_from_config().factor_expr_operators()
    groups = payload.get("groups") or []
    if group_filter:
        groups = [group for group in groups if str(group.get("key") or "") == group_filter]
    if as_json:
        click.echo(json.dumps({"groups": groups}, ensure_ascii=False, indent=2))
        return
    if not groups:
        click.echo("暂无 FactorExpr 算子")
        return
    for group in groups:
        key = str(group.get("key") or "")
        label = str(group.get("label") or key)
        operators = list(group.get("operators") or [])
        more = list(group.get("more_operators") or [])
        click.echo(f"{label} ({key})")
        rows = []
        for operator in [*operators, *more]:
            rows.append(
                (
                    operator.get("key") or "",
                    operator.get("label") or "",
                    operator.get("symbol") or "",
                    operator.get("arity") if operator.get("arity") is not None else "",
                    operator.get("desc") or "",
                )
            )
        for line in render_table(
            ("key", "名称", "符号", "入参", "说明"),
            rows,
            indent="  ",
            max_widths=(22, 14, 10, 6, 58),
        ):
            click.echo(line)


@factor_library.command("describe")
@click.argument("factor_family")
@click.option(
    "--source",
    "source_mode",
    type=click.Choice(["auto", "custom", "public"]),
    default="auto",
    show_default=True,
    help="因子来源解析模式。",
)
@click.option("--owner-username", default="", help="custom 因子的 owner；默认当前登录用户。")
@click.option("--include-subordinates", is_flag=True, help="允许从下级用户可见因子中解析。")
@click.option("--source-code/--no-source-code", default=False, help="是否输出源码。")
@click.option("--debug-graph/--no-debug-graph", default=False, help="兼容调试：输出后端残留 graph JSON。")
@click.option("--json", "as_json", is_flag=True, help="输出机器可读 JSON。")
@friendly_errors
def describe_factor(
    factor_family: str,
    source_mode: str,
    owner_username: str,
    include_subordinates: bool,
    source_code: bool,
    debug_graph: bool,
    as_json: bool,
) -> None:
    """返回某个因子家族的源码摘要、参数和 FactorExpr 算子树。"""
    import json

    client = client_from_config()
    qualified_owner, lookup_family = _split_owner_qualified_factor_ref(
        factor_family
    )
    requested_owner = owner_username or qualified_owner or ""
    factor = _resolve_factor_from_catalog(
        client.custom_factor_catalog(
            include_subordinates=(
                include_subordinates or bool(requested_owner)
            )
        ),
        lookup_family,
        source_mode=source_mode,
        owner_username=requested_owner,
    )
    current_username = str(factor.pop("_current_username", "") or "")
    factor_owner = str(
        factor.get("owner_username") or requested_owner or ""
    )
    cross_owner = bool(
        not factor.get("is_public")
        and factor_owner
        and current_username
        and factor_owner != current_username
    )
    if source_code and cross_owner:
        raise click.ClickException(
            "跨账号登记因子只授权执行，不授权读取源码或数学表达式"
        )
    validation_payload: dict[str, Any]
    if factor.get("is_public"):
        validation_payload = {"is_public": True, "factor_name": factor.get("name") or factor_family}
    elif cross_owner:
        validation_payload = {}
    else:
        validation_payload = {
            "factor_id": factor.get("id") or lookup_family,
            "owner_username": factor_owner,
        }
    validation = (
        client.validate_factor_expr(validation_payload)
        if validation_payload else {}
    )
    if validation.get("valid") is False:
        raise click.ClickException(str(validation.get("error") or "因子表达式解析失败"))
    payload = {
        "factor": {
            "id": factor.get("id") or "",
            "name": factor.get("name") or factor_family,
            "source": "public" if factor.get("is_public") else "custom",
            "owner_username": factor_owner,
            "source_access": not cross_owner,
            "chinese_name": factor.get("chinese_name") or validation.get("desc") or "",
            "description": factor.get("description") or validation.get("description") or "",
            "params": validation.get("params") or factor.get("params") or [],
        },
        "tree_repr": validation.get("tree_repr") or factor.get("tree_repr") or "",
        "column_refs": validation.get("column_refs") or [],
        "operator_keys": _operator_keys_from_tree(validation.get("tree_repr") or factor.get("tree_repr") or ""),
    }
    payload["source_checks"] = _source_tree_checks(
        str(factor.get("source_code") or ""),
        str(payload["tree_repr"] or ""),
        payload["operator_keys"],
    )
    if source_code:
        payload["source_code"] = factor.get("source_code") or ""
    if debug_graph and validation.get("visual_graph") is not None:
        payload["debug_graph"] = validation.get("visual_graph")
    if as_json:
        click.echo(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    _print_factor_description(payload, include_source=source_code, include_debug_graph=debug_graph)


@factor_library.command("family-delete")
@click.option(
    "--kind", type=click.Choice(("custom", "public")), default="custom",
    show_default=True,
    help="custom = 用户因子库；public = 公共因子家族（需要超级管理员）。",
)
@click.argument("alias")
@friendly_errors
def factor_family_delete(kind: str, alias: str) -> None:
    """从因子库移除一个因子家族（工作区同步不传播删除，此命令走平台接口）。"""
    require_user_factor_library_write()
    value = client_from_config().delete_factor_family(kind, alias)
    click.echo(json.dumps(value, ensure_ascii=False, indent=2))


@factor_library.group("workspace")
def workspace() -> None:
    """Synchronize the user factor workspace or explain research Git collaboration."""


@workspace.group("user")
def user_workspace() -> None:
    """Synchronize the database-backed user factor workspace."""


@user_workspace.command("download")
@click.option("--json", "as_json", is_flag=True, help="输出机器可读 JSON。")
@friendly_errors
def download_user_workspace(as_json: bool) -> None:
    """Refresh the download branch from the database factor library."""
    require_user_factor_library_write()
    result = client_from_config().sync_factor_workspace(branch_mode="force")
    if as_json:
        click.echo(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        _print_workspace_action("下载同步", result)


@user_workspace.command("upload")
@click.option("--json", "as_json", is_flag=True, help="输出机器可读 JSON。")
@friendly_errors
def upload_user_workspace(as_json: bool) -> None:
    """Refresh, merge with conflict checks, then write upload back to the database."""
    require_user_factor_library_write()
    client = client_from_config()
    downloaded = client.sync_factor_workspace(branch_mode="force")
    merged = client.merge_factor_workspace_download()
    uploaded = client.push_factor_workspace(branch_mode="auto")
    result = {"download": downloaded, "merge": merged, "upload": uploaded}
    if as_json:
        click.echo(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        _print_workspace_action("上传入库", uploaded)


@workspace.command("profile")
@click.argument("profile_id")
def profile_workspace_guidance(profile_id: str) -> None:
    """Explain ordinary Git collaboration for one research identity worktree."""
    branch = f"agent/{profile_id}"
    click.echo(f"研究身份工作区分支: {branch}")
    click.echo("在该 worktree 中使用普通 Git 编辑并提交因子家族源码。")
    click.echo("发布时由用户工作区依次执行：")
    click.echo("  1. 从数据库刷新 download 分支")
    click.echo("  2. 合并 download 到 upload，并解决冲突")
    click.echo(f"  3. 合并已提交的 {branch} 到 upload，并解决冲突")
    click.echo("  4. 将 upload 写回数据库因子库")
    click.echo("TradeResearch 不提供另一套 Profile Git 命令。")


def _resolve_factor_from_catalog(
    payload: dict[str, Any],
    factor_family: str,
    *,
    source_mode: str,
    owner_username: str = "",
) -> dict[str, Any]:
    needle = factor_family.strip()
    if not needle:
        raise click.ClickException("因子家族不能为空")

    pools: list[dict[str, Any]] = []
    if source_mode in {"auto", "custom"}:
        pools.extend(dict(item, is_public=False) for item in payload.get("custom_factors") or [])
    if source_mode in {"auto", "public"}:
        pools.extend(dict(item, is_public=True) for item in payload.get("public_factors") or [])
    matches = [
        item
        for item in pools
        if needle in {
            str(item.get("id") or ""),
            str(item.get("name") or ""),
            str(item.get("factor_family") or ""),
        }
        and (
            not owner_username
            or str(item.get("owner_username") or "") == owner_username
        )
    ]
    if not matches:
        raise click.ClickException(f"找不到因子家族: {factor_family}")
    return dict(
        matches[0],
        _current_username=str(payload.get("current_username") or ""),
    )


def _split_owner_qualified_factor_ref(
    factor_family: str,
) -> tuple[str, str]:
    owner, family = split_owner_qualified_factor_family(factor_family)
    return ("" if owner in {None, "public"} else owner), family


def _operator_keys_from_tree(tree_repr: str) -> list[str]:
    text = str(tree_repr or "").lower()
    keys: list[str] = []
    for key in _SOURCE_TOKEN_TO_TREE_KEYS:
        if key.lower() in text:
            keys.append(key)
    return keys


def _print_factor_description(payload: dict[str, Any], *, include_source: bool, include_debug_graph: bool) -> None:
    factor = payload.get("factor") or {}
    click.echo(f"因子家族: {factor.get('name') or factor.get('id')}")
    click.echo(f"来源: {factor.get('source')}")
    if factor.get("owner_username"):
        click.echo(f"owner: {factor.get('owner_username')}")
    if factor.get("chinese_name"):
        click.echo(f"中文名: {factor.get('chinese_name')}")
    if factor.get("description"):
        click.echo(f"说明: {factor.get('description')}")
    params = factor.get("params") or []
    if params:
        click.echo("参数:")
        for line in render_table(
            ("alias", "类型", "默认值"),
            [
                (
                    item.get("alias") or item.get("name") or "",
                    item.get("type") or item.get("param_type") or "",
                    item.get("default") if item.get("default") is not None else item.get("default_value", ""),
                )
                for item in params
            ],
            indent="  ",
            max_widths=(18, 18, 24),
        ):
            click.echo(line)
    keys = payload.get("operator_keys") or []
    click.echo("算子: " + (", ".join(keys) if keys else "未解析到算子"))
    columns = payload.get("column_refs") or []
    click.echo("固定数据列: " + (", ".join(columns) if columns else "无"))
    tree = payload.get("tree_repr") or ""
    if tree:
        click.echo("算子树:")
        for line in str(tree).splitlines():
            click.echo("  " + line)
    checks = payload.get("source_checks") or {}
    if checks:
        click.echo("源码/算子树核查:")
        click.echo("  源码关键 token: " + (", ".join(checks.get("source_tokens") or []) or "无"))
        click.echo("  树中算子: " + (", ".join(checks.get("tree_tokens") or []) or "无"))
        missing = checks.get("missing_in_tree") or []
        click.echo("  结果: " + ("通过" if not missing and checks.get("has_tree") else "需要人工核查"))
        if missing:
            click.echo("  源码出现但树中未体现: " + ", ".join(missing))
    if include_source and payload.get("source_code"):
        click.echo("源码:")
        click.echo(str(payload.get("source_code") or ""))
    if include_debug_graph and payload.get("debug_graph") is not None:
        import json

        click.echo("debug_graph:")
        click.echo(json.dumps(payload.get("debug_graph"), ensure_ascii=False, indent=2))


_SOURCE_TOKEN_TO_TREE_KEYS = {
    "rolling_mean": {"rolling_mean"},
    "rolling_std": {"rolling_std"},
    "rolling_min": {"rolling_min"},
    "rolling_max": {"rolling_max"},
    "rolling_var": {"rolling_var"},
    "rolling_sum": {"rolling_sum"},
    "rolling_ema": {"rolling_ema"},
    "rolling_corr": {"rolling_corr"},
    "rolling_skew": {"rolling_skew"},
    "rolling_median": {"rolling_median"},
    "rolling_quantile": {"rolling_quantile"},
    "rolling_mad": {"rolling_mad"},
    "rolling_linreg_slope": {"rolling_linreg_slope"},
    "rolling_linreg_r2": {"rolling_linreg_r2"},
    "rolling_linreg_tstat": {"rolling_linreg_tstat"},
    "rolling_linreg_resid_std": {"rolling_linreg_resid_std"},
    "rolling_argmax": {"rolling_argmax"},
    "rolling_argmin": {"rolling_argmin"},
    "shift": {"shift"},
    "delta": {"delta", "sub"},
    "cs_rank": {"cs_rank", "cs_rank_masked"},
    "cs_ordinal_rank": {"cs_ordinal_rank_asc", "cs_ordinal_rank_desc"},
    "cs_zscore": {"cs_zscore"},
    "cs_spearman": {"cs_spearman"},
    "cs_corr": {"cs_corr"},
    "term_spread": {"term_spread"},
    "term_ratio": {"term_ratio"},
    "term_slope": {"term_slope"},
    "expr_max": {"expr_max", "max"},
    "expr_min": {"expr_min", "min"},
    "where": {"where"},
    "log": {"log"},
    "abs": {"abs"},
    "sqrt": {"sqrt"},
    "sign": {"sign"},
    "neg": {"neg"},
}


def _source_tree_checks(source: str, tree_repr: str, operator_keys: list[str]) -> dict[str, Any]:
    source_tokens = _source_operator_tokens(source)
    tree_tokens = set(operator_keys)
    tree_text = tree_repr.lower()
    missing: list[str] = []
    for token in source_tokens:
        expected = _SOURCE_TOKEN_TO_TREE_KEYS.get(token, {token})
        if not any(key in tree_tokens or key.lower() in tree_text for key in expected):
            missing.append(token)
    return {
        "has_source": bool(source.strip()),
        "has_tree": bool(tree_repr.strip() or operator_keys),
        "source_tokens": source_tokens,
        "tree_tokens": operator_keys,
        "missing_in_tree": missing,
        "ok": bool(tree_repr.strip() or operator_keys) and not missing,
    }


def _source_operator_tokens(source: str) -> list[str]:
    tokens: list[str] = []
    seen: set[str] = set()
    rolling_method_to_token = {
        "mean": "rolling_mean",
        "std": "rolling_std",
        "min": "rolling_min",
        "max": "rolling_max",
        "var": "rolling_var",
        "sum": "rolling_sum",
        "ema": "rolling_ema",
        "corr": "rolling_corr",
        "skew": "rolling_skew",
        "median": "rolling_median",
        "quantile": "rolling_quantile",
        "mad": "rolling_mad",
        "linreg_slope": "rolling_linreg_slope",
        "linreg_r2": "rolling_linreg_r2",
        "linreg_tstat": "rolling_linreg_tstat",
        "linreg_resid_std": "rolling_linreg_resid_std",
        "argmax": "rolling_argmax",
        "argmin": "rolling_argmin",
    }

    def is_rolling_builder(node: ast.AST) -> bool:
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            return False
        if node.func.attr == "rolling":
            return True
        if node.func.attr in {"truncate", "semantics"}:
            return is_rolling_builder(node.func.value)
        return False

    try:
        syntax = ast.parse(source)
    except SyntaxError:
        syntax = None
    if syntax is not None:
        for node in ast.walk(syntax):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in rolling_method_to_token
                and is_rolling_builder(node.func.value)
            ):
                seen.add(rolling_method_to_token[node.func.attr])

    for token in _SOURCE_TOKEN_TO_TREE_KEYS:
        if token.startswith("rolling_"):
            continue
        if re.search(rf"(?<![A-Za-z0-9_]){re.escape(token)}\s*\(", source):
            seen.add(token)
    tokens.extend(token for token in _SOURCE_TOKEN_TO_TREE_KEYS if token in seen)
    # Unary minus can be normalized away by FactorFamily, so it is intentionally
    # checked only when explicit .neg() is used.
    return tokens


def _family_source_id(source_code: str) -> str:
    import re as _re

    match = _re.search(r"^\s*class\s+(\w+)\s*\(", source_code, _re.MULTILINE)
    if not match:
        raise click.ClickException("源码中未找到 class 定义")
    return match.group(1)


def _current_username(client: Any) -> str:
    """尽力取当前用户名；取不到就返回空串（镜像步骤会因此不写文件并说明原因）。"""
    for holder in (client, getattr(client, "session", None)):
        if holder is None:
            continue
        for attribute in ("username", "user", "account", "owner_ref"):
            value = getattr(holder, attribute, None)
            if isinstance(value, str) and value:
                return value
    return ""


def mirror_family_source_to_workspace(username: str, factor_id: str, source_code: str) -> dict[str, Any]:
    """把已入库的家族源码镜像进**合法**的工作区；不合格则不写，并说明原因。

    远端因子库是权威，工作区只是镜像；打包客户端只写已登记且归属当前
    用户的 canonical factor repository，默认目录**不得**被静默创建。
    工作区里若已有同名但内容不同的旧文件，下一步 ``workspace user upload`` 会把旧
    版本覆盖回库，因此必须告警并给出刷新命令。
    """
    from tools.cli.release.factor_workspace_mirror import (
        existing_client_factor_workspace,
    )

    root = existing_client_factor_workspace(username)
    if not root:
        return {"mirrored": False, "reason": "未显式配置工作区（默认目录不镜像）"}
    target = os.path.join(str(root), "custom_factors", f"{factor_id}.py")
    previous = None
    if os.path.isfile(target):
        with open(target, "r", encoding="utf-8") as handle:
            previous = handle.read()
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, "w", encoding="utf-8") as handle:
        handle.write(source_code)
    diverged = previous is not None and previous != source_code
    return {
        "mirrored": True,
        "path": target,
        "workspace_root": str(root),
        "overwrote_divergent": diverged,
        "refresh_hint": "traderesearch factor-library workspace user download",
    }


def _print_family_write(payload: dict[str, Any]) -> None:
    click.echo(f"入库: {payload.get('factor_id')}（{'成功' if payload.get('stored') else '未写入'}）")
    if payload.get("stored_error"):
        click.echo(f"原因: {payload.get('stored_error')}")
    mirror = payload.get("mirror") or {}
    if mirror.get("mirrored"):
        click.echo(f"工作区镜像: {mirror.get('path')}")
        click.echo(f"工作区根: {mirror.get('workspace_root')}")
        if mirror.get("overwrote_divergent"):
            click.echo("注意: 工作区原有同名文件内容不同，已按库内容覆盖")
            click.echo(f"如需从库刷新整个工作区: {mirror.get('refresh_hint')}")
    else:
        click.echo(f"工作区镜像: 未写入（{mirror.get('reason')}）")


@factor_library.command("family-write")
@click.option("--file", "source_file", required=True, type=click.Path(exists=True, dir_okay=False))
@click.option("--chinese-name", default="")
@click.option("--description", default="")
@click.option("--category", default="自编")
@click.option("--json", "as_json", is_flag=True)
def family_write(source_file: str, chinese_name: str, description: str, category: str, as_json: bool) -> None:
    """把一个因子家族源码写入因子库（直接写库），并按平台规则镜像进合法工作区。"""
    with open(source_file, "r", encoding="utf-8") as handle:
        source_code = handle.read()
    factor_id = _family_source_id(source_code)
    payload: dict[str, Any] = {"factor_id": factor_id, "stored": False}
    try:
        client = client_from_config()
        client.create_custom_factor(
            source_code=source_code,
            chinese_name=chinese_name,
            description=description,
            category=category,
        )
        payload["stored"] = True
    except Exception as error:  # 入库失败时不做任何工作区写入
        payload["stored_error"] = f"{type(error).__name__}: {str(error)[:200]}"
    if payload["stored"]:
        username = _current_username(client)
        payload["mirror"] = (
            mirror_family_source_to_workspace(username, factor_id, source_code)
            if username else {"mirrored": False, "reason": "无法确定当前用户，未写入工作区"}
        )
    if as_json:
        click.echo(json.dumps(payload, ensure_ascii=False, indent=1))
        return
    _print_family_write(payload)


def _print_workspace_action(action: str, payload: dict[str, Any]) -> None:
    click.echo(f"{action}完成")
    # 同步是否被跳过必须打出来：只打印计数时，「更新 0」既可能是「无差异」也可能是
    # 「根本没执行」，调用方无法区分（此前正是这一点把诊断引向错误方向）。
    if payload.get("skipped"):
        click.echo("跳过: 本次未写入数据库")
    if payload.get("skip_reason"):
        click.echo(f"原因: {payload.get('skip_reason')}")
    if payload.get("current_branch") or payload.get("auto_sync_branch"):
        click.echo(
            "分支判定: 当前=%s 自动同步=%s"
            % (payload.get("current_branch") or "-", payload.get("auto_sync_branch") or "-")
        )
    if payload.get("workspace_root"):
        click.echo(f"workspace: {payload.get('workspace_root')}")
    if payload.get("git_selected_branch"):
        click.echo(f"分支: {payload.get('git_selected_branch')}")
    for key, label in (
        ("custom_factor_count", "自定义因子"),
        ("public_factor_count", "公共因子"),
        ("updated_custom_count", "更新自定义因子"),
        ("updated_public_count", "更新公共因子"),
    ):
        if key in payload:
            click.echo(f"{label}: {payload.get(key)}")
    for key, label in (
        ("touched_files", "写入文件"),
        ("removed_files", "移除文件"),
        ("cleared_files", "清理文件"),
    ):
        values = payload.get(key) or []
        if values:
            click.echo(f"{label}:")
            for value in values:
                click.echo(f"  - {value}")
    if payload.get("skipped"):
        click.echo(f"已跳过: {payload.get('skip_reason') or ''}")


def factor_line(factor: dict[str, Any], *, default_family: str = "", default_product_group: str = "") -> str:
    alias = factor.get("factor_alias") or factor.get("alias") or factor.get("name")
    family = factor.get("factor_family_alias") or factor.get("factor_family_name") or default_family
    scope = factor.get("product_group") or factor.get("scope_key") or default_product_group or "默认"
    owner = factor.get("owner_alias") or factor.get("owner_username") or ""
    metadata = factor.get("metadata") if isinstance(factor.get("metadata"), dict) else {}
    parts = [str(alias)]
    if family:
        parts.append(f"因子家族={family}")
    if scope:
        parts.append(f"产品组={scope}")
    if owner:
        parts.append(f"所有者={owner}")
    if metadata.get("note"):
        parts.append(f"备注={metadata.get('note')}")
    if metadata.get("product_group_paths"):
        parts.append(f"路径数={len(metadata.get('product_group_paths') or [])}")
    return " · ".join(parts)
