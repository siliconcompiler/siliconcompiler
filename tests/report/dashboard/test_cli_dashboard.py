import io
import logging
import os
import pytest
import queue
import sys
import threading
import time

from rich.console import Console, Group
from rich.table import Table
from rich.padding import Padding
from rich.progress import Progress

from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from unittest.mock import patch

from siliconcompiler.report.dashboard.cli import CliDashboard
from siliconcompiler.report.dashboard.cli.board import (
    Board,
    LogBuffer,
    JobData,
    Layout,
    View,
)
from siliconcompiler.report.dashboard.cli.keyboard import Keyboard
from siliconcompiler import NodeStatus
from siliconcompiler import Project, Design, Flowgraph, Task
from siliconcompiler.flowgraph import RuntimeFlowgraph
from siliconcompiler.tools.builtin import BuiltinTask
from siliconcompiler.utils.multiprocessing import MPManager, SharedGroup, SharedGroupMember, \
    forking
from siliconcompiler.utils.paths import builddir
from siliconcompiler.utils.logging import SCColorLoggerFormatter, SCLoggerFormatter


class FauxTask(Task):
    def tool(self):
        return "faux_tool"

    def task(self):
        return "faux_task"


def _project_with_flow():
    design = Design("testdesign")
    with design.active_fileset("rtl"):
        design.set_topmodule("top")
        design.add_file("top.v")

    proj = Project(design)

    flow = Flowgraph("testflow")
    flow.node("faux", FauxTask())
    proj.set_flow(flow)

    return proj


@pytest.fixture
def fake_console(monkeypatch):
    monkeypatch.setattr(Console, "is_terminal", True)
    # Keys are read from the controlling terminal, which is the developer's own
    # when pytest runs in one.
    monkeypatch.setattr(Keyboard, "start", lambda: None)


@pytest.fixture(autouse=True)
def reset_singleton(monkeypatch):
    class MockManager:
        def Lock(self):
            return threading.Lock()

        def Event(self):
            return threading.Event()

        def Queue(self):
            return queue.Queue()

        def dict(self):
            return {}

        def Namespace(self):
            class Dummy:
                pass
            return Dummy()

    monkeypatch.setattr(MPManager, "get_dashboard", lambda: Board(MockManager()))


@pytest.fixture
def mock_project(asic_gcd):
    asic_gcd.set('option', 'design', 'test_design')
    asic_gcd.set('option', 'jobname', 'test_job')
    return asic_gcd


@pytest.fixture
def mock_running_job_lg():
    mock_job_data = JobData()
    mock_job_data.total = 30
    mock_job_data.visible = 30
    mock_job_data.design = "design1"
    mock_job_data.jobname = "job1"
    statuses = [NodeStatus.SUCCESS, NodeStatus.ERROR, NodeStatus.PENDING]
    mock_job_data.nodes = [
        {
            "step": f"node{index + 1}",
            "index": index,
            "status": statuses[index % len(statuses)],
            "log": [(f"node{index + 1}.log", f"node{index + 1}.log"),
                    (f"second_node{index + 1}.log", f"second_node{index + 1}.log")],
            "metrics": ["", ""],
            "time": {
                "duration": None,
                "start": None,
                "totaltime": None
            },
            "print": {
                "order": (index, index),
                "priority": 0 if statuses[index % len(statuses)] == NodeStatus.ERROR else index,
                "hide": False
            }
        }
        for index in range(mock_job_data.total)
    ]
    mock_job_data.success = sum(1 for node in mock_job_data.nodes
                                if NodeStatus.is_success(node["status"]))
    mock_job_data.error = sum(1 for node in mock_job_data.nodes
                              if NodeStatus.is_error(node["status"]))
    mock_job_data.finished = mock_job_data.success + mock_job_data.error
    return mock_job_data


@pytest.fixture
def mock_running_job_lg_second():
    mock_job_data = JobData()
    mock_job_data.total = 30
    mock_job_data.visible = 30
    mock_job_data.design = "design2"
    mock_job_data.jobname = "job2"
    statuses = [NodeStatus.ERROR, NodeStatus.PENDING, NodeStatus.SUCCESS]
    mock_job_data.nodes = [
        {
            "step": f"node{index + 1}",
            "index": index,
            "status": statuses[index % len(statuses)],
            "log": [(f"node{index + 1}.log", f"node{index + 1}.log")],
            "metrics": ["", ""],
            "time": {
                "duration": None,
                "start": None,
                "totaltime": None
            },
            "print": {
                "order": (index, index),
                "priority": 0 if statuses[index % len(statuses)] == NodeStatus.ERROR else index,
                "hide": False
            }
        }
        for index in range(mock_job_data.total)
    ]
    mock_job_data.success = sum(1 for node in mock_job_data.nodes
                                if NodeStatus.is_success(node["status"]))
    mock_job_data.error = sum(1 for node in mock_job_data.nodes
                              if NodeStatus.is_error(node["status"]))
    mock_job_data.finished = mock_job_data.success + mock_job_data.error
    return mock_job_data


@pytest.fixture
def mock_finished_job_fail():
    mock_job_data = JobData()
    mock_job_data.total = 5
    mock_job_data.visible = 5
    mock_job_data.design = "design1"
    mock_job_data.jobname = "job1"
    statuses = [NodeStatus.SUCCESS, NodeStatus.ERROR]
    mock_job_data.nodes = [
        {
            "step": f"node{index + 1}",
            "index": index,
            "status": statuses[index % len(statuses)],
            "metrics": ["", ""],
            "log": [(f"node{index + 1}.log", f"node{index + 1}.log")],
            "time": {
                "duration": 5.0,
                "start": None,
                "totaltime": 5.0
            },
            "print": {
                "order": (index, index),
                "priority": 0 if statuses[index % len(statuses)] == NodeStatus.ERROR else index,
                "hide": False
            }
        }
        for index in range(mock_job_data.total)
    ]
    mock_job_data.success = sum(1 for node in mock_job_data.nodes
                                if NodeStatus.is_success(node["status"]))
    mock_job_data.error = sum(1 for node in mock_job_data.nodes
                              if NodeStatus.is_error(node["status"]))
    mock_job_data.finished = mock_job_data.success + mock_job_data.error
    return mock_job_data


@pytest.fixture
def mock_finished_job_passed():
    mock_job_data = JobData()
    mock_job_data.total = 5
    mock_job_data.visible = 5
    mock_job_data.design = "design1"
    mock_job_data.jobname = "job1"
    mock_job_data.nodes = [
        {
            "step": f"node{index + 1}",
            "index": index,
            "status": NodeStatus.SUCCESS,
            "metrics": ["", ""],
            "log": [(f"node{index + 1}.log", f"node{index + 1}.log")],
            "time": {
                "duration": 5.0,
                "start": None,
                "totaltime": 5.0
            },
            "print": {
                "order": (index, index),
                "priority": index,
                "hide": False
            }
        }
        for index in range(mock_job_data.total)
    ]
    mock_job_data.success = len(mock_job_data.nodes)
    mock_job_data.error = 0
    mock_job_data.finished = mock_job_data.success + mock_job_data.error
    return mock_job_data


@pytest.fixture
def dashboard(mock_project, fake_console):
    with patch("threading.Thread"):
        dashboard = CliDashboard(mock_project)
        return dashboard


@pytest.fixture
def dashboard_xsmall(mock_project, fake_console):
    with patch("threading.Thread"):
        dashboard = CliDashboard(mock_project)
        dashboard._dashboard._console.height = 2
        dashboard._dashboard._console.width = 120

        logger = logging.getLogger("test")
        logger.setLevel(logging.INFO)

        dashboard.set_logger(logger)

        return dashboard


@pytest.fixture
def dashboard_small(mock_project, fake_console):
    with patch("threading.Thread"):
        dashboard = CliDashboard(mock_project)
        dashboard._dashboard._console.height = 14
        dashboard._dashboard._console.width = 120

        logger = logging.getLogger("test")
        logger.setLevel(logging.INFO)

        dashboard.set_logger(logger)

        return dashboard


@pytest.fixture
def dashboard_medium(mock_project, fake_console):
    with patch("threading.Thread"):
        dashboard = CliDashboard(mock_project)
        dashboard._dashboard._console.height = 40
        dashboard._dashboard._console.width = 200

        logger = logging.getLogger("test")
        logger.setLevel(logging.INFO)

        dashboard.set_logger(logger)

        return dashboard


@pytest.fixture
def dashboard_large(mock_project, fake_console):
    with patch("threading.Thread"):
        dashboard = CliDashboard(mock_project)
        dashboard._dashboard._console.height = 100
        dashboard._dashboard._console.width = 300

        logger = logging.getLogger("test")
        logger.setLevel(logging.INFO)

        dashboard.set_logger(logger)

        return dashboard


@pytest.mark.timeout(30)
def test_init(dashboard):
    dashboard = dashboard._dashboard

    assert dashboard._render_data.total == 0
    assert dashboard._render_data.success == 0
    assert dashboard._render_data.error == 0

    assert dashboard._active


@pytest.mark.timeout(30)
def test_no_tty(mock_project, monkeypatch):
    monkeypatch.setattr(Console, "is_terminal", False)

    with patch("threading.Thread"):
        dashboard = CliDashboard(mock_project)

    assert not dashboard._dashboard._active


@pytest.mark.timeout(30)
def test_set_get_logger(dashboard):
    logger = logging.getLogger("test")
    assert dashboard._logger is not logger
    dashboard.set_logger(logger)
    assert dashboard._logger is logger


@pytest.mark.timeout(30)
@pytest.mark.parametrize(
    "status",
    [
        NodeStatus.PENDING,
        NodeStatus.QUEUED,
        NodeStatus.RUNNING,
        NodeStatus.SUCCESS,
        NodeStatus.ERROR,
        NodeStatus.SKIPPED,
        NodeStatus.TIMEOUT,
    ],
)
def test_format_status(status):
    assert f"[node.{status}]{status.upper()}[/]" == Board.format_status(status)


@pytest.mark.timeout(30)
def test_format_status_unknown():
    assert "[node.notarealstatus]NOTAREALSTATUS[/]" in Board.format_status(
        "notarealstatus"
    )


@pytest.mark.timeout(30)
def test_format_node():
    assert Board.format_node("design1", "job1", "step1", 1, False) == "step1/1"
    assert Board.format_node("design1", "job1", "step1", 1, True) == "design1/job1/step1/1"


@pytest.mark.timeout(30)
def test_stop_dashboard(dashboard):
    dashboard = dashboard._dashboard

    assert dashboard._render_thread is None
    dashboard.open_dashboard()
    assert dashboard._render_thread is not None
    dashboard.stop()
    assert dashboard._render_thread is not None
    assert not dashboard.is_running()


@pytest.mark.timeout(30)
def test_render_thread_owns_keyboard(dashboard, monkeypatch):
    """The render thread starts and stops the keyboard, so stop() cannot close the terminal
    under a check_key() in flight on that thread.
    """
    calls = []
    for name in ("start", "stop"):
        monkeypatch.setattr(Keyboard, name,
                            lambda name=name: calls.append((name, threading.current_thread())))

    dashboard = dashboard._dashboard
    dashboard.open_dashboard()
    render_thread = dashboard._render_thread
    dashboard.stop()

    assert calls == [("start", render_thread), ("stop", render_thread)]


@pytest.mark.timeout(30)
def test_set_logger_seeds_log_pane_from_history(dashboard):
    """When the dashboard attaches, the log pane should be seeded with the
    records retained by an SCHistoryLogHandler already on the logger, so it
    shows continuity from before the dashboard opened rather than blank."""
    from siliconcompiler.utils.logging import SCHistoryLogHandler

    logger = logging.getLogger("test_seed")
    logger.setLevel(logging.INFO)

    history = SCHistoryLogHandler()
    for i in range(3):
        history.emit(logging.LogRecord(
            "test_seed", logging.INFO, "path", i, f"pre-dashboard {i}", (), None))
    logger.addHandler(history)

    try:
        dashboard.set_logger(logger)
    finally:
        logger.removeHandler(history)

    text = "\n".join(dashboard._dashboard._log_handler.get_lines())
    for i in range(3):
        assert f"pre-dashboard {i}" in text


@pytest.mark.timeout(30)
def test_stop_dumps_full_log_buffer(dashboard):
    """Board.stop must reprint the entire retained log buffer to the normal
    terminal, not just the lines that fit the visible pane, so an early
    failure's tail survives the teardown."""
    board = dashboard._dashboard

    for i in range(40):
        board._log_handler.add_line(f"log line {i}")

    io_file = io.StringIO()
    board._console = Console(file=io_file, width=120)

    # Present a fake "running" thread so stop() runs its teardown path
    # deterministically without spawning a real render thread that would
    # concurrently write to the console under test.
    class FakeThread:
        def is_alive(self):
            return True

        def join(self, *args, **kwargs):
            pass

    board._render_thread = FakeThread()
    board.stop(force=True)

    out = io_file.getvalue()
    for i in range(40):
        assert f"log line {i}" in out, f"line {i} missing from teardown dump"


@pytest.mark.timeout(30)
def test_stop_without_force_does_not_dump_log(dashboard):
    """A normal teardown or Ctrl+C interrupt (force=False) must NOT reprint the
    full log buffer -- that dump is reserved for failure teardowns."""
    board = dashboard._dashboard

    for i in range(40):
        board._log_handler.add_line(f"log line {i}")

    io_file = io.StringIO()
    # Pin the height, not just the width: the log panel sizes itself from the
    # console and the buffer holds 120 lines, so on a terminal taller than ~40
    # rows "log line 0" is legitimately on screen and the assertion below stops
    # meaning "a full dump happened". fake_console forces is_terminal True, so
    # an unpinned height comes from whatever terminal pytest is running in.
    board._console = Console(file=io_file, width=120, height=25)

    class FakeThread:
        def is_alive(self):
            return True

        def join(self, *args, **kwargs):
            pass

    board._render_thread = FakeThread()
    board.stop(force=False)

    out = io_file.getvalue()
    assert "Full log" not in out
    # Early lines that would only appear in a full dump must be absent.
    assert "log line 0" not in out


@pytest.mark.timeout(30)
def test_stop_without_force_skips_incomplete(dashboard, mock_running_job_lg):
    """Without force, stop() must not tear down while a job is incomplete;
    force=True bypasses that guard."""
    board = dashboard._dashboard

    class FakeThread:
        def is_alive(self):
            return True

        def join(self, *args, **kwargs):
            pass

    board._render_thread = FakeThread()

    mock_running_job_lg.complete = False
    board._job_data["design1/job1"] = mock_running_job_lg

    assert not board._render_stop_event.is_set()

    board.stop()  # no force -> guard skips teardown
    assert not board._render_stop_event.is_set()

    board.stop(force=True)  # bypasses the completeness guard
    assert board._render_stop_event.is_set()


@pytest.mark.timeout(30)
def test_log_buffer_handler():
    event = threading.Event()
    buffer = LogBuffer(queue.Queue(), n=2, event=event)

    record1 = logging.LogRecord("test", logging.INFO, "path", 1, "msg1", (), None)
    record2 = logging.LogRecord("test", logging.INFO, "path", 1, "msg2", (), None)

    buffer.make_handler({}).emit(record1)
    buffer.make_handler({}).emit(record2)

    lines = buffer.get_lines()
    assert len(lines) == 2
    assert "msg1" in lines[0]
    assert "msg2" in lines[1]


@pytest.mark.parametrize("symbols,expect", [
    (None, "| [yellow]WARNING [/] | syn : and = 4"),
    ({"WARNING": "W"}, "| W  | syn : and = 4")])
def test_log_buffer_handler_strips_tool_color_codes(symbols, expect):
    """A tool's own color codes, like ABC's stats line, are dropped while SC's level color
    is kept."""
    buffer = LogBuffer(queue.Queue(), n=2)
    handler = buffer.make_handler(symbols)
    handler.setFormatter(SCColorLoggerFormatter(SCLoggerFormatter()))
    handler.emit(logging.LogRecord(
        "test", logging.WARNING, "path", 1, "\x1b[1;37msyn\x1b[0m : and = 4", (), None))

    assert buffer.get_lines() == [expect]


@pytest.mark.timeout(30)
def test_update_render_data(dashboard, mock_running_job_lg):
    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = mock_running_job_lg

        with dashboard._dashboard._job_data_lock:
            assert len(dashboard._dashboard._job_data) == 0
            assert not dashboard._dashboard._board_info.data_modified

        # Trigger the update
        dashboard.update_manifest()

        dashboard = dashboard._dashboard

        # Verify the total results
        with dashboard._job_data_lock:
            assert len(dashboard._job_data) == 1
            assert dashboard._board_info.data_modified

        dashboard._update_rendable_data()
        with dashboard._job_data_lock:
            assert not dashboard._board_info.data_modified


@pytest.mark.timeout(30)
def test_layout_small_width():
    layout = Layout()
    layout.update(height=2, width=100, visible_jobs=10, visible_bars=1)

    assert layout.job_board_show_log is False


@pytest.mark.timeout(30)
def test_layout_progress_bar_only():
    """When the console is way to small for any job, display only the progress bar"""
    layout = Layout()
    layout.update(height=2, width=300, visible_jobs=10, visible_bars=1)

    assert layout.job_board_height == 0
    assert layout.log_height == 0
    assert layout.progress_bar_height == 2
    assert layout.job_board_show_log is True


@pytest.mark.timeout(30)
def test_layout_truncate_jobs():
    """When the console is not big enough for all the jobs, display the
    progress bar and as many jobs as possible.
    """

    console_height = 10
    layout = Layout()
    layout.update(height=console_height, width=300, visible_jobs=10, visible_bars=1)

    assert layout.job_board_height == 4
    assert layout.log_height == 4
    assert layout.progress_bar_height == 2
    assert layout.job_board_show_log is True


@pytest.mark.timeout(30)
def test_layout_log_fill():
    """On large console that fit all jobs, display job and progress bar,
    then fill the available with the log.
    """
    console_height = 100
    console_width = 300
    visible_jobs = 10
    visible_bars = 1
    layout = Layout()
    layout.update(console_height, console_width, visible_jobs, visible_bars)

    assert layout.job_board_height == 13
    assert layout.progress_bar_height == 2
    assert layout.log_height == 85
    assert layout.job_board_show_log is True


@pytest.mark.timeout(30)
def test_layout_log_fill_lots_of_jobs():
    """On large console that fit all jobs, display job and progress bar,
    then fill the available with the log.
    """
    console_height = 100
    console_width = 300
    visible_jobs = 20
    visible_bars = 1
    layout = Layout()
    layout.update(console_height, console_width, visible_jobs, visible_bars)

    assert layout.job_board_height == 23
    assert layout.progress_bar_height == 2
    assert layout.log_height == 75
    assert layout.job_board_show_log is True


@pytest.mark.timeout(30)
def test_render_log_basic(mock_running_job_lg, dashboard_medium):
    dashboard = dashboard_medium._dashboard

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = mock_running_job_lg
        dashboard._update_render_data(dashboard_medium._project)

    dashboard._update_rendable_data()
    dashboard._update_layout()

    logger = logging.getLogger("test")
    logger.setLevel(logging.INFO)

    dashboard_medium.set_logger(logger)

    # Basic Test
    logger.log(logging.INFO, "first row")
    logger.log(logging.INFO, "second row")

    log = dashboard._render_log(dashboard._layout)
    assert isinstance(log, Table)
    assert log.row_count == 19

    # Capture the output
    io_file = io.StringIO()
    console = Console(file=io_file, width=120)
    console.print(log)

    consoleprint = io_file.getvalue().splitlines()
    assert len(consoleprint) == 19
    assert consoleprint[0].rstrip() == "\x1b[37m| INFO     | first row\x1b[0m"
    assert consoleprint[1].rstrip() == "\x1b[37m| INFO     | second row\x1b[0m"
    for n in range(2, 19):
        assert consoleprint[n].strip() == ""  # padding


@pytest.mark.timeout(30)
def test_render_log_basic_eol(mock_running_job_lg, dashboard_medium):
    dashboard = dashboard_medium._dashboard
    dashboard._console.width = 20
    if sys.platform == "win32":
        dashboard._console.width += 2  # Adjust for Windows extra character in line endings

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = mock_running_job_lg
        dashboard._update_render_data(dashboard_medium._project)

    dashboard._update_rendable_data()
    dashboard._update_layout()

    logger = logging.getLogger("test")
    logger.setLevel(logging.INFO)

    dashboard_medium.set_logger(logger)

    # Basic Test
    logger.log(logging.INFO, "first row")
    logger.log(logging.INFO, "second row")

    log = dashboard._render_log(dashboard._layout)
    assert isinstance(log, Table)
    assert log.row_count == 19

    # Capture the output
    io_file = io.StringIO()
    console = Console(file=io_file, width=120)
    console.print(log)

    consoleprint = io_file.getvalue().splitlines()
    assert len(consoleprint) == 19
    assert consoleprint[0].rstrip() == \
        "\x1b[37m| INFO     | first …\x1b[0m"  # codespell:ignore firs
    assert consoleprint[1].rstrip() == \
        "\x1b[37m| INFO     | second…\x1b[0m"  # codespell:ignore seco
    for n in range(2, 19):
        assert consoleprint[n].strip() == ""  # padding


@pytest.mark.timeout(30)
def test_render_log_truncate(mock_running_job_lg, dashboard_medium):
    """Test that it truncates all but the last 10 lines"""
    dashboard = dashboard_medium._dashboard

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = mock_running_job_lg
        dashboard._update_render_data(dashboard_medium._project)

    dashboard._update_layout()

    dashboard._layout.log_height = 11
    assert dashboard._layout.log_height == 11
    assert dashboard._layout.job_board_height == 0
    assert dashboard._layout.progress_bar_height == 0

    logger = logging.getLogger("test")
    logger.setLevel(logging.INFO)

    dashboard_medium.set_logger(logger)

    for i in range(0, 200):
        logger.log(logging.INFO, f"log row {i}")

    log = dashboard._render_log(dashboard._layout)
    assert isinstance(log, Table)

    assert log.row_count == 11

    # Check content
    io_file = io.StringIO()
    console = Console(file=io_file, width=120)
    console.print(log)
    actual_output = console.file.getvalue()
    actual_lines = actual_output.splitlines(keepends=True)
    start_index = 200 - 11
    for i, line in enumerate(actual_lines):
        if start_index + i == 200:
            assert len(line.strip()) == 0
        else:
            assert f"log row {start_index + i}" in line


@pytest.mark.timeout(30)
def test_render_log_only(mock_running_job_lg, dashboard_medium):
    dashboard = dashboard_medium._dashboard
    dashboard._layout.show_jobboard = False
    dashboard._layout.show_progress_bar = False
    dashboard._layout.show_log = True

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = mock_running_job_lg
        dashboard._update_render_data(dashboard_medium._project)

    dashboard._update_layout()

    assert dashboard._layout.log_height == 40
    assert dashboard._layout.job_board_height == 0
    assert dashboard._layout.progress_bar_height == 0

    logger = logging.getLogger("test")
    logger.setLevel(logging.INFO)

    dashboard_medium.set_logger(logger)

    for i in range(0, 200):
        logger.log(logging.INFO, f"log row {i}")

    log = dashboard._render_log(dashboard._layout)
    assert isinstance(log, Table)

    assert log.row_count == 40

    # Check content
    io_file = io.StringIO()
    console = Console(file=io_file, width=120)
    console.print(log)
    actual_output = console.file.getvalue()
    actual_lines = actual_output.splitlines(keepends=True)
    start_index = 200 - 40
    for i, line in enumerate(actual_lines):
        if start_index + i == 200:
            assert len(line.strip()) == 0
        else:
            assert f"log row {start_index + i}" in line


@pytest.mark.timeout(30)
def test_render_job_dashboard(mock_running_job_lg, dashboard_medium):
    """Test that the job dashboard is created properly"""
    dashboard = dashboard_medium._dashboard

    for n in range(1, mock_running_job_lg.total+1):
        if n % 2 == 0:
            with open(f"node{n}.log", "w") as f:
                f.write("test")

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = mock_running_job_lg
        dashboard._update_render_data(dashboard_medium._project)

    dashboard._update_rendable_data()
    dashboard._update_layout()

    job_board = dashboard._render_job_dashboard(dashboard._layout)

    assert isinstance(job_board, Group)

    assert len(job_board.renderables) == 2

    job_table = job_board.renderables[0]
    assert isinstance(job_table, Table)

    assert job_table.row_count == 16

    # Check the content
    io_file = io.StringIO()
    console = Console(file=io_file, width=120)
    logger = logging.getLogger("test")
    logger.setLevel(logging.INFO)
    console.print(job_table)

    # Remove all white spaces
    actual_output = console.file.getvalue()
    actual_lines = [
        line.translate(str.maketrans("", "", " \t\n\r\f\v"))
        for line in actual_output.splitlines()
    ]

    expected_lines_all = []
    for n, node in enumerate(mock_running_job_lg.nodes, start=1):
        if node["status"] in [NodeStatus.SKIPPED]:
            continue
        if n % 2 == 0:
            log = f'\x1b[90m{node["log"][0][0]}\x1b[0m'
        else:
            log = ""
        status = node["status"].upper()
        job_id = "/".join(
            [
                node["step"],
                str(node["index"]),
            ]
        )
        div = ""
        expected_line = f"{status}{div}{job_id}{div}{div}{div}{div}{log}".translate(
            str.maketrans("", "", " \t\n\r\f\v"))
        expected_lines_all.append(expected_line)

    actual_lines = actual_lines[2:]
    assert len(actual_lines) == 16

    expected_lines = [
        expected_lines_all[0],
        expected_lines_all[1],
        expected_lines_all[2],
        expected_lines_all[3],
        expected_lines_all[4],
        expected_lines_all[5],
        expected_lines_all[6],
        expected_lines_all[7],
        expected_lines_all[8],
        expected_lines_all[10],
        expected_lines_all[13],
        expected_lines_all[16],
        expected_lines_all[19],
        expected_lines_all[22],
        expected_lines_all[25],
        expected_lines_all[28]
    ]
    assert len(actual_lines) == len(expected_lines)
    for i, (actual, expected) in enumerate(zip(actual_lines, expected_lines)):
        assert actual == expected, f"line {i} does not match"


@pytest.mark.timeout(30)
def test_render_job_dashboard_hide_before_from(mock_running_job_lg, dashboard_medium):
    """Test that the job dashboard is created properly"""
    dashboard = dashboard_medium._dashboard

    for n in range(0, mock_running_job_lg.total):
        if n % 2 == 0:
            # Hide every other node
            mock_running_job_lg.nodes[n]["print"]["hide"] = True

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = mock_running_job_lg
        dashboard._update_render_data(dashboard_medium._project)

    dashboard._update_rendable_data()
    dashboard._update_layout()

    job_board = dashboard._render_job_dashboard(dashboard._layout)

    assert isinstance(job_board, Group)

    assert len(job_board.renderables) == 2

    job_table = job_board.renderables[0]
    assert isinstance(job_table, Table)

    assert job_table.row_count == 15

    # Check the content
    io_file = io.StringIO()
    console = Console(file=io_file, width=120)
    logger = logging.getLogger("test")
    logger.setLevel(logging.INFO)
    console.print(job_table)

    # Remove all white spaces
    actual_output = console.file.getvalue()
    actual_lines = [
        line.translate(str.maketrans("", "", " \t\n\r\f\v"))
        for line in actual_output.splitlines()
    ]

    expected_lines_all = []
    for node in mock_running_job_lg.nodes:
        if node["status"] in [NodeStatus.SKIPPED] or node["print"]["hide"]:
            continue
        log = ""
        status = node["status"].upper()
        job_id = "/".join(
            [
                node["step"],
                str(node["index"]),
            ]
        )
        div = ""
        expected_line = f"{status}{div}{job_id}{div}{div}{div}{div}{log}".translate(
            str.maketrans("", "", " \t\n\r\f\v"))
        expected_lines_all.append(expected_line)

    actual_lines = actual_lines[2:]
    assert len(actual_lines) == 15

    assert len(actual_lines) == len(expected_lines_all)
    for i, (actual, expected) in enumerate(zip(actual_lines, expected_lines_all)):
        assert actual == expected, f"line {i} does not match {actual} != {expected}"


@pytest.mark.timeout(30)
def test_render_job_dashboard_select_logs(mock_running_job_lg, dashboard_medium):
    """Test that the job dashboard is created properly"""
    dashboard = dashboard_medium._dashboard

    for n in range(1, mock_running_job_lg.total+1):
        if n % 2 == 0:
            with open(f"node{n}.log", "w"):
                pass
            with open(f"second_node{n}.log", "w") as f:
                f.write("test")

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = mock_running_job_lg
        dashboard._update_render_data(dashboard_medium._project)

    dashboard._update_rendable_data()
    dashboard._update_layout()

    job_board = dashboard._render_job_dashboard(dashboard._layout)

    assert isinstance(job_board, Group)

    assert len(job_board.renderables) == 2

    job_table = job_board.renderables[0]
    assert isinstance(job_table, Table)

    assert job_table.row_count == 16

    # Check the content
    io_file = io.StringIO()
    console = Console(file=io_file, width=120)
    logger = logging.getLogger("test")
    logger.setLevel(logging.INFO)
    console.print(job_table)

    # Remove all white spaces
    actual_output = console.file.getvalue()
    actual_lines = [
        line.translate(str.maketrans("", "", " \t\n\r\f\v"))
        for line in actual_output.splitlines()
    ]

    expected_lines_all = []
    for n, node in enumerate(mock_running_job_lg.nodes, start=1):
        if node["status"] in [NodeStatus.SKIPPED]:
            continue
        if n % 2 == 0:
            log = f'\x1b[90m{node["log"][1][0]}\x1b[0m'
        else:
            log = ""
        status = node["status"].upper()
        job_id = "/".join(
            [
                node["step"],
                str(node["index"]),
            ]
        )
        div = ""
        expected_line = f"{status}{div}{job_id}{div}{div}{div}{div}{log}".translate(
            str.maketrans("", "", " \t\n\r\f\v"))
        expected_lines_all.append(expected_line)

    actual_lines = actual_lines[2:]
    assert len(actual_lines) == 16

    expected_lines = [
        expected_lines_all[0],
        expected_lines_all[1],
        expected_lines_all[2],
        expected_lines_all[3],
        expected_lines_all[4],
        expected_lines_all[5],
        expected_lines_all[6],
        expected_lines_all[7],
        expected_lines_all[8],
        expected_lines_all[10],
        expected_lines_all[13],
        expected_lines_all[16],
        expected_lines_all[19],
        expected_lines_all[22],
        expected_lines_all[25],
        expected_lines_all[28]
    ]
    assert len(actual_lines) == len(expected_lines)
    for i, (actual, expected) in enumerate(zip(actual_lines, expected_lines)):
        assert actual == expected, f"line {i} does not match"


@pytest.mark.timeout(30)
def test_render_job_dashboard_select_no_logs(mock_running_job_lg, dashboard_medium):
    """Test that the job dashboard is created properly"""
    dashboard = dashboard_medium._dashboard

    for n in range(1, mock_running_job_lg.total+1):
        if n % 2 == 0:
            with open(f"node{n}.log", "w"):
                pass
            with open(f"second_node{n}.log", "w"):
                pass

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = mock_running_job_lg
        dashboard._update_render_data(dashboard_medium._project)

    dashboard._update_rendable_data()
    dashboard._update_layout()

    job_board = dashboard._render_job_dashboard(dashboard._layout)

    assert isinstance(job_board, Group)

    assert len(job_board.renderables) == 2

    job_table = job_board.renderables[0]
    assert isinstance(job_table, Table)

    assert job_table.row_count == 16

    # Check the content
    io_file = io.StringIO()
    console = Console(file=io_file, width=120)
    logger = logging.getLogger("test")
    logger.setLevel(logging.INFO)
    console.print(job_table)

    # Remove all white spaces
    actual_output = console.file.getvalue()
    actual_lines = [
        line.translate(str.maketrans("", "", " \t\n\r\f\v"))
        for line in actual_output.splitlines()
    ]

    expected_lines_all = []
    for n, node in enumerate(mock_running_job_lg.nodes, start=1):
        if node["status"] in [NodeStatus.SKIPPED]:
            continue
        log = ""
        status = node["status"].upper()
        job_id = "/".join(
            [
                node["step"],
                str(node["index"]),
            ]
        )
        div = ""
        expected_line = f"{status}{div}{job_id}{div}{div}{div}{div}{log}".translate(
            str.maketrans("", "", " \t\n\r\f\v"))
        expected_lines_all.append(expected_line)

    actual_lines = actual_lines[2:]
    assert len(actual_lines) == 16

    expected_lines = [
        expected_lines_all[0],
        expected_lines_all[1],
        expected_lines_all[2],
        expected_lines_all[3],
        expected_lines_all[4],
        expected_lines_all[5],
        expected_lines_all[6],
        expected_lines_all[7],
        expected_lines_all[8],
        expected_lines_all[10],
        expected_lines_all[13],
        expected_lines_all[16],
        expected_lines_all[19],
        expected_lines_all[22],
        expected_lines_all[25],
        expected_lines_all[28]
    ]
    assert len(actual_lines) == len(expected_lines)
    for i, (actual, expected) in enumerate(zip(actual_lines, expected_lines)):
        assert actual == expected, f"line {i} does not match"


@pytest.mark.timeout(30)
def test_render_job_dashboard_multi_job(mock_running_job_lg, mock_running_job_lg_second,
                                        dashboard_medium):
    """Test that the job dashboard is created properly"""
    dashboard = dashboard_medium._dashboard

    for n in range(1, mock_running_job_lg.total+1):
        if n % 2 == 0:
            with open(f"node{n}.log", "w") as f:
                f.write("test")

    for n in range(1, mock_running_job_lg_second.total+1):
        if n % 2 == 0:
            with open(f"node{n}.log", "w") as f:
                f.write("test")

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = mock_running_job_lg
        dashboard._update_render_data(dashboard_medium._project)

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = mock_running_job_lg_second
        dashboard._update_render_data(dashboard_medium._project)

    dashboard._update_rendable_data()
    dashboard._update_layout()

    assert dashboard._layout.job_board_height == 18
    assert dashboard._layout.progress_bar_height == 3
    assert dashboard._layout.log_height == 19

    job_board = dashboard._render_job_dashboard(dashboard._layout)

    assert isinstance(job_board, Group)

    assert len(job_board.renderables) == 2

    job_table = job_board.renderables[0]
    assert isinstance(job_table, Table)

    assert job_table.row_count == 15

    # Check the content
    io_file = io.StringIO()
    console = Console(file=io_file, width=120)
    logger = logging.getLogger("test")
    logger.setLevel(logging.INFO)
    console.print(job_table)

    # Remove all white spaces
    actual_output = console.file.getvalue()
    actual_lines = [
        line.translate(str.maketrans("", "", " \t\n\r\f\v"))
        for line in actual_output.splitlines()
    ]

    expected_lines_all_job1 = []
    for n, node in enumerate(mock_running_job_lg.nodes, start=1):
        if node["status"] in [NodeStatus.SKIPPED]:
            continue
        if n % 2 == 0:
            log = f'\x1b[90m{node["log"][0][0]}\x1b[0m'
        else:
            log = ""
        status = node["status"].upper()
        job_id = "/".join(
            [
                mock_running_job_lg.design,
                mock_running_job_lg.jobname,
                node["step"],
                str(node["index"]),
            ]
        )
        div = ""
        expected_line = f"{status}{div}{job_id}{div}{div}{div}{div}{log}".translate(
            str.maketrans("", "", " \t\n\r\f\v"))
        expected_lines_all_job1.append(expected_line)

    expected_lines_all_job2 = []
    for n, node in enumerate(mock_running_job_lg_second.nodes, start=1):
        if node["status"] in [NodeStatus.SKIPPED]:
            continue
        if n % 2 == 0:
            log = f'\x1b[90m{node["log"][0][0]}\x1b[0m'
        else:
            log = ""
        status = node["status"].upper()
        job_id = "/".join(
            [
                mock_running_job_lg_second.design,
                mock_running_job_lg_second.jobname,
                node["step"],
                str(node["index"]),
            ]
        )
        div = ""
        expected_line = f"{status}{div}{job_id}{div}{div}{div}{div}{log}".translate(
            str.maketrans("", "", " \t\n\r\f\v"))
        expected_lines_all_job2.append(expected_line)

    actual_lines = actual_lines[2:]
    assert len(actual_lines) == 15  # Layout changes may reduce line count

    expected_lines = [
        expected_lines_all_job1[0],
        expected_lines_all_job1[1],
        expected_lines_all_job1[4],
        expected_lines_all_job1[7],
        expected_lines_all_job1[10],
        expected_lines_all_job1[13],
        expected_lines_all_job1[16],
        expected_lines_all_job1[19],
        expected_lines_all_job2[0],
        expected_lines_all_job2[3],
        expected_lines_all_job2[6],
        expected_lines_all_job2[9],
        expected_lines_all_job2[12],
        expected_lines_all_job2[15],
        expected_lines_all_job2[18]
    ]
    assert len(actual_lines) == len(expected_lines)
    for i, (actual, expected) in enumerate(zip(actual_lines, expected_lines)):
        assert actual == expected, f"line {i} does not match"


def _make_progress_job(nodes, design="design1", jobname="job1", complete=False):
    """Build a minimal JobData suitable for _render_progress_bar tests.

    Each node entry is a (status, duration, start, totaltime) tuple.
    """
    job = JobData()
    job.design = design
    job.jobname = jobname
    job.total = len(nodes)
    job.visible = len(nodes)
    job.complete = complete
    job.nodes = []
    for index, (status, duration, start, totaltime) in enumerate(nodes):
        job.nodes.append({
            "step": f"node{index}",
            "index": index,
            "status": status,
            "metrics": ["", ""],
            "log": [],
            "time": {
                "duration": duration,
                "start": start,
                "totaltime": totaltime,
            },
            "print": {"order": (index, index), "priority": index, "hide": False},
        })
    job.success = sum(1 for n in job.nodes if NodeStatus.is_success(n["status"]))
    job.error = sum(1 for n in job.nodes if NodeStatus.is_error(n["status"]))
    job.finished = job.success + job.error
    return job


def _runtime_strings(progress):
    """Extract the formatted runtime fields from each task in a Progress object.

    Returns a list of (walltime, cputime) tuples; cputime is "" when no
    parallelism was detected (no separate CPU column shown).
    """
    return [(task.fields["walltime"], task.fields["cputime"])
            for task in progress._tasks.values()]


@pytest.mark.timeout(30)
def test_progress_bar_runtime_serial_shows_single_value(dashboard_medium):
    """Serial (non-parallel) runs should display only the total time."""
    dashboard = dashboard_medium._dashboard
    job = _make_progress_job([
        (NodeStatus.SUCCESS, 5.0, None, 5.0),
        (NodeStatus.SUCCESS, 5.0, None, 10.0),
        (NodeStatus.SUCCESS, 5.0, None, 15.0),
    ], complete=True)

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = job
        dashboard._update_render_data(dashboard_medium._project, complete=True)

    dashboard._update_rendable_data()
    dashboard._update_layout()

    rendered = dashboard._render_progress_bar(dashboard._layout)
    runtimes = _runtime_strings(rendered.renderables[0])

    # total = 15, wall = max(totaltime) = 15 -> identical, no parallelism
    assert runtimes == [("0:15.0", "")]


@pytest.mark.timeout(30)
def test_progress_bar_runtime_parallel_completed_shows_total_and_wall(dashboard_medium):
    """A completed parallel job should display total / wall when they differ."""
    dashboard = dashboard_medium._dashboard
    # 3 nodes, each ran 10s but in parallel: totaltime metric is the wall checkpoint
    job = _make_progress_job([
        (NodeStatus.SUCCESS, 10.0, None, 10.0),
        (NodeStatus.SUCCESS, 10.0, None, 10.0),
        (NodeStatus.SUCCESS, 10.0, None, 10.0),
    ], complete=True)

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = job
        dashboard._update_render_data(dashboard_medium._project, complete=True)

    dashboard._update_rendable_data()
    dashboard._update_layout()

    rendered = dashboard._render_progress_bar(dashboard._layout)
    runtimes = _runtime_strings(rendered.renderables[0])

    # wall = 10 (max totaltime metric), total = 30 (sum of work)
    assert runtimes == [("0:10.0", "0:30.0")]


@pytest.mark.timeout(30)
def test_progress_bar_runtime_in_progress_with_running_node(dashboard_medium):
    """In-progress jobs combine done totaltime baseline with active elapsed time."""
    dashboard = dashboard_medium._dashboard
    now = time.time()
    # 2 done nodes (sequential, each 5s) plus 1 running started 3s ago
    job = _make_progress_job([
        (NodeStatus.SUCCESS, 5.0, None, 5.0),
        (NodeStatus.SUCCESS, 5.0, None, 10.0),
        (NodeStatus.RUNNING, None, now - 3.0, None),
    ], complete=False)

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = job
        dashboard._update_render_data(dashboard_medium._project)

    dashboard._update_rendable_data()
    dashboard._update_layout()

    with patch("siliconcompiler.report.dashboard.cli.board.time.time", return_value=now):
        rendered = dashboard._render_progress_bar(dashboard._layout)

    runtimes = _runtime_strings(rendered.renderables[0])

    # total = 5 + 5 + 3 = 13, wall = max(5,10) + 3 = 13 -> no parallelism
    assert runtimes == [("0:13.0", "")]


@pytest.mark.timeout(30)
def test_progress_bar_runtime_in_progress_parallel_running(dashboard_medium):
    """Two nodes running in parallel: total counts both, wall counts the longest."""
    dashboard = dashboard_medium._dashboard
    now = time.time()
    # 1 done node (10s baseline), 2 running nodes started 4s and 2s ago
    job = _make_progress_job([
        (NodeStatus.SUCCESS, 10.0, None, 10.0),
        (NodeStatus.RUNNING, None, now - 4.0, None),
        (NodeStatus.RUNNING, None, now - 2.0, None),
    ], complete=False)

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = job
        dashboard._update_render_data(dashboard_medium._project)

    dashboard._update_rendable_data()
    dashboard._update_layout()

    with patch("siliconcompiler.report.dashboard.cli.board.time.time", return_value=now):
        rendered = dashboard._render_progress_bar(dashboard._layout)

    runtimes = _runtime_strings(rendered.renderables[0])

    # wall = 10 + (now - min(now-4, now-2)) = 14, total = 10 + 4 + 2 = 16
    assert runtimes == [("0:14.0", "0:16.0")]


@pytest.mark.timeout(30)
def test_progress_bar_runtime_resumed_job_uses_recorded_totaltime(dashboard_medium):
    """A resumed job's wall time starts from the prior session's recorded totaltime. The prior
    nodes run back to back, so no parallelism column is shown."""
    dashboard = dashboard_medium._dashboard
    now = time.time()
    # Prior session: two sequential nodes. Final wall checkpoint = 90.
    # Resume and a new node starts now - 5s ago.
    job = _make_progress_job([
        (NodeStatus.SUCCESS, 40.0, None, 40.0),    # prior session, interval [0, 40]
        (NodeStatus.SUCCESS, 50.0, None, 90.0),    # prior session, interval [40, 90]
        (NodeStatus.RUNNING, None, now - 5.0, None),  # this session
    ], complete=False)

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = job
        dashboard._update_render_data(dashboard_medium._project)

    dashboard._update_rendable_data()
    dashboard._update_layout()

    with patch("siliconcompiler.report.dashboard.cli.board.time.time", return_value=now):
        rendered = dashboard._render_progress_bar(dashboard._layout)

    runtimes = _runtime_strings(rendered.renderables[0])

    # wall = 90 (baseline) + 5 (active) = 95, total = 40 + 50 + 5 = 95
    # No parallelism (sequential intervals + single running) -> wall column only.
    assert runtimes == [("1:35.0", "")]


@pytest.mark.timeout(30)
def test_progress_bar_runtime_sequential_done_one_running_no_wall(dashboard_medium):
    """No two tasks ever overlapped (sequential done + single running) => single value."""
    dashboard = dashboard_medium._dashboard
    now = time.time()
    job = _make_progress_job([
        (NodeStatus.SUCCESS, 5.0, None, 5.0),    # interval [0, 5]
        (NodeStatus.SUCCESS, 5.0, None, 10.0),   # interval [5, 10]
        (NodeStatus.RUNNING, None, now - 2.0, None),  # only one running, no overlap
    ], complete=False)

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = job
        dashboard._update_render_data(dashboard_medium._project)

    dashboard._update_rendable_data()
    dashboard._update_layout()

    with patch("siliconcompiler.report.dashboard.cli.board.time.time", return_value=now):
        rendered = dashboard._render_progress_bar(dashboard._layout)

    runtimes = _runtime_strings(rendered.renderables[0])
    assert runtimes[0][1] == ""  # cpu column empty -> no parallelism


@pytest.mark.timeout(30)
def test_progress_bar_runtime_two_running_triggers_wall(dashboard_medium):
    """Two simultaneously-running nodes (no done history) trigger wall display."""
    dashboard = dashboard_medium._dashboard
    now = time.time()
    job = _make_progress_job([
        (NodeStatus.RUNNING, None, now - 3.0, None),
        (NodeStatus.RUNNING, None, now - 2.0, None),
    ], complete=False)

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = job
        dashboard._update_render_data(dashboard_medium._project)

    dashboard._update_rendable_data()
    dashboard._update_layout()

    with patch("siliconcompiler.report.dashboard.cli.board.time.time", return_value=now):
        rendered = dashboard._render_progress_bar(dashboard._layout)

    runtimes = _runtime_strings(rendered.renderables[0])
    assert runtimes[0][1] != ""  # cpu column populated -> parallelism detected


@pytest.mark.timeout(30)
def test_progress_bar_runtime_overlapping_done_triggers_wall(dashboard_medium):
    """Two completed nodes with overlapping wall intervals trigger wall display."""
    dashboard = dashboard_medium._dashboard
    # node A: wall interval [0, 10] (totaltime=10, tasktime=10)
    # node B: wall interval [5, 15] (totaltime=15, tasktime=10) -> overlaps [5, 10]
    job = _make_progress_job([
        (NodeStatus.SUCCESS, 10.0, None, 10.0),
        (NodeStatus.SUCCESS, 10.0, None, 15.0),
    ], complete=True)

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = job
        dashboard._update_render_data(dashboard_medium._project, complete=True)

    dashboard._update_rendable_data()
    dashboard._update_layout()

    rendered = dashboard._render_progress_bar(dashboard._layout)
    runtimes = _runtime_strings(rendered.renderables[0])
    assert runtimes[0][1] != ""


@pytest.mark.timeout(30)
def test_progress_bar_runtime_no_data_shows_zero(dashboard_medium):
    """Pending job with no data: both total and wall are 0, single value displayed."""
    dashboard = dashboard_medium._dashboard
    job = _make_progress_job([
        (NodeStatus.PENDING, None, None, None),
        (NodeStatus.PENDING, None, None, None),
    ], complete=False)

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = job
        dashboard._update_render_data(dashboard_medium._project)

    dashboard._update_rendable_data()
    dashboard._update_layout()

    rendered = dashboard._render_progress_bar(dashboard._layout)
    runtimes = _runtime_strings(rendered.renderables[0])

    assert runtimes == [("0:00.0", "")]


@pytest.mark.timeout(30)
def test_get_job_records_totaltime_metric(mock_project, fake_console):
    """_get_job should populate node['time']['totaltime'] from the totaltime metric."""
    mock_project.set("record", "status", "success", step="route.global", index=0)
    mock_project.set("metric", "tasktime", 12.5, step="route.global", index=0)
    mock_project.set("metric", "totaltime", 42.0, step="route.global", index=0)

    dashboard = MPManager.get_dashboard()
    job = dashboard._get_job(mock_project)

    matched = [n for n in job.nodes if n["step"] == "route.global"]
    assert len(matched) == 1
    assert matched[0]["time"]["duration"] == 12.5
    assert matched[0]["time"]["totaltime"] == 42.0


@pytest.mark.timeout(30)
def test_render_job_dashboard_multi_job_limit_progress(
        mock_running_job_lg, mock_running_job_lg_second,
        dashboard_xsmall):
    """Test that the job dashboard is created properly"""
    dashboard = dashboard_xsmall._dashboard

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = mock_running_job_lg
        dashboard._update_render_data(dashboard_xsmall._project)

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = mock_running_job_lg_second
        dashboard._update_render_data(dashboard_xsmall._project)

    dashboard._update_rendable_data()
    dashboard._update_layout()

    assert dashboard._layout.job_board_height == 0
    # Ensure to show just one job
    assert dashboard._layout.progress_bar_height == 2
    assert dashboard._layout.log_height == 0

    progress_bars = dashboard._render_progress_bar(dashboard._layout)

    assert isinstance(progress_bars, Group)
    assert len(progress_bars.renderables) == 2

    progress = progress_bars.renderables[0]
    assert isinstance(progress, Progress)
    assert len(progress._tasks) == 1


@pytest.mark.timeout(30)
def test_get_rendable_xsmall_dashboard_running(mock_running_job_lg, dashboard_xsmall):
    """Test that on xtra small dashboard display only the progress bar."""
    dashboard = dashboard_xsmall._dashboard

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = mock_running_job_lg
        dashboard_xsmall.set_logger(None)
        dashboard._update_render_data(dashboard_xsmall._project)

    dashboard._update_rendable_data()
    rendable = dashboard._get_rendable()

    assert isinstance(rendable, Group)
    assert len(rendable.renderables) == 1

    # Verify the order
    progress = rendable.renderables[0]

    assert isinstance(progress, Group)

    assert len(progress.renderables) == 2
    assert isinstance(progress.renderables[0], Progress)
    assert isinstance(progress.renderables[1], Padding)

    progress.renderables[0]


@pytest.mark.timeout(30)
def test_get_rendable_small_dashboard_running(mock_running_job_lg, dashboard_small):
    """On smaller dashboards that barely fit the jobs, don't display the log"""
    dashboard = dashboard_small._dashboard

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = mock_running_job_lg
        dashboard_small.set_logger(None)
        dashboard._update_render_data(dashboard_small._project)

    logger = logging.getLogger("test")
    logger.setLevel(logging.INFO)
    dashboard_small.set_logger(logger)

    for i in range(100):
        logger.log(logging.INFO, f"{i}th row")

    dashboard._update_rendable_data()
    rendable = dashboard._get_rendable()

    assert isinstance(rendable, Group)
    assert len(rendable.renderables) == 3

    job_board = rendable.renderables[0]
    assert isinstance(job_board, Group)
    assert len(job_board.renderables) == 2
    assert isinstance(job_board.renderables[0], Table)
    assert isinstance(job_board.renderables[1], Padding)
    assert job_board.renderables[0].row_count == 3

    progress = rendable.renderables[1]
    assert isinstance(progress, Group)
    assert len(progress.renderables) == 2
    assert isinstance(progress.renderables[0], Progress)
    assert isinstance(progress.renderables[1], Padding)

    log = rendable.renderables[2]
    assert isinstance(log, Table)
    assert log.row_count == 6


@pytest.mark.timeout(30)
def test_get_rendable_medium_dashboard_running(mock_running_job_lg, dashboard_medium):
    """On medium and large dashboards display everything, with proper padding."""
    dashboard = dashboard_medium._dashboard

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = mock_running_job_lg
        dashboard_medium.set_logger(None)
        dashboard._update_render_data(dashboard_medium._project)

    logger = logging.getLogger("test")
    logger.setLevel(logging.INFO)
    dashboard_medium.set_logger(logger)

    for i in range(100):
        logger.log(logging.INFO, f"{i}th row")

    dashboard._update_rendable_data()
    rendable = dashboard._get_rendable()

    assert isinstance(rendable, Group)
    assert len(rendable.renderables) == 3

    # Verify the order
    job_board = rendable.renderables[0]
    progress = rendable.renderables[1]
    log = rendable.renderables[2]

    assert isinstance(job_board, Group)
    assert len(job_board.renderables) == 2
    assert isinstance(job_board.renderables[0], Table)
    assert isinstance(job_board.renderables[1], Padding)
    assert job_board.renderables[0].row_count == 16

    assert isinstance(progress, Group)
    assert len(progress.renderables) == 2
    assert isinstance(progress.renderables[0], Progress)
    assert isinstance(progress.renderables[1], Padding)

    assert isinstance(log, Table)
    assert log.row_count == 19


@pytest.mark.timeout(30)
def test_get_rendable_xsmall_dashboard_finished_success(mock_finished_job_passed, dashboard_xsmall):
    dashboard = dashboard_xsmall._dashboard

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = mock_finished_job_passed
        dashboard._update_render_data(dashboard_xsmall._project)

    dashboard._update_rendable_data()
    rendable = dashboard._get_rendable()

    assert isinstance(rendable, Group)
    assert len(rendable.renderables) == 1

    # Display Summary
    assert isinstance(rendable.renderables[0], Group)


@pytest.mark.timeout(30)
def test_get_rendable_small_dashboard_finished_success(mock_finished_job_passed, dashboard_small):
    dashboard = dashboard_small._dashboard

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = mock_finished_job_passed
        dashboard._update_render_data(dashboard_small._project)

    dashboard._update_rendable_data()
    rendable = dashboard._get_rendable()

    assert isinstance(rendable, Group)
    assert len(rendable.renderables) == 3

    jobs = rendable.renderables[0]
    assert isinstance(jobs, Group)
    assert len(jobs.renderables) == 2
    assert isinstance(jobs.renderables[0], Table)
    assert isinstance(jobs.renderables[1], Padding)

    # Display Log
    assert isinstance(rendable.renderables[1], Group)
    assert isinstance(rendable.renderables[2], Table)


@pytest.mark.timeout(30)
def test_get_rendable_medium_dashboard_finished_success(mock_finished_job_passed, dashboard_medium):
    dashboard = dashboard_medium._dashboard

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = mock_finished_job_passed
        dashboard._update_render_data(dashboard_medium._project)

    dashboard._update_rendable_data()
    rendable = dashboard._get_rendable()

    assert isinstance(rendable, Group)
    assert len(rendable.renderables) == 3

    jobs = rendable.renderables[0]
    assert isinstance(jobs, Group)
    assert len(jobs.renderables) == 2
    assert isinstance(jobs.renderables[0], Table)
    assert isinstance(jobs.renderables[1], Padding)

    # Display Log
    assert isinstance(rendable.renderables[1], Group)
    assert isinstance(rendable.renderables[2], Table)


@pytest.mark.timeout(30)
def test_get_rendable_xsmall_dashboard_finished_fail(mock_finished_job_fail, dashboard_xsmall):
    dashboard = dashboard_xsmall._dashboard

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = mock_finished_job_fail
        dashboard._update_render_data(dashboard_xsmall._project)

    dashboard._update_rendable_data()
    rendable = dashboard._get_rendable()

    assert isinstance(rendable, Group)
    assert len(rendable.renderables) == 1

    # Display Done
    progress = rendable.renderables[0]
    assert len(progress.renderables) == 2
    assert isinstance(progress.renderables[0], Progress)
    assert isinstance(progress.renderables[1], Padding)


@pytest.mark.timeout(30)
def test_layout_limit_jobs():
    layout = Layout()

    layout.update(15, 120, 50, 20)
    assert layout.job_board_height == 3
    assert layout.progress_bar_height == 9
    assert layout.log_height == 3


@pytest.mark.timeout(30)
def test_layout_1to1_jobs():
    layout = Layout()

    layout.update(40, 120, 20, 20)
    assert layout.job_board_height == 9
    assert layout.progress_bar_height == 21
    assert layout.log_height == 10


@pytest.mark.timeout(30)
def test_layout_normal_size():
    layout = Layout()

    layout.update(50, 120, 15, 5)
    assert layout.job_board_height == 18
    assert layout.progress_bar_height == 6
    assert layout.log_height == 26


@pytest.mark.timeout(30)
def test_get_job(mock_project, fake_console):
    dashboard = MPManager.get_dashboard()

    job = dashboard._get_job(mock_project)
    assert isinstance(job, JobData)

    assert job.total == 23
    assert job.error == 0
    assert job.success == 0
    assert job.skipped == 0
    assert job.finished == 0
    assert job.design == "test_design"
    assert job.complete is False
    assert len(job.nodes) == 23


@pytest.mark.timeout(30)
def test_get_job_with_skipped(mock_project, fake_console):
    mock_project.set("record", "status", "skipped", step="route.detailed", index=0)

    dashboard = MPManager.get_dashboard()

    job = dashboard._get_job(mock_project)
    assert isinstance(job, JobData)

    assert job.total == 23
    assert job.error == 0
    assert job.success == 1
    assert job.skipped == 1
    assert job.finished == 1
    assert job.design == "test_design"
    assert job.complete is False
    assert len(job.nodes) == 22


@pytest.mark.timeout(30)
def test_get_job_with_status(mock_project, fake_console):
    mock_project.set("record", "status", "success", step="route.global", index=0)
    mock_project.set("record", "status", "skipped", step="route.detailed", index=0)
    mock_project.set("record", "status", "error", step="write.views", index=0)

    dashboard = MPManager.get_dashboard()

    job = dashboard._get_job(mock_project)
    assert isinstance(job, JobData)

    assert job.total == 23
    assert job.error == 1
    assert job.success == 2
    assert job.skipped == 1
    assert job.finished == 3
    assert job.design == "test_design"
    assert job.complete is False
    assert len(job.nodes) == 22


@pytest.mark.timeout(30)
def test_get_job_topology_cached(mock_project, fake_console):
    """_get_job reuses the topology cached for a job across status changes that do
    not add or remove SKIPPED nodes."""
    dashboard = MPManager.get_dashboard()

    dashboard._get_job(mock_project)
    project_id = os.path.join(builddir(mock_project), "test_design", "test_job")
    assert project_id in dashboard._topology_cache
    cached = dashboard._topology_cache[project_id]

    # A status flip that is NOT skipped must reuse the cached topology
    # (same object identity).
    mock_project.set("record", "status", "success", step="route.global", index=0)
    dashboard._get_job(mock_project)
    assert dashboard._topology_cache[project_id] is cached

    mock_project.set("record", "status", "error", step="write.views", index=0)
    dashboard._get_job(mock_project)
    assert dashboard._topology_cache[project_id] is cached


@pytest.mark.timeout(30)
def test_get_job_topology_invalidated_by_skipped(mock_project, fake_console):
    """Introducing a SKIPPED node changes which inputs downstream nodes see
    (RuntimeFlowgraph.get_node_inputs walks past skipped predecessors), so
    the topology cache must be rebuilt when the SKIPPED set changes."""
    dashboard = MPManager.get_dashboard()

    dashboard._get_job(mock_project)
    project_id = os.path.join(builddir(mock_project), "test_design", "test_job")
    first = dashboard._topology_cache[project_id]

    mock_project.set("record", "status", "skipped", step="route.detailed", index=0)
    dashboard._get_job(mock_project)
    second = dashboard._topology_cache[project_id]

    assert second is not first
    assert first.signature != second.signature


@pytest.mark.timeout(30)
def test_get_job_topology_distance_walk_runs_once(mock_project, fake_console,
                                                  monkeypatch):
    """Status-only refreshes after the first _get_job neither rebuild the flow topology nor rerun
    its recursive distance walk."""
    dashboard = MPManager.get_dashboard()
    real_get_exec_order = RuntimeFlowgraph.get_execution_order
    exec_calls = []

    def counting(self, *args, **kwargs):
        exec_calls.append(self)
        return real_get_exec_order(self, *args, **kwargs)

    # get_execution_order runs only on a cache miss, so its call count is the rebuild count.
    monkeypatch.setattr(RuntimeFlowgraph, "get_execution_order", counting)

    # First call: cache miss -- get_execution_order must be invoked.
    dashboard._get_job(mock_project)
    after_seed = len(exec_calls)
    assert after_seed >= 1
    project_id = os.path.join(builddir(mock_project), "test_design", "test_job")
    seeded = dashboard._topology_cache[project_id]

    # Status-only refreshes: cache hits -- must reuse the same _FlowTopology
    # object and must not invoke get_execution_order again.
    dashboard._get_job(mock_project)
    mock_project.set("record", "status", "running",
                     step="floorplan.init", index=0)
    dashboard._get_job(mock_project)
    mock_project.set("record", "status", "success",
                     step="floorplan.init", index=0)
    dashboard._get_job(mock_project)

    assert len(exec_calls) == after_seed, (
        f"get_execution_order called {len(exec_calls)} times, expected "
        f"{after_seed} (one per real topology rebuild)"
    )
    assert dashboard._topology_cache[project_id] is seeded, (
        "Topology object identity changed despite no structural change"
    )


@pytest.mark.timeout(30)
def test_get_job_status_counts_correct_with_cache(mock_project, fake_console):
    """Status-derived counters (success/error/finished/visible) must update
    on every call even when the topology cache is reused -- they are
    deliberately *not* part of the cache."""
    dashboard = MPManager.get_dashboard()

    job0 = dashboard._get_job(mock_project)
    assert job0.success == 0
    assert job0.finished == 0

    mock_project.set("record", "status", "success", step="route.global", index=0)
    job1 = dashboard._get_job(mock_project)
    assert job1.success == 1
    assert job1.finished == 1

    mock_project.set("record", "status", "error", step="write.views", index=0)
    job2 = dashboard._get_job(mock_project)
    assert job2.error == 1
    assert job2.success == 1
    assert job2.finished == 2


@pytest.mark.timeout(30)
def test_get_job_priority_reflects_status_changes(mock_project, fake_console):
    """node_priority is recomputed from cached node_dists on every call so
    that running/error nodes float to the top of the display even though
    the underlying topology was cached."""
    dashboard = MPManager.get_dashboard()

    # First call: nothing is running, nothing has errored, so entry nodes
    # are the only priority-0 nodes.
    job_initial = dashboard._get_job(mock_project)
    initial_priorities = {
        (node["step"], node["index"]): node["print"]["priority"]
        for node in job_initial.nodes
    }

    # Pick a deep, non-entry node to set ERROR on; its priority should
    # drop to 0 (errors are part of the priority-0 startnode set).
    target = ("write.views", "0")
    assert initial_priorities.get(target, 1) > 0

    mock_project.set("record", "status", "error",
                     step=target[0], index=target[1])
    job_after = dashboard._get_job(mock_project)

    after_priorities = {
        (node["step"], node["index"]): node["print"]["priority"]
        for node in job_after.nodes
    }
    assert after_priorities[target] == 0


@pytest.mark.timeout(30)
def test_get_job_separate_projects_use_separate_cache_entries(
        mock_project, fake_console):
    """Two jobs of one design each get their own cached topology."""
    dashboard = MPManager.get_dashboard()

    dashboard._get_job(mock_project)
    mock_project.set('option', 'jobname', 'other_job')
    dashboard._get_job(mock_project)

    root = os.path.join(builddir(mock_project), "test_design")
    assert os.path.join(root, "test_job") in dashboard._topology_cache
    assert os.path.join(root, "other_job") in dashboard._topology_cache


@pytest.mark.timeout(30)
def test_render_help_full_height(mock_project, fake_console):
    """Test rendering help display with full height (banner, authors, version, table)"""
    dashboard = MPManager.get_dashboard()

    layout = Layout()
    layout.height = 50  # Enough for all sections

    help_group = dashboard._render_help(layout)

    assert isinstance(help_group, list)
    # Should have banner, authors, version, and table
    assert len(help_group) == 4
    assert isinstance(help_group[0], Padding)  # Banner
    assert isinstance(help_group[1], Padding)  # Authors
    assert isinstance(help_group[2], Padding)  # Version
    assert isinstance(help_group[3], Table)   # Help table


@pytest.mark.timeout(30)
def test_render_help_medium_height(mock_project, fake_console):
    """Test rendering help display with medium height (banner, authors, table)"""
    dashboard = MPManager.get_dashboard()

    layout = Layout()
    layout.height = 21  # Enough for banner, authors, and table but not version

    help_group = dashboard._render_help(layout)

    assert isinstance(help_group, list)
    # Should have banner, authors, and table (no version)
    assert len(help_group) == 3
    assert isinstance(help_group[0], Padding)  # Banner
    assert isinstance(help_group[1], Padding)  # Authors
    assert isinstance(help_group[2], Table)   # Help table


@pytest.mark.timeout(30)
def test_render_help_small_height(mock_project, fake_console):
    """Test rendering help display with small height (banner and table only)"""
    dashboard = MPManager.get_dashboard()

    layout = Layout()
    layout.height = 19  # Enough for banner and table only

    help_group = dashboard._render_help(layout)

    assert isinstance(help_group, list)
    # Should have banner and table only
    assert len(help_group) == 2
    assert isinstance(help_group[0], Padding)  # Banner
    assert isinstance(help_group[1], Table)   # Help table


@pytest.mark.timeout(30)
def test_render_help_minimal_height(mock_project, fake_console):
    """Test rendering help display with minimal height (table only)"""
    dashboard = MPManager.get_dashboard()

    layout = Layout()
    layout.height = 12  # Only enough for table

    help_group = dashboard._render_help(layout)

    assert isinstance(help_group, list)
    # Should have table only
    assert len(help_group) == 1
    assert isinstance(help_group[0], Table)   # Help table


@pytest.mark.timeout(30)
def test_render_help_table_content(mock_project, fake_console):
    """Test that help table contains expected key bindings"""
    dashboard = MPManager.get_dashboard()

    layout = Layout()
    layout.height = 50

    help_group = dashboard._render_help(layout)
    table = help_group[3]  # Last element is the table

    # Check table has correct structure
    assert table.title == "Dashboard Help"
    assert len(table.columns) == 2
    assert table.row_count == 4  # Should have 4 key bindings

    # Verify table content by rendering it
    io_file = io.StringIO()
    console = Console(file=io_file, width=120)
    console.print(table)
    output = io_file.getvalue()

    # Check for expected key bindings
    assert "h" in output
    assert "Toggle showing this help information" in output
    assert "j" in output
    assert "Toggle showing job details" in output
    assert "n" in output
    assert "Toggle showing node details" in output
    assert "l" in output
    assert "Toggle showing log details" in output


@pytest.mark.timeout(30)
def test_handle_keyboard_toggle_help(mock_project, fake_console):
    """Test keyboard handler toggles help view on 'h' key"""
    dashboard = MPManager.get_dashboard()

    assert dashboard._Board__view == View.NORMAL

    with patch.object(Keyboard, "check_key", return_value="h"):
        dashboard._handle_keyboard()

    assert dashboard._Board__view == View.HELP

    with patch.object(Keyboard, "check_key", return_value="h"):
        dashboard._handle_keyboard()

    assert dashboard._Board__view == View.NORMAL


@pytest.mark.timeout(30)
def test_handle_keyboard_toggle_help_uppercase(mock_project, fake_console):
    """Test keyboard handler handles uppercase 'H' key"""
    dashboard = MPManager.get_dashboard()

    assert dashboard._Board__view == View.NORMAL

    with patch.object(Keyboard, "check_key", return_value="H"):
        dashboard._handle_keyboard()

    assert dashboard._Board__view == View.HELP


@pytest.mark.timeout(30)
def test_handle_keyboard_toggle_progress_bar(mock_project, fake_console):
    """Test keyboard handler toggles progress bar on 'j' key"""
    dashboard = MPManager.get_dashboard()

    initial_state = dashboard._layout.show_progress_bar

    with patch.object(Keyboard, "check_key", return_value="j"):
        dashboard._handle_keyboard()

    assert dashboard._layout.show_progress_bar != initial_state


@pytest.mark.timeout(30)
def test_handle_keyboard_toggle_log(mock_project, fake_console):
    """Test keyboard handler toggles log on 'l' key"""
    dashboard = MPManager.get_dashboard()

    initial_state = dashboard._layout.show_log

    with patch.object(Keyboard, "check_key", return_value="l"):
        dashboard._handle_keyboard()

    assert dashboard._layout.show_log != initial_state


@pytest.mark.timeout(30)
def test_handle_keyboard_toggle_jobboard(mock_project, fake_console):
    """Test keyboard handler toggles jobboard on 'n' key"""
    dashboard = MPManager.get_dashboard()

    initial_state = dashboard._layout.show_jobboard

    with patch.object(Keyboard, "check_key", return_value="n"):
        dashboard._handle_keyboard()

    assert dashboard._layout.show_jobboard != initial_state


@pytest.mark.timeout(30)
def test_handle_keyboard_no_key(mock_project, fake_console):
    """Test keyboard handler does nothing when no key is pressed"""
    dashboard = MPManager.get_dashboard()

    initial_view = dashboard._Board__view
    initial_progress = dashboard._layout.show_progress_bar
    initial_log = dashboard._layout.show_log
    initial_jobboard = dashboard._layout.show_jobboard

    with patch.object(Keyboard, "check_key", return_value=None):
        dashboard._handle_keyboard()

    # Nothing should change
    assert dashboard._Board__view == initial_view
    assert dashboard._layout.show_progress_bar == initial_progress
    assert dashboard._layout.show_log == initial_log
    assert dashboard._layout.show_jobboard == initial_jobboard


@pytest.mark.timeout(30)
def test_handle_keyboard_unknown_key(mock_project, fake_console):
    """Test keyboard handler ignores unknown keys"""
    dashboard = MPManager.get_dashboard()

    initial_view = dashboard._Board__view
    initial_progress = dashboard._layout.show_progress_bar
    initial_log = dashboard._layout.show_log
    initial_jobboard = dashboard._layout.show_jobboard

    with patch.object(Keyboard, "check_key", return_value="x"):
        dashboard._handle_keyboard()

    # Nothing should change
    assert dashboard._Board__view == initial_view
    assert dashboard._layout.show_progress_bar == initial_progress
    assert dashboard._layout.show_log == initial_log
    assert dashboard._layout.show_jobboard == initial_jobboard


@pytest.mark.timeout(30)
def test_get_rendable_help_view(mock_project, mock_running_job_lg, dashboard_medium):
    """Test that _get_rendable returns help when view is HELP"""
    dashboard = dashboard_medium._dashboard

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = mock_running_job_lg
        dashboard._update_render_data(mock_project)

    dashboard._update_rendable_data()

    # Set view to HELP
    dashboard._Board__view = View.HELP

    rendable = dashboard._get_rendable()

    # Should return help display
    assert isinstance(rendable, Group)
    # Help display has at least the table
    assert len(rendable.renderables) >= 1
    assert isinstance(rendable.renderables[-1], Table)  # Last element should be help table

    # Verify it's actually help by checking table title
    assert rendable.renderables[-1].title == "Dashboard Help"


@pytest.mark.timeout(30)
def test_log_buffer_get_lines_with_limit():
    """Test LogBuffer.get_lines with a specific line limit"""
    event = threading.Event()
    buffer = LogBuffer(queue.Queue(), n=10, event=event)

    # Add more lines than the limit
    for i in range(15):
        buffer.add_line(f"line {i}")

    # Get only last 5 lines
    lines = buffer.get_lines(lines=5)
    assert len(lines) == 5
    assert "line 14" in lines[-1]


@pytest.mark.timeout(30)
def test_log_buffer_get_lines_all():
    """Test LogBuffer.get_lines returns all lines when no limit specified"""
    event = threading.Event()
    buffer = LogBuffer(queue.Queue(), n=10, event=event)

    for i in range(8):
        buffer.add_line(f"line {i}")

    # Get all lines
    lines = buffer.get_lines()
    assert len(lines) == 8


@pytest.mark.timeout(30)
def test_log_buffer_queue_not_empty():
    """Test LogBuffer handles non-empty queue after get_lines"""
    event = threading.Event()
    buffer = LogBuffer(queue.Queue(), n=10, event=event)

    # Add lines
    buffer.add_line("line 1")

    # Get lines but don't exhaust queue
    buffer.queue.put("line 2")
    buffer.get_lines()

    # Event should still be set since queue isn't empty
    assert event.is_set()


@pytest.mark.timeout(30)
def test_render_log_zero_height(mock_running_job_lg, dashboard_medium):
    """Test _render_log returns None when log_height is 0"""
    dashboard = dashboard_medium._dashboard

    layout = Layout()
    layout.log_height = 0

    result = dashboard._render_log(layout)
    assert result is None


@pytest.mark.timeout(30)
def test_render_job_dashboard_zero_height(mock_project, mock_running_job_lg, dashboard_medium):
    """Test _render_job_dashboard returns None when job_board_height is 0"""
    dashboard = dashboard_medium._dashboard

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = mock_running_job_lg
        dashboard._update_render_data(mock_project)

    dashboard._update_rendable_data()

    layout = Layout()
    layout.job_board_height = 0

    result = dashboard._render_job_dashboard(layout)
    assert result is None


@pytest.mark.timeout(30)
def test_render_job_dashboard_no_nodes(mock_project, dashboard_medium):
    """Test _render_job_dashboard returns None when there are no nodes"""
    dashboard = dashboard_medium._dashboard

    # Empty job data
    empty_job = JobData()
    empty_job.total = 0
    empty_job.visible = 0
    empty_job.nodes = []

    with patch.object(Board, "_get_job") as mock_job_data:
        mock_job_data.return_value = empty_job
        dashboard._update_render_data(mock_project)

    dashboard._update_rendable_data()

    layout = Layout()
    layout.job_board_height = 10

    result = dashboard._render_job_dashboard(layout)
    assert result is None


@pytest.mark.timeout(30)
def test_update_rendable_data_no_jobs(mock_project, fake_console):
    """Test _update_rendable_data returns early when no jobs"""
    dashboard = MPManager.get_dashboard()

    # Set data_modified to False so no jobs are copied
    dashboard._board_info.data_modified = False

    dashboard._update_rendable_data()

    # Should have no jobs in render data
    assert len(dashboard._render_data.jobs) == 0


def _info_record(msg="hello"):
    return logging.LogRecord(
        name="test", level=logging.INFO, pathname=__file__, lineno=1,
        msg=msg, args=None, exc_info=None)


@pytest.mark.timeout(30)
def test_log_buffer_handler_uses_own_formatter_when_no_source():
    buffer = LogBuffer(queue.Queue(), n=10)
    handler = buffer.make_handler(None)
    handler.setFormatter(logging.Formatter("OWN:%(message)s"))

    assert handler.format(_info_record("hi")) == "OWN:hi"


@pytest.mark.timeout(30)
def test_log_buffer_handler_delegates_to_formatter_source():
    """When formatter_source is set, the handler formats with the source's
    current formatter rather than its own."""
    source = logging.Handler()
    source.setFormatter(logging.Formatter("SRC:%(message)s"))

    buffer = LogBuffer(queue.Queue(), n=10)
    handler = buffer.make_handler(None, formatter_source=source)
    handler.setFormatter(logging.Formatter("OWN:%(message)s"))

    assert handler.format(_info_record("hi")) == "SRC:hi"


@pytest.mark.timeout(30)
def test_log_buffer_handler_tracks_source_formatter_changes():
    """The whole point of formatter_source: when the source's formatter is
    swapped out mid-run, the dashboard handler picks up the new formatter
    on its very next emit, with no explicit synchronization."""
    source = logging.Handler()
    source.setFormatter(logging.Formatter("A:%(message)s"))

    buffer = LogBuffer(queue.Queue(), n=10)
    handler = buffer.make_handler(None, formatter_source=source)

    assert handler.format(_info_record("hi")) == "A:hi"
    source.setFormatter(logging.Formatter("B:%(message)s"))
    assert handler.format(_info_record("hi")) == "B:hi"


@pytest.mark.timeout(30)
def test_log_buffer_handler_falls_back_when_source_has_no_formatter():
    """If formatter_source is set but the source has no formatter attached,
    fall back to the handler's own formatter rather than raising."""
    source = logging.Handler()  # no formatter set

    buffer = LogBuffer(queue.Queue(), n=10)
    handler = buffer.make_handler(None, formatter_source=source)
    handler.setFormatter(logging.Formatter("OWN:%(message)s"))

    assert handler.format(_info_record("hi")) == "OWN:hi"


@pytest.mark.timeout(30)
def test_set_logger_adds_dashboard_handler_without_removing_terminal(
        mock_project, fake_console):
    """Attaching must not swap or detach the project's terminal handler --
    other components (scheduler, slurm, docker, remote) hold references to
    it and would break if it disappeared."""
    with patch("threading.Thread"):
        dash = CliDashboard(mock_project)
    terminal = mock_project._logger_console

    dash.set_logger(mock_project.logger)

    assert mock_project._logger_console is terminal, \
        "terminal handler must not be swapped"
    assert terminal in mock_project.logger.handlers
    assert dash._dashboard_handler in mock_project.logger.handlers
    assert dash._terminal_handler is terminal


@pytest.mark.timeout(30)
def test_set_logger_installs_active_suppress_filter(mock_project, fake_console):
    """The terminal handler stays attached but is silenced via a filter so
    its writes don't corrupt the rich Live display."""
    with patch("threading.Thread"):
        dash = CliDashboard(mock_project)

    dash.set_logger(mock_project.logger)

    assert dash._suppress_filter in mock_project._logger_console.filters
    assert dash._suppress_filter.active is True


@pytest.mark.timeout(30)
def test_set_logger_idempotent_on_repeat_call(mock_project, fake_console):
    """Calling set_logger twice with the same logger must not double-attach
    the handler or stack duplicate filters."""
    with patch("threading.Thread"):
        dash = CliDashboard(mock_project)

    dash.set_logger(mock_project.logger)
    first_handler = dash._dashboard_handler

    dash.set_logger(mock_project.logger)

    assert dash._dashboard_handler is first_handler
    assert mock_project.logger.handlers.count(first_handler) == 1
    assert mock_project._logger_console.filters.count(dash._suppress_filter) == 1


@pytest.mark.timeout(30)
def test_set_logger_moves_handler_when_swapping_loggers(mock_project, fake_console):
    """Re-attaching to a different logger must move the dashboard handler
    rather than leaving it leaked on the old one. The project's logger is
    invariant in practice, but the move keeps the contract self-consistent."""
    with patch("threading.Thread"):
        dash = CliDashboard(mock_project)

    dash.set_logger(mock_project.logger)
    handler = dash._dashboard_handler
    other = logging.getLogger("test_set_logger_moves_handler_when_swapping_loggers")
    other.handlers = []

    dash.set_logger(other)

    assert dash._dashboard_handler is handler
    assert handler not in mock_project.logger.handlers
    assert handler in other.handlers
    assert dash._logger is other


@pytest.mark.timeout(30)
def test_set_logger_none_detaches(mock_project, fake_console):
    with patch("threading.Thread"):
        dash = CliDashboard(mock_project)

    dash.set_logger(mock_project.logger)
    attached = dash._dashboard_handler
    assert attached is not None

    dash.set_logger(None)

    assert dash._dashboard_handler is None
    assert attached not in mock_project.logger.handlers
    assert dash._suppress_filter not in mock_project._logger_console.filters
    assert dash._suppress_filter.active is False


@pytest.mark.timeout(30)
def test_detach_logger_undoes_attach(mock_project, fake_console):
    with patch("threading.Thread"):
        dash = CliDashboard(mock_project)
    terminal = mock_project._logger_console
    handlers_before = list(mock_project.logger.handlers)

    dash.set_logger(mock_project.logger)
    dash._detach_logger()

    assert list(mock_project.logger.handlers) == handlers_before
    # The dashboard's suppression is gone; the terminal handler keeps only the
    # quiet filter it is built with.
    assert dash._suppress_filter not in terminal.filters
    assert dash._dashboard_handler is None
    assert dash._terminal_handler is None
    assert dash._suppress_filter.active is False


@pytest.mark.timeout(30)
def test_detach_logger_is_idempotent(mock_project, fake_console):
    """Calling _detach_logger when nothing is attached must not raise."""
    with patch("threading.Thread"):
        dash = CliDashboard(mock_project)

    dash._detach_logger()
    dash._detach_logger()


@pytest.mark.timeout(30)
def test_attach_detach_attach_cycle(mock_project, fake_console):
    """A second attach after detach should produce the same end-state as
    the first -- this is what the future user-quit + resume path relies on."""
    with patch("threading.Thread"):
        dash = CliDashboard(mock_project)
    terminal = mock_project._logger_console

    dash.set_logger(mock_project.logger)
    first_handler = dash._dashboard_handler
    dash._detach_logger()
    dash.set_logger(mock_project.logger)
    second_handler = dash._dashboard_handler

    assert second_handler is not None
    # The handler instance may be reused or new -- either is fine. What
    # matters is the end-state: attached to logger, filter active.
    assert second_handler in mock_project.logger.handlers
    assert dash._suppress_filter in terminal.filters
    assert dash._suppress_filter.active is True
    # And the first handler should not be lingering on the logger.
    if second_handler is not first_handler:
        assert first_handler not in mock_project.logger.handlers


@pytest.mark.timeout(30)
def test_terminal_output_suppressed_during_attach_resumed_after_detach(
        mock_project, fake_console):
    """End-to-end: records reach the terminal stream before attach, are
    silenced while attached, and flow again after detach."""
    with patch("threading.Thread"):
        dash = CliDashboard(mock_project)
    terminal = mock_project._logger_console

    # Redirect the terminal handler's stream so we can inspect what it wrote.
    captured = io.StringIO()
    terminal.stream = captured

    mock_project.logger.info("BEFORE")
    before_len = len(captured.getvalue())
    assert "BEFORE" in captured.getvalue()

    dash.set_logger(mock_project.logger)
    mock_project.logger.info("DURING")
    # Nothing new should have been written to the terminal stream.
    assert len(captured.getvalue()) == before_len

    dash._detach_logger()
    mock_project.logger.info("AFTER")
    assert "AFTER" in captured.getvalue()


@pytest.mark.timeout(30)
def test_should_disable_no_flow():
    design = Design("testdesign")
    with design.active_fileset("rtl"):
        design.set_topmodule("top")
        design.add_file("top.v")

    proj = Project(design)

    # No flow set, so there is nothing to inspect.
    assert CliDashboard.should_disable(proj) is False


@pytest.mark.timeout(30)
def test_should_disable_no_breakpoint():
    proj = _project_with_flow()

    assert CliDashboard.should_disable(proj) is False


@pytest.mark.timeout(30)
def test_should_disable_with_breakpoint(project_logger, caplog):
    proj = _project_with_flow()

    project_logger(proj)

    proj.set("option", "breakpoint", True, step="faux")

    assert CliDashboard.should_disable(proj) is True
    assert "Disabling dashboard due to breakpoints at: faux/0" in caplog.text


@pytest.mark.parametrize("running", [False, True])
def test_run_started_opens_dashboard(fake_console, running):
    """A run opens the dashboard as setup begins, unless another run already has, and
    attaches the logger, but paints nothing until its nodes are set up."""
    proj = _project_with_flow()
    with patch("threading.Thread"):
        dashboard = CliDashboard(proj)

    with patch.object(CliDashboard, "is_running", return_value=running), \
            patch.object(CliDashboard, "open_dashboard") as open_dashboard, \
            patch.object(CliDashboard, "set_logger") as set_logger, \
            patch.object(CliDashboard, "update_manifest") as update_manifest, \
            patch.object(CliDashboard, "stop") as stop:
        dashboard.run_started(proj)

    assert open_dashboard.called is not running
    set_logger.assert_called_with(proj.logger)
    update_manifest.assert_not_called()
    stop.assert_not_called()


def test_run_started_headless(mock_project, monkeypatch):
    """Without a terminal a run neither opens the dashboard nor builds its nodes to look for
    breakpoints."""
    monkeypatch.setattr(Console, "is_terminal", False)
    with patch("threading.Thread"):
        dashboard = CliDashboard(mock_project)

    with patch.object(CliDashboard, "should_disable") as should_disable, \
            patch.object(CliDashboard, "open_dashboard") as open_dashboard:
        dashboard.run_started(mock_project)

    should_disable.assert_not_called()
    open_dashboard.assert_not_called()


def test_run_started_with_breakpoint_stays_closed(fake_console, project_logger, caplog):
    """A run with a breakpoint leaves the terminal to it."""
    proj = _project_with_flow()
    project_logger(proj)
    proj.set("option", "breakpoint", True, step="faux")
    with patch("threading.Thread"):
        dashboard = CliDashboard(proj)

    with patch.object(CliDashboard, "open_dashboard") as open_dashboard, \
            patch.object(CliDashboard, "stop") as stop:
        dashboard.run_started(proj)

    open_dashboard.assert_not_called()
    stop.assert_called_once_with()
    assert "Disabling dashboard due to breakpoints at: faux/0" in caplog.text


def test_flow_and_node_events_repaint(dashboard, mock_project):
    with patch.object(CliDashboard, "update_manifest") as update_manifest:
        dashboard.flow_started(mock_project)
        dashboard.node_started(mock_project, "syn", "0")
        dashboard.node_finished(mock_project, "syn", "0")

    assert update_manifest.call_count == 3


@pytest.mark.parametrize("error,force", [
    (None, False),
    (ValueError("run failed"), True),
    (KeyboardInterrupt(), False),
    (SystemExit(0), False)])
def test_run_finished_stops_dashboard(dashboard, mock_project, error, force):
    """The end of a run paints its final state and stops the dashboard, dumping the full log
    only for a failure."""
    with patch.object(CliDashboard, "update_manifest") as update_manifest, \
            patch.object(CliDashboard, "stop") as stop:
        dashboard.run_finished(mock_project, error)

    update_manifest.assert_called_once_with()
    stop.assert_called_once_with(force=force)


def test_run_finished_stops_when_paint_fails(dashboard, mock_project):
    """A failing final paint must not leave the dashboard up with the terminal suppressed."""
    with patch.object(CliDashboard, "update_manifest", side_effect=RuntimeError("boom")), \
            patch.object(CliDashboard, "stop") as stop:
        dashboard.run_finished(mock_project, None)

    stop.assert_called_once_with(force=False)


def test_get_job_start_time_from_record(dashboard):
    """A running node's timer starts from its recorded start time; a node that is not running
    shows none."""
    proj = _project_with_flow()
    proj.set("option", "flow", "testflow")
    record = proj.get("record", field="schema")
    record.record_time("faux", "0", "starttime", timestamp=1000.0)

    board = dashboard._dashboard
    proj.set("record", "status", NodeStatus.RUNNING, step="faux", index="0")
    assert board._get_job(proj).nodes[0]["time"]["start"] == 1000.0

    proj.set("record", "status", NodeStatus.PENDING, step="faux", index="0")
    assert board._get_job(proj).nodes[0]["time"]["start"] is None


@pytest.mark.timeout(30)
def test_init_registers_atexit_hook(mock_project, fake_console):
    """__init__ registers a weakref trampoline with atexit so the dashboard is
    torn down on program exit without the atexit registry pinning it alive."""
    with patch("siliconcompiler.report.dashboard.cli.atexit") as mock_atexit, \
            patch("threading.Thread"):
        dash = CliDashboard(mock_project)

    hook = dash._CliDashboard__atexit_func
    assert hook is not None
    mock_atexit.register.assert_called_once_with(hook)


@pytest.mark.timeout(30)
def test_atexit_hook_does_not_pin_dashboard(mock_project, fake_console):
    """The atexit hook must not keep the dashboard alive: dropping the last
    strong reference lets the garbage collector reclaim it (and, transitively,
    its project) even though the hook is still registered. Regression test for
    the WeakMethod trampoline."""
    import gc
    import weakref

    with patch("threading.Thread"):
        dash = CliDashboard(mock_project)

    ref = weakref.ref(dash)
    del dash
    gc.collect()

    assert ref() is None


@pytest.mark.timeout(30)
def test_weak_atexit_call_tolerates_non_bound_method():
    """weak_atexit_call accepts a non-bound callable such as a mock, which WeakMethod rejects,
    and the trampoline calls through to it."""
    from unittest.mock import MagicMock
    from siliconcompiler.report.dashboard import weak_atexit_call

    target = MagicMock()
    trampoline = weak_atexit_call(target)  # must not raise
    trampoline()
    target.assert_called_once_with()


@pytest.mark.timeout(30)
def test_construct_with_patched_stop_does_not_raise(mock_project, fake_console):
    """Constructing a CliDashboard while CliDashboard.stop is class-patched with
    a MagicMock must not raise (regression for the WeakMethod TypeError that
    broke Project._record_history's deepcopy-rebuilt dashboard)."""
    with patch("siliconcompiler.report.dashboard.cli.CliDashboard.stop"), \
            patch("threading.Thread"):
        dash = CliDashboard(mock_project)  # must not raise

    assert dash._CliDashboard__atexit_func is not None


@pytest.mark.timeout(30)
def test_stop_unregisters_atexit_hook(mock_project, fake_console):
    """stop() must release the atexit hook it registered in __init__ so the
    trampoline does not fire again at interpreter shutdown."""
    with patch("threading.Thread"):
        dash = CliDashboard(mock_project)

    hook = dash._CliDashboard__atexit_func
    assert hook is not None

    with patch("siliconcompiler.report.dashboard.cli.atexit") as mock_atexit:
        dash.stop()

    assert dash._CliDashboard__atexit_func is None
    mock_atexit.unregister.assert_called_once_with(hook)


@pytest.mark.timeout(30)
def test_stop_unregisters_atexit_when_teardown_raises(mock_project, fake_console):
    """stop() does not raise and still releases the atexit hook when dashboard teardown raises
    (issue #5035)."""
    with patch("threading.Thread"):
        dash = CliDashboard(mock_project)

    hook = dash._CliDashboard__atexit_func

    with patch.object(dash._dashboard, "end_of_run", side_effect=EOFError), \
            patch.object(dash._dashboard, "stop", side_effect=EOFError), \
            patch("siliconcompiler.report.dashboard.cli.atexit") as mock_atexit:
        dash.stop()  # must not raise

    assert dash._CliDashboard__atexit_func is None
    mock_atexit.unregister.assert_called_once_with(hook)


@pytest.mark.timeout(30)
def test_stop_restores_logger_when_teardown_raises(mock_project, fake_console):
    """A raising dashboard teardown must not leave the dashboard log sink
    attached -- the logger is restored via the finally block."""
    with patch("threading.Thread"):
        dash = CliDashboard(mock_project)

    dash.set_logger(mock_project.logger)
    attached = dash._dashboard_handler
    assert attached is not None

    with patch.object(dash._dashboard, "stop", side_effect=EOFError):
        dash.stop()

    assert dash._dashboard_handler is None
    assert attached not in mock_project.logger.handlers
    assert dash._suppress_filter.active is False


@pytest.mark.timeout(30)
def test_stop_is_idempotent(mock_project, fake_console):
    """Calling stop() twice must only unregister the hook once and must not
    raise on the second call."""
    with patch("threading.Thread"):
        dash = CliDashboard(mock_project)

    hook = dash._CliDashboard__atexit_func

    with patch("siliconcompiler.report.dashboard.cli.atexit") as mock_atexit:
        dash.stop()
        dash.stop()

    assert dash._CliDashboard__atexit_func is None
    mock_atexit.unregister.assert_called_once_with(hook)


@pytest.mark.timeout(30)
def test_nodashboard_after_construction_releases_hook(mock_project, fake_console):
    """Setting option 'nodashboard' after a dashboard was constructed runs
    Project.__init_dashboard, which stops the old dashboard. That teardown
    must not leave a dangling atexit hook even when the underlying dashboard
    raises (issue #5035)."""
    with patch("threading.Thread"):
        dash = CliDashboard(mock_project)
    mock_project._Project__dashboard = dash

    with patch.object(dash._dashboard, "end_of_run", side_effect=EOFError), \
            patch.object(dash._dashboard, "stop", side_effect=EOFError):
        # Triggers the nodashboard callback -> dash.stop()
        mock_project.set("option", "nodashboard", True)

    assert mock_project._Project__dashboard is None
    assert dash._CliDashboard__atexit_func is None


@pytest.fixture
def local_group(monkeypatch, fake_console):
    """Swap the manager proxy for an in-process group.

    The protocol under test is the same either way, and this keeps the
    assertions free of manager round trips. The real proxy path is covered by
    test_group_spans_spawned_processes below.
    """
    group = SharedGroup("dashboard")
    monkeypatch.setattr(MPManager, "get_shared_group", staticmethod(lambda name: group))
    return group


def _board():
    board = Board(MPManager.get_manager())
    assert board._active
    # Never actually take the terminal in a test.
    board._render_thread = None
    return board


def _member(board, **kwargs):
    """The member a board would build in open_dashboard(), without the threads."""
    kwargs.setdefault("publish", board._snapshot)
    kwargs.setdefault("collect", board._ingest_remote)
    kwargs.setdefault("on_promote", board._promote)
    kwargs.setdefault("wake", board._render_event)
    kwargs.setdefault("stop", board._render_stop_event)
    member = SharedGroupMember("dashboard", **kwargs)
    board._group = member
    return member


def _job(design, jobname, complete=False):
    data = JobData()
    data.design = design
    data.jobname = jobname
    data.total = 1
    data.nodes = [{"step": "s", "index": "0"}]
    data.complete = complete
    return data


def test_only_one_member_owns_the_group(local_group, monkeypatch):
    """The first board to open owns the group and the rest publish to it; another
    process's claim is made on its behalf."""
    monkeypatch.setattr(SharedGroupMember, "_collect_loop", lambda self: None)
    monkeypatch.setattr(SharedGroupMember, "_publish_loop", lambda self: None)
    other_process = 999

    board = _board()
    assert _member(board).start() is True
    assert local_group.claim(other_process) is False

    # Now the other way round: the group is already taken when this board opens.
    local_group.release(os.getpid())
    assert local_group.claim(other_process) is True

    late = _board()
    member = _member(late)
    assert member.start() is False
    assert member.is_owner is False


def test_board_acts_alone_when_there_is_no_group(monkeypatch, fake_console):
    """Without a group -- no manager, or a broken one -- a board renders by itself
    and never retries the group."""
    monkeypatch.setattr(MPManager, "get_shared_group", staticmethod(lambda name: None))

    board = _board()
    member = _member(board)
    assert member.start() is True
    assert member.thread is None, "no loop should run without a group"
    # An unavailable group is never retried, so a dead manager cannot cost a
    # round trip per tick for the rest of the run.
    assert member.group() is None


def test_board_acts_alone_when_the_group_call_raises(monkeypatch, fake_console):
    class Exploding:
        def claim(self, member):
            raise ConnectionResetError("manager went away")

    monkeypatch.setattr(MPManager, "get_shared_group", staticmethod(lambda name: Exploding()))

    board = _board()
    member = _member(board)
    assert member.start() is True
    assert member.thread is None


def test_snapshot_reports_changed_jobs_and_new_log_lines(local_group):
    board = _board()

    board._job_data["d/j0"] = _job("d", "j0")
    board._board_info.data_modified = True
    board._log_handler.add_line("hello")

    jobs, logs = board._snapshot()
    assert sorted(jobs) == ["d/j0"]
    assert logs == ["hello"]

    # Nothing new: an empty snapshot, which the member still sends as a
    # heartbeat but uses to back its cadence off.
    assert board._snapshot() == ({}, [])


def test_published_log_lines_stay_in_the_local_buffer(local_group):
    """Draining log lines for publication leaves the local pane intact, so a member
    promoted to owner does not paint a blank log."""
    board = _board()
    for i in range(5):
        board._log_handler.add_line(f"line{i}")

    assert board._log_handler.drain() == [f"line{i}" for i in range(5)]
    assert board._log_handler.drain() == []
    assert board._log_handler.get_lines() == [f"line{i}" for i in range(5)]


def test_owner_ingests_remote_jobs(local_group):
    board = _board()
    board._job_data["d/mine"] = _job("d", "mine")

    board._ingest_remote({"d/theirs": _job("d", "theirs")}, ["a log line"], [])

    assert sorted(board._job_data) == ["d/mine", "d/theirs"]
    assert board._board_info.data_modified is True
    assert board._render_event.is_set()
    assert "a log line" in board._log_handler.get_lines()


def test_orphaned_remote_job_is_retired(local_group):
    """A job whose process has gone is marked complete, so it cannot hold stop()
    open forever, and stays on screen with what it left running shown failed."""
    board = _board()
    gone = _job("d", "gone")
    gone.nodes = [
        {"step": step, "index": "0", "status": status, "time": {"start": start}}
        for step, status, start in (
            ("done", NodeStatus.SUCCESS, None),
            ("running", NodeStatus.RUNNING, 1.0),
            ("queued", NodeStatus.QUEUED, 1.0),
            ("waiting", NodeStatus.PENDING, None))]
    gone.total, gone.success, gone.finished = 4, 1, 1
    board._job_data["d/gone"] = gone

    board._ingest_remote({}, [], ["d/gone"])

    retired = board._job_data["d/gone"]
    assert retired.complete is True
    assert [node["status"] for node in retired.nodes] == [
        NodeStatus.SUCCESS, NodeStatus.ERROR, NodeStatus.ERROR, NodeStatus.PENDING]
    # Their clocks stop rather than counting on from the start they last sent.
    assert [node["time"]["start"] for node in retired.nodes] == [None] * 4
    assert (retired.error, retired.finished) == (2, 3)
    # Replaced, not edited: the render thread may still be painting the old one.
    assert gone.nodes[1]["status"] == NodeStatus.RUNNING


def test_member_promotes_when_the_owner_disappears(local_group, monkeypatch):
    started = []
    monkeypatch.setattr(Board, "_start_rendering", lambda self: started.append(self))
    monkeypatch.setattr(SharedGroupMember, "PROMOTE_INTERVAL", 0.0)
    monkeypatch.setattr(SharedGroupMember, "_collect_loop", lambda self: None)

    board = _board()
    member = _member(board)

    local_group.claim(999)
    monkeypatch.setattr(SharedGroupMember, "_publish_loop", lambda self: None)
    assert member.start() is False

    promote = member._try_promote

    # While the owner is live, a member must not steal the terminal.
    assert promote() is False
    assert started == []

    # Owner gone.
    local_group.release(999)
    assert promote() is True
    assert started == [board]


def test_promoted_member_starts_collecting(local_group, monkeypatch):
    """A promoted member swaps its publish loop for the collect loop, or the other
    processes' runs would go dark."""
    monkeypatch.setattr(Board, "_start_rendering", lambda self: None)
    monkeypatch.setattr(SharedGroupMember, "PROMOTE_INTERVAL", 0.0)
    loops = []
    monkeypatch.setattr(SharedGroupMember, "_publish_loop", lambda self: loops.append("publish"))
    monkeypatch.setattr(SharedGroupMember, "_collect_loop", lambda self: loops.append("collect"))

    board = _board()
    member = _member(board)
    local_group.claim(999)
    assert member.start() is False
    assert member.is_owner is False

    local_group.release(999)
    assert member._try_promote() is True
    assert member.is_owner is True

    member.join()
    assert loops == ["publish", "collect"]


def test_promotion_is_rate_limited(local_group, monkeypatch):
    monkeypatch.setattr(Board, "_start_rendering", lambda self: None)
    monkeypatch.setattr(SharedGroupMember, "_collect_loop", lambda self: None)
    monkeypatch.setattr(SharedGroupMember, "_publish_loop", lambda self: None)

    board = _board()
    member = _member(board)
    member.start()

    promote = member._try_promote
    assert promote() is True
    # A second attempt inside the window is refused, so N orphaned members
    # cannot hammer the manager racing for a vacant group.
    assert promote() is False


def test_board_declines_promotion_during_teardown(local_group, monkeypatch):
    """A board being torn down declines a promotion, which would leave the terminal
    in the alternate screen with nobody to restore it."""
    monkeypatch.setattr(Board, "_start_rendering",
                        lambda self: pytest.fail("must not start rendering"))

    board = _board()
    board._render_stop_event.set()
    assert board._promote() is False


def test_declined_promotion_hands_the_group_straight_back(local_group, monkeypatch):
    monkeypatch.setattr(SharedGroupMember, "_publish_loop", lambda self: None)
    monkeypatch.setattr(SharedGroupMember, "PROMOTE_INTERVAL", 0.0)

    board = _board()
    member = _member(board)
    local_group.claim(999)
    member.start()

    local_group.release(999)
    board._render_stop_event.set()

    assert member._try_promote() is False
    assert local_group.owner() is None, "a declined role must not be left held"


def test_render_thread_is_inert_once_stopped(local_group):
    board = _board()
    board._render_stop_event.set()

    board._render()

    assert not board.live.is_started


@pytest.fixture
def painting(monkeypatch, fake_console):
    """A board that has taken the terminal, as far as its exit hook can tell.

    The render loop only waits to be stopped, so nothing is drawn.
    """
    monkeypatch.setattr(Board, "_render", lambda self: self._render_stop_event.wait(30))

    board = _board()
    board._start_rendering()
    yield board
    board.stop(force=True, dump_log=False)


def test_painting_registers_an_exit_hook(painting):
    """The process that takes the terminal registers its own way to give it
    back. A pool worker may never run atexit, nor the hook its parent's
    MPManager registered, which a fork drops."""
    hook = painting._exit_hook
    assert hook is not None and hook.still_active()

    painting.stop(force=True, dump_log=False)
    assert painting._exit_hook is None
    assert not hook.still_active(), "a board that gave the terminal back needs no hook"


def test_exit_hook_dropped_by_a_fork_is_replaced(painting):
    """multiprocessing clears every inherited hook in a child; the board's copy
    of one then reads as inactive, and painting again registers a live one."""
    from multiprocessing import util

    cleared = util.Finalize(None, lambda: None, exitpriority=1)
    cleared.cancel()
    painting._exit_hook = cleared

    painting._start_rendering()
    assert painting._exit_hook is not cleared
    assert painting._exit_hook.still_active()


def test_exit_hook_gives_the_terminal_back(painting, monkeypatch):
    stopped = []
    monkeypatch.setattr(painting.live, "stop", lambda: stopped.append(True))

    painting._exit_hook()

    assert stopped == [True]
    assert not painting.is_running()
    assert painting._exit_hook is None


@pytest.mark.skipif(not hasattr(os, "fork"), reason="Windows has no fork")
def test_fork_waits_for_a_paint_in_progress(fake_console, monkeypatch):
    """Nothing is forked while the board paints: the child would inherit the locks a paint
    holds, sys.stdout's among them, and hang on its next write (issue #5747)."""
    board = _board()
    painting = threading.Event()
    painted = threading.Event()

    def update(*args, **kwargs):
        painting.set()
        painted.wait(10)

    monkeypatch.setattr(board.live, "start", lambda: None)
    monkeypatch.setattr(board.live, "update", update)

    def fork():
        with forking():
            pid = os.fork()
        if pid == 0:
            os._exit(0)
        os.waitpid(pid, 0)

    board._start_rendering()
    try:
        assert painting.wait(10)
        forker = threading.Thread(target=fork)
        forker.start()
        forker.join(0.5)
        blocked = forker.is_alive()
        painted.set()
        forker.join(10)
    finally:
        painted.set()
        board.stop(force=True, dump_log=False)

    assert blocked, "forked part way through a paint"
    assert not forker.is_alive()


def test_publisher_teardown_leaves_the_terminal_alone(local_group, monkeypatch):
    """A board that publishes must not run the owner's terminal restore."""
    monkeypatch.setattr(SharedGroupMember, "_publish_loop", lambda self: None)

    board = _board()
    member = _member(board)
    member.start()
    assert member.claimed is True

    monkeypatch.setattr(board.live, "stop",
                        lambda: pytest.fail("a publishing board must not stop the live display"))

    board.stop(force=True)

    # Group handed back so the next run in any process can take it at once
    # rather than waiting out the heartbeat timeout.
    assert local_group.owner() is None
    assert member.claimed is False


@pytest.mark.parametrize("late_run", (False, True), ids=("finish", "late_run"))
def test_held_back_stop_runs_once_the_rest_finish(local_group, monkeypatch, late_run):
    """A board stays up while other processes' runs go on, and gives the terminal
    back once they finish -- later, if another run starts inside the grace."""
    monkeypatch.setattr(Board, "STOP_GRACE", 0.3)
    board = _board()

    class FakeThread:
        def is_alive(self):
            return True

        def join(self, *args, **kwargs):
            pass

    board._render_thread = FakeThread()
    stopped = []
    board.live.stop = lambda: stopped.append(True)

    board._job_data["d/mine"] = _job("d", "mine", complete=True)
    board._ingest_remote({"d/theirs": _job("d", "theirs")}, [], [])
    board.stop()
    assert stopped == [], "board must stay up while another process is still running"

    board._ingest_remote({"d/theirs": _job("d", "theirs", complete=True)}, [], [])
    if late_run:
        board._ingest_remote({"d/late": _job("d", "late")}, [], [])
        board._stop_timer.join(5)
        assert stopped == []
        board._ingest_remote({"d/late": _job("d", "late", complete=True)}, [], [])
    board._stop_timer.join(5)
    assert stopped == [True]


def test_same_job_in_two_build_directories_gets_two_rows(fake_console, mock_running_job_lg):
    """Runs sharing a dashboard are told apart by build directory, not design and jobname."""
    board = _board()
    with patch.object(Board, "_get_job", return_value=mock_running_job_lg):
        for directory in ("build_a", "build_b"):
            project = _project_with_flow()
            project.option.set_builddir(directory)
            board._update_render_data(project)

    assert len(board._job_data) == 2


class SweepTask(BuiltinTask):
    """A no-op that lasts long enough for the sweep points to overlap."""
    def task(self):
        return "sweep"

    def _set_io_files(self):
        return

    def run(self):
        time.sleep(0.6)
        return 0


def _make_project(builddir, datadir, jobname):
    design = Design("sweepdesign")
    design.set_dataroot("sweep-data", datadir)
    with design.active_fileset("rtl"), design.active_dataroot("sweep-data"):
        design.set_topmodule("top")
        design.add_file("top.v")

    project = Project(design)
    project.add_fileset("rtl")

    flow = Flowgraph("sweepflow")
    flow.node("stepone", SweepTask())
    flow.node("steptwo", SweepTask())
    flow.edge("stepone", "steptwo")
    project.set_flow(flow)

    project.set("option", "jobname", jobname)
    project.set("option", "builddir", builddir)
    return project


def _worker_init():
    """Runs in each pool worker before any task -- and so before a Project is
    unpickled, which is when its Board is built and decides whether it has a
    terminal.

    A worker really does inherit the parent's stdout, so under a tty this is
    the state it would find on its own; pytest just does not own one.
    """
    Console.is_terminal = property(lambda self: True)
    Keyboard.start = lambda: None


def _point(project):
    """Body of one sweep point, running in a pool worker."""
    stdin_is_tty = sys.stdin is not None and sys.stdin.isatty()

    board = project._Project__dashboard._dashboard
    assert board._active, "worker board should have activated on the inherited stdout"

    # Sample the board while the run is in flight: by the time run() returns it
    # has released the renderer role and the roles are no longer observable.
    peak = {"owner": False, "jobs": set(), "logs": 0}
    import threading
    stop = threading.Event()

    def sample():
        while not stop.wait(0.05):
            peak["owner"] |= bool(board._group and board._group.is_owner)
            jobs = list(board._job_data.values())
            peak["jobs"] |= {f"{job.design}/{job.jobname}" for job in jobs}
            peak["logs"] = max(peak["logs"], len(board._log_handler.buffer))

    sampler = threading.Thread(target=sample, daemon=True)
    sampler.start()
    try:
        project.run()
    finally:
        # Let the renderer collect the points still finishing behind us.
        time.sleep(1.0)
        stop.set()
        sampler.join()

    return {
        "pid": os.getpid(),
        "stdin_is_tty": stdin_is_tty,
        "active": board._active,
        "was_renderer": peak["owner"],
        "jobs": sorted(peak["jobs"]),
        "log_lines": peak["logs"],
    }


@pytest.mark.timeout(180)
def test_concurrent_runs_share_one_dashboard():
    builddir = os.path.join(os.getcwd(), "sweepbuild")
    datadir = os.path.join(os.getcwd(), "sweepdata")
    os.makedirs(datadir, exist_ok=True)
    with open(os.path.join(datadir, "top.v"), "w") as f:
        f.write("module top(); endmodule\n")

    jobs = ["point0", "point1", "point2"]
    projects = [_make_project(builddir, datadir, job) for job in jobs]

    # spawn: nothing is inherited but the manager address Project pickles along.
    with ProcessPoolExecutor(max_workers=3, mp_context=get_context("spawn"),
                             initializer=_worker_init) as pool:
        results = list(pool.map(_point, projects))

    assert len(results) == len(jobs)

    # A worker's stdin is not a terminal, which used to fail Keyboard.start()
    # with "(25, 'Inappropriate ioctl for device')". Windows reports its NUL
    # device as a terminal, and has no termios to fail.
    for result in results:
        if sys.platform != "win32":
            assert result["stdin_is_tty"] is False
        assert result["active"] is True

    renderers = {result["pid"] for result in results if result["was_renderer"]}
    assert len(renderers) == 1, \
        f"exactly one process must own the terminal, got {renderers}"

    renderer = [r for r in results if r["was_renderer"]][0]
    expected = sorted(f"sweepdesign/{job}" for job in jobs)
    assert renderer["jobs"] == expected, \
        "the renderer must show a row group for every concurrent run"

    # And every publisher's log output reached the shared pane, not the
    # terminal it does not own.
    assert renderer["log_lines"] > max(
        r["log_lines"] for r in results if not r["was_renderer"])

    for result in results:
        if result["was_renderer"]:
            continue
        # A publisher collects nothing: it only ever sees the runs it drives
        # itself, which is what makes the renderer's table the complete one.
        assert set(result["jobs"]) < set(expected), \
            f"publisher {result['pid']} should track only its own jobs, got {result['jobs']}"
