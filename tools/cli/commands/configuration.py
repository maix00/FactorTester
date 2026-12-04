"""Inspect the shared research configuration contract."""

from __future__ import annotations

import click

from tools.cli.core.context import client_from_config
from tools.cli.core.errors import friendly_errors
from tools.cli.core.json_output import echo_json


@click.command()
@click.argument("analysis", required=False)
@click.option("--locale", type=click.Choice(["zh", "en"]), default="zh", show_default=True)
@friendly_errors
def describe(analysis: str | None, locale: str) -> None:
    """Print the configuration contract for all or one analysis.

    To apply edits, use workspace update --file with a complete configuration.
    """
    contract = client_from_config().configuration_schema(locale=locale)
    if analysis:
        analysis = {"group_test": "backtest", "ic_test": "ic"}.get(analysis, analysis)
        schemas = contract["schema"]["properties"]["analyses"]["properties"]
        if analysis not in schemas:
            raise click.ClickException(
                f"未知分析类型 {analysis}。可选类型：{', '.join(schemas)}"
            )
        result = {
            "analysis": analysis,
            "configuration_schema_version": contract["configuration_schema_version"],
            "schema": schemas[analysis],
            "catalog": [entry for entry in contract["catalog"] if entry["analysis"] == analysis],
            "outputs": [output for output in contract["outputs"] if analysis in output["analyses"]],
        }
        for source, destination in (("input_schemas", "input_schema"), ("input_defaults", "input_defaults")):
            if analysis in contract.get(source, {}):
                result[destination] = contract[source][analysis]
        if analysis == "backtest" and "venue_editor" in contract:
            result["venue_editor"] = contract["venue_editor"]
    else:
        result = contract
    echo_json(result)
