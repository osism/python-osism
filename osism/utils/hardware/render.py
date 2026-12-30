# SPDX-License-Identifier: Apache-2.0

"""Rendering of hardware reports as table, CSV, JSON or Prometheus text.

A report is a list of flat rows (dicts). Columns describe which keys of a
row are shown and under which header. The table uses the headers, CSV uses
the keys, and JSON is built by the command itself, because it is nested per
device instead of flat. Prometheus text holds one gauge per metric, with a
sample per device.
"""

import csv
from dataclasses import dataclass
import io
import json
import os
from pathlib import Path
import secrets
import shutil
from typing import Any, Dict, Iterable, List, Optional, Sequence

from loguru import logger
from tabulate import tabulate

from osism.utils.hardware import natural_key

FORMATS = ["table", "csv", "json"]


class RenderError(Exception):
    """The requested output cannot be produced."""


@dataclass(frozen=True)
class Column:
    """One column of a report.

    Attributes:
        key: Key of the value in a flat row, also the CSV header
        header: Header in the table
        default: Shown without ``--long`` or ``--column``
    """

    key: str
    header: str
    default: bool = True


@dataclass(frozen=True)
class Metric:
    """One gauge of a report in the Prometheus text format.

    Attributes:
        name: Name of the metric
        help: Description of the metric
        key: Key of the value in a device entry
    """

    name: str
    help: str
    key: str


def add_output_arguments(parser, formats: Sequence[str] = FORMATS) -> None:
    """Add the output options shared by the hardware reports.

    Args:
        formats: Values ``--format`` accepts
    """
    parser.add_argument(
        "--format",
        type=str,
        choices=formats,
        default="table",
        help="Output format (default: table)",
    )
    parser.add_argument(
        "--column",
        action="append",
        metavar="NAME",
        help="Column to include in table or CSV output (can be used multiple times)",
    )
    parser.add_argument(
        "--long",
        action="store_true",
        help="Show all columns in table or CSV output",
    )
    parser.add_argument(
        "--output",
        metavar="FILE",
        help="Write the report to a file instead of stdout",
    )


def normalize_column_name(name: str) -> str:
    return name.strip().lower().replace(" ", "_").replace("-", "_")


def select_columns(
    columns: Sequence[Column],
    selected: Optional[Sequence[str]] = None,
    long: bool = False,
) -> List[Column]:
    """Return the columns to show.

    Explicitly selected columns win over ``long`` and are returned in the
    order they were requested. A name matches the key or the header of a
    column, ignoring case and treating spaces and dashes as underscores.

    Raises:
        RenderError: None of the selected names is a column
    """
    if not selected:
        return [column for column in columns if long or column.default]

    by_name: Dict[str, Column] = {}
    for column in columns:
        by_name.setdefault(normalize_column_name(column.key), column)
        by_name.setdefault(normalize_column_name(column.header), column)

    result: List[Column] = []
    for name in selected:
        found = by_name.get(normalize_column_name(name))
        if found is None:
            logger.warning(f"Column '{name}' not found")
        elif found not in result:
            result.append(found)

    if not result:
        names = ", ".join(column.key for column in columns)
        raise RenderError(f"No valid columns specified. Available columns: {names}")
    return result


def output_columns(
    columns: Sequence[Column], parsed_args: Any
) -> Optional[List[Column]]:
    """Return the columns to show for the options of ``add_output_arguments``.

    JSON holds every field and Prometheus text holds metrics, so neither
    has columns.

    Returns:
        The columns of a table or CSV report, None for the other formats

    Raises:
        RenderError: ``--column`` or ``--long`` was given with a format
            without columns, or none of the selected names is a column
    """
    if parsed_args.format in ("json", "prometheus"):
        if parsed_args.column or parsed_args.long:
            raise RenderError(
                "--column and --long only apply to the table and CSV formats"
            )
        return None
    return select_columns(columns, parsed_args.column, parsed_args.long)


def flatten(record: Dict[str, Any], prefix: str = "") -> Dict[str, Any]:
    """Flatten nested dicts, joining keys with ``_``.

    ``{"transceiver": {"vendor": "X"}}`` becomes ``{"transceiver_vendor":
    "X"}``. Lists are kept as values.
    """
    flat: Dict[str, Any] = {}
    for key, value in record.items():
        name = f"{prefix}{key}"
        if isinstance(value, dict):
            flat.update(flatten(value, f"{name}_"))
        else:
            flat[name] = value
    return flat


def cell(value: Any) -> str:
    """Return the text shown for a value in a table or CSV cell."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (list, tuple)):
        return ", ".join(cell(item) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, sort_keys=True)
    return str(value)


def sort_rows(rows: Iterable[Dict[str, Any]], *keys: str) -> List[Dict[str, Any]]:
    """Sort rows by the given keys in natural order (Ethernet2 < Ethernet10)."""
    return sorted(rows, key=lambda row: [natural_key(row.get(key)) for key in keys])


def render_table(
    rows: Sequence[Dict[str, Any]],
    columns: Sequence[Column],
    footer: Optional[Sequence[str]] = None,
) -> str:
    """Render rows as a ``psql`` table followed by footer lines."""
    table = tabulate(
        [[cell(row.get(column.key)) for column in columns] for row in rows],
        headers=[column.header for column in columns],
        tablefmt="psql",
        # Serial numbers such as 1E5 must not be turned into numbers
        disable_numparse=True,
    )
    if footer:
        return "\n".join([table, "", *footer])
    return table


def render_csv(rows: Sequence[Dict[str, Any]], columns: Sequence[Column]) -> str:
    """Render rows as CSV with a header row of column keys."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow([column.key for column in columns])
    for row in rows:
        writer.writerow([cell(row.get(column.key)) for column in columns])
    return buffer.getvalue().rstrip("\n")


def render_json(document: Any) -> str:
    """Render a document as indented JSON.

    Python writes NaN and infinite floats as ``NaN`` and ``Infinity``, which
    is no JSON: ``jq`` and JavaScript reject the whole document. They are
    refused instead.

    Raises:
        RenderError: The document holds a NaN or infinite float
    """
    try:
        return json.dumps(document, indent=2, allow_nan=False)
    except ValueError as exc:
        raise RenderError(f"Cannot render the report as JSON: {exc}") from exc


def render_prometheus(
    devices: Sequence[Dict[str, Any]], metrics: Sequence[Metric]
) -> str:
    """Render one gauge per metric in the Prometheus text format.

    A device whose value is None has no sample: 0 would claim to know what
    nobody knows. The device is named by the label ``node``, because
    Prometheus sets ``instance`` to the host that serves the metrics.
    """
    lines = []
    for metric in metrics:
        lines.append(f"# HELP {metric.name} {metric.help}")
        lines.append(f"# TYPE {metric.name} gauge")
        for device in devices:
            value = device.get(metric.key)
            if value is not None:
                node = _label_value(device["name"])
                lines.append(f'{metric.name}{{node="{node}"}} {value}')
    return "\n".join(lines)


def _label_value(text: str) -> str:
    """Escape a label value the way the Prometheus text format asks for."""
    return text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _write_file(path: Path, text: str) -> None:
    """Write a file in one step, so that no reader finds it empty or cut off.

    The text goes to a temporary file next to it, which then takes its place.
    The name ends in ``.tmp``, because the textfile collector of the
    node_exporter reads every ``*.prom``. An existing file keeps its mode, and
    a new one gets the mode every new file gets.

    A path like ``/dev/stdout`` cannot be replaced and is written directly.
    """
    if path.exists() and not path.is_file():
        path.write_text(text)
        return

    # Replace the file behind a link, and not the link
    target = Path(os.path.realpath(path))
    temporary = target.with_name(f".{target.name}.{secrets.token_hex(4)}.tmp")
    try:
        with open(temporary, "x") as handle:
            handle.write(text)
        if target.exists():
            shutil.copymode(target, temporary)
        os.replace(temporary, target)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def write_output(text: str, path: Optional[str] = None) -> None:
    """Print the report, or write it to a file when a path is given."""
    if path:
        _write_file(Path(path), text + "\n")
        logger.info(f"Report written to {path}")
    else:
        print(text)
