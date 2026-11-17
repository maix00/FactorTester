"""Read a bounded JSON artifact projection through the Manager."""

from __future__ import annotations

import json
from typing import TextIO

import click

from tools.cli.core.context import client_from_config
from tools.cli.core.errors import friendly_errors
from tools.cli.core.json_output import echo_json


@click.command("query-artifact")
@click.argument("job_id")
@click.argument("name")
@click.option("--file", "source", type=click.File(encoding="utf-8"), required=True,
              help="JSON query file. Use - to read from standard input.")
@friendly_errors
def query_artifact(job_id: str, name: str, source: TextIO) -> None:
    """Read a bounded series or table projection of a retained JSON artifact."""
    query = json.load(source)
    if not isinstance(query, dict):
        raise click.ClickException("artifact query must be a JSON object")
    response = client_from_config().query_job_artifact(job_id, name, query)
    echo_json({**response, "job_id": job_id, "artifact_name": name})
