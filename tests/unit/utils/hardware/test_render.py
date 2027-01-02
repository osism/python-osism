# SPDX-License-Identifier: Apache-2.0

"""Unit tests for ``osism.utils.hardware.render``."""

import argparse
import csv
import io
import json
import os
import stat

import pytest

from osism.utils.hardware.render import (
    FORMATS,
    Column,
    Metric,
    RenderError,
    add_output_arguments,
    cell,
    flatten,
    output_columns,
    render_csv,
    render_json,
    render_prometheus,
    render_table,
    select_columns,
    sort_rows,
    write_output,
)

COLUMNS = [
    Column("device_name", "Device"),
    Column("interface_name", "Interface"),
    Column("transceiver_vendor", "Vendor"),
    Column("transceiver_part_number", "Part Number", default=False),
]
ROWS = [
    {
        "device_name": "leaf-1a",
        "interface_name": "Ethernet0",
        "transceiver_vendor": "ACME",
        "transceiver_part_number": "1E5",
    },
    {
        "device_name": "leaf-1a",
        "interface_name": "Ethernet4",
        "transceiver_vendor": None,
    },
]


def _has_log(records, level, substring):
    return any(r["level"] == level and substring in r["message"] for r in records)


def test_output_arguments():
    parser = argparse.ArgumentParser()
    add_output_arguments(parser)

    args = parser.parse_args([])
    assert (args.format, args.column, args.long, args.output) == (
        "table",
        None,
        False,
        None,
    )

    args = parser.parse_args(
        ["--format", "csv", "--column", "a", "--column", "b", "--long", "--output", "f"]
    )
    assert (args.format, args.column, args.long, args.output) == (
        "csv",
        ["a", "b"],
        True,
        "f",
    )

    with pytest.raises(SystemExit):
        parser.parse_args(["--format", "yaml"])


def test_output_arguments_with_further_formats():
    parser = argparse.ArgumentParser()
    add_output_arguments(parser, [*FORMATS, "prometheus"])

    assert parser.parse_args([]).format == "table"
    for name in ("table", "csv", "json", "prometheus"):
        assert parser.parse_args(["--format", name]).format == name

    # The other reports have no metrics
    parser = argparse.ArgumentParser()
    add_output_arguments(parser)
    with pytest.raises(SystemExit):
        parser.parse_args(["--format", "prometheus"])


def test_default_columns_and_long():
    assert [c.key for c in select_columns(COLUMNS)] == [
        "device_name",
        "interface_name",
        "transceiver_vendor",
    ]
    assert len(select_columns(COLUMNS, long=True)) == 4


def test_selected_columns_match_key_or_header_in_requested_order():
    columns = select_columns(
        COLUMNS, ["Part Number", "device-name", "VENDOR", "device_name"], long=True
    )

    assert [c.key for c in columns] == [
        "transceiver_part_number",
        "device_name",
        "transceiver_vendor",
    ]


def test_unknown_column_is_reported(loguru_logs):
    columns = select_columns(COLUMNS, ["device_name", "bogus"])

    assert [c.key for c in columns] == ["device_name"]
    assert _has_log(loguru_logs, "WARNING", "Column 'bogus' not found")


def test_no_valid_column_is_an_error():
    with pytest.raises(RenderError, match="Available columns: device_name"):
        select_columns(COLUMNS, ["bogus"])


def _output_args(*argv):
    parser = argparse.ArgumentParser()
    add_output_arguments(parser, [*FORMATS, "prometheus"])
    return parser.parse_args(list(argv))


def test_output_columns_of_table_and_csv():
    assert output_columns(COLUMNS, _output_args()) == COLUMNS[:3]
    assert output_columns(COLUMNS, _output_args("--format", "csv", "--long")) == COLUMNS
    assert output_columns(COLUMNS, _output_args("--column", "Vendor")) == [COLUMNS[2]]


@pytest.mark.parametrize("name", ["json", "prometheus"])
def test_json_and_prometheus_have_no_columns(name):
    assert output_columns(COLUMNS, _output_args("--format", name)) is None


@pytest.mark.parametrize("name", ["json", "prometheus"])
@pytest.mark.parametrize(
    "argv",
    [["--column", "Vendor"], ["--column", "bogus"], ["--long"]],
)
def test_json_and_prometheus_reject_column_selection(argv, name):
    with pytest.raises(RenderError, match="only apply to the table and CSV"):
        output_columns(COLUMNS, _output_args("--format", name, *argv))


def test_flatten_joins_nested_keys():
    record = {
        "name": "Ethernet0",
        "transceiver": {"vendor": "ACME", "dom": {"temperature": 31.5}},
        "altnames": ["a", "b"],
    }

    assert flatten(record) == {
        "name": "Ethernet0",
        "transceiver_vendor": "ACME",
        "transceiver_dom_temperature": 31.5,
        "altnames": ["a", "b"],
    }
    assert flatten({"vendor": "X"}, "nic_") == {"nic_vendor": "X"}


@pytest.mark.parametrize(
    "value,expected",
    [
        (None, ""),
        (True, "yes"),
        (False, "no"),
        (25000, "25000"),
        (["a", None, 2], "a, , 2"),
        ({"b": 1, "a": 2}, '{"a": 2, "b": 1}'),
        ("text", "text"),
    ],
)
def test_cell(value, expected):
    assert cell(value) == expected


def test_sort_rows_uses_natural_order():
    rows = [
        {"device": "leaf-2", "interface": "Ethernet2"},
        {"device": "leaf-10", "interface": "Ethernet0"},
        {"device": "leaf-2", "interface": "Ethernet10"},
        {"device": "leaf-2", "interface": None},
    ]

    ordered = sort_rows(rows, "device", "interface")

    assert [(r["device"], r["interface"]) for r in ordered] == [
        ("leaf-2", None),
        ("leaf-2", "Ethernet2"),
        ("leaf-2", "Ethernet10"),
        ("leaf-10", "Ethernet0"),
    ]


def test_render_table_with_footer():
    text = render_table(
        ROWS, select_columns(COLUMNS, long=True), ["Devices: 1", "Ports: 2"]
    )

    lines = text.splitlines()
    assert lines[0].startswith("+--")
    assert "| Device" in lines[1] and "Part Number" in lines[1]
    # The serial-like value stays a string instead of becoming 100000.0
    assert "| 1E5 " in text
    assert lines[-3:] == ["", "Devices: 1", "Ports: 2"]


def test_render_table_without_footer_and_rows():
    text = render_table([], COLUMNS[:2])

    assert "Device" in text
    assert not text.endswith("\n")


def test_render_csv_has_a_key_header_and_no_footer():
    text = render_csv(ROWS, select_columns(COLUMNS, long=True))

    parsed = list(csv.reader(io.StringIO(text)))
    assert parsed == [
        [
            "device_name",
            "interface_name",
            "transceiver_vendor",
            "transceiver_part_number",
        ],
        ["leaf-1a", "Ethernet0", "ACME", "1E5"],
        ["leaf-1a", "Ethernet4", "", ""],
    ]


def test_render_csv_quotes_separators():
    text = render_csv([{"device_name": "a,b"}], COLUMNS[:1])

    assert list(csv.reader(io.StringIO(text)))[1] == ["a,b"]


def test_render_json_round_trips():
    document = {"devices": [{"name": "leaf-1a", "interfaces": []}], "failed": []}

    assert json.loads(render_json(document)) == document


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_render_json_refuses_what_json_cannot_express(value):
    with pytest.raises(RenderError, match="Cannot render the report as JSON"):
        render_json({"rx_power": value})


METRICS = [
    Metric("osism_packages_pending", "Pending packages.", "pending"),
    Metric("osism_packages_pending_security", "Security updates.", "pending_security"),
]


def test_render_prometheus():
    devices = [
        {"name": "testbed-node-0", "pending": 12, "pending_security": 1},
        {"name": "testbed-node-1", "pending": 0, "pending_security": None},
    ]

    assert render_prometheus(devices, METRICS).splitlines() == [
        "# HELP osism_packages_pending Pending packages.",
        "# TYPE osism_packages_pending gauge",
        'osism_packages_pending{node="testbed-node-0"} 12',
        'osism_packages_pending{node="testbed-node-1"} 0',
        "# HELP osism_packages_pending_security Security updates.",
        "# TYPE osism_packages_pending_security gauge",
        'osism_packages_pending_security{node="testbed-node-0"} 1',
    ]


def test_render_prometheus_without_devices():
    assert render_prometheus([], METRICS[:1]).splitlines() == [
        "# HELP osism_packages_pending Pending packages.",
        "# TYPE osism_packages_pending gauge",
    ]


@pytest.mark.parametrize(
    "name,expected", [('a"b', r"a\"b"), ("a\\b", r"a\\b"), ("a\nb", r"a\nb")]
)
def test_render_prometheus_escapes_label_values(name, expected):
    text = render_prometheus([{"name": name, "pending": 1}], METRICS[:1])

    assert text.splitlines()[-1] == f'osism_packages_pending{{node="{expected}"}} 1'


def test_write_output_prints_to_stdout(capsys):
    write_output("report")

    assert capsys.readouterr().out == "report\n"


def test_write_output_writes_a_file_and_keeps_stdout_clean(
    tmp_path, capsys, loguru_logs
):
    path = tmp_path / "report.csv"

    write_output("a,b\n1,2", str(path))

    assert path.read_text() == "a,b\n1,2\n"
    assert capsys.readouterr().out == ""
    assert _has_log(loguru_logs, "INFO", f"Report written to {path}")


def test_write_output_replaces_the_file_in_one_step(tmp_path, monkeypatch):
    path = tmp_path / "osism.prom"
    path.write_text("old\n")
    replace = os.replace
    seen = []

    def spy(source, target):
        # What a reader finds right before the new file takes its place
        seen.append((path.read_text(), sorted(p.name for p in tmp_path.iterdir())))
        assert os.path.dirname(source) == str(tmp_path)
        replace(source, target)

    monkeypatch.setattr(os, "replace", spy)
    write_output("new", str(path))

    ((content, names),) = seen
    assert content == "old\n"
    assert len(names) == 2
    assert [name for name in names if name.endswith(".prom")] == ["osism.prom"]
    assert path.read_text() == "new\n"
    assert [p.name for p in tmp_path.iterdir()] == ["osism.prom"]


def _mode(path):
    return stat.S_IMODE(path.stat().st_mode)


def test_write_output_keeps_the_file_readable(tmp_path):
    path = tmp_path / "osism.prom"
    umask = os.umask(0o022)
    try:
        write_output("new", str(path))
        assert _mode(path) == 0o644

        # The mode somebody gave the file
        path.chmod(0o640)
        write_output("newer", str(path))
        assert _mode(path) == 0o640
    finally:
        os.umask(umask)


def test_write_output_keeps_the_old_file_when_it_fails(tmp_path, monkeypatch):
    path = tmp_path / "osism.prom"
    path.write_text("old\n")

    def fail(source, target):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="disk full"):
        write_output("new", str(path))

    assert path.read_text() == "old\n"
    assert [p.name for p in tmp_path.iterdir()] == ["osism.prom"]


def test_write_output_follows_a_link(tmp_path):
    (tmp_path / "data").mkdir()
    target = tmp_path / "data" / "report.csv"
    link = tmp_path / "report.csv"
    link.symlink_to(target)

    for text in ("created", "replaced"):
        write_output(text, str(link))

        assert link.is_symlink()
        assert target.read_text() == f"{text}\n"


def test_write_output_writes_to_what_is_no_file(tmp_path):
    path = tmp_path / "pipe"
    os.mkfifo(path)
    reader = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    try:
        write_output("report", str(path))
        assert os.read(reader, 100) == b"report\n"
    finally:
        os.close(reader)
    assert stat.S_ISFIFO(path.stat().st_mode)
