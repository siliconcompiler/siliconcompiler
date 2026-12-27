import logging
import multiprocessing
import os
import sys
import threading
import time
import weakref

import pytest

from multiprocessing.managers import RemoteError
from queue import Empty
from threading import Lock, Thread
from unittest.mock import MagicMock

from siliconcompiler.utils.multiprocessing import MPManager, get_process_context
from siliconcompiler import NodeStatus
from siliconcompiler import Project, Flowgraph, Design
from siliconcompiler.scheduler import Scheduler, TaskScheduler
from siliconcompiler.scheduler import taskscheduler as taskscheduler_module
from siliconcompiler.scheduler.taskscheduler import _CallbackListener
from siliconcompiler.scheduler.taskscheduler import utils as imported_utils
from siliconcompiler.scheduler import SchedulerNode, SCRuntimeError
from siliconcompiler.scheduler.listener import RunListener

from siliconcompiler.tools.builtin.nop import NOPTask
from siliconcompiler.tools.builtin.join import JoinTask


@pytest.fixture
def large_flow():
    flow = Flowgraph("testflow")

    flow.node("joinone", JoinTask())
    for n in range(3):
        flow.node("stepone", NOPTask(), index=n)
        flow.edge("stepone", "joinone", tail_index=n)

    flow.node("jointwo", JoinTask())
    for n in range(3):
        flow.node("steptwo", NOPTask(), index=n)

        flow.edge("joinone", "steptwo", head_index=n)
        flow.edge("steptwo", "jointwo", tail_index=n)

    flow.node("jointhree", JoinTask())
    for n in range(3):
        flow.node("stepthree", NOPTask(), index=n)

        flow.edge("jointwo", "stepthree", head_index=n)
        flow.edge("stepthree", "jointhree", tail_index=n)

    design = Design("testdesign")
    with design.active_fileset("rtl"):
        design.set_topmodule("top")

    proj = Project(design)
    proj.add_fileset("rtl")
    proj.set_flow(flow)

    for step, index in flow.get_nodes():
        SchedulerNode(proj, step, index).setup()
        proj.set("record", "status", NodeStatus.PENDING, step=step, index=index)

    return proj


@pytest.fixture
def make_tasks():
    def make(proj):
        tasks = {}
        for step, index in proj.get(
                "flowgraph", proj.get('option', 'flow'), field="schema").get_nodes():
            tasks[(step, index)] = SchedulerNode(proj, step, index)
        return tasks
    return make


def test_get_nodes(large_flow, make_tasks):
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    assert scheduler.get_nodes() == [
        ('stepone', '0'), ('stepone', '1'), ('stepone', '2'),
        ('joinone', '0'),
        ('steptwo', '0'), ('steptwo', '1'), ('steptwo', '2'),
        ('jointwo', '0'),
        ('stepthree', '0'), ('stepthree', '1'), ('stepthree', '2'),
        ('jointhree', '0')]


def test_get_nodes_with_complete(large_flow, make_tasks):
    large_flow.set("record", "status", NodeStatus.SUCCESS, step="stepone", index="0")
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    assert scheduler.get_nodes() == [
        ('stepone', '1'), ('stepone', '2'),
        ('joinone', '0'),
        ('steptwo', '0'), ('steptwo', '1'), ('steptwo', '2'),
        ('jointwo', '0'),
        ('stepthree', '0'), ('stepthree', '1'), ('stepthree', '2'),
        ('jointhree', '0')]


def test_register_callback_invalid():
    with pytest.raises(ValueError, match=r"^pre_run0 is not a valid callback$"):
        TaskScheduler.register_callback("pre_run0", lambda: None)


def test_register_callback():
    def callback(proj):
        pass

    settings = MPManager().get_transient_settings()
    assert "pre_run" not in settings.get_category('TaskScheduler')
    with pytest.warns(DeprecationWarning, match="Scheduler.add_listener"):
        TaskScheduler.register_callback("pre_run", callback)
    assert settings.get('TaskScheduler', "pre_run") is callback


@pytest.mark.timeout(180)
def test_run(large_flow, make_tasks):
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    scheduler.run(logging.NullHandler())

    for step, index in large_flow.get("flowgraph", "testflow", field="schema").get_nodes():
        assert large_flow.get("record", "status", step=step, index=index) == NodeStatus.SUCCESS


def test_log_queue_matches_start_method():
    """A node's log queue is a plain queue under fork, where a manager queue's inherited
    connection used from two processes deadlocks the run, and a picklable manager queue otherwise.
    """
    log_queue = TaskScheduler._TaskScheduler__new_log_queue()

    if get_process_context().get_start_method() == "fork":
        assert type(log_queue).__module__ == "multiprocessing.queues", \
            f"fork log queue must be a plain multiprocessing queue (a manager " \
            f"proxy deadlocks across fork), got {type(log_queue)!r}"
    else:
        # spawn / forkserver: a picklable manager queue is required and safe.
        assert type(log_queue).__module__ == "multiprocessing.managers", \
            f"spawn log queue must be a picklable manager queue, " \
            f"got {type(log_queue)!r}"


@pytest.mark.skipif(
    "fork" not in multiprocessing.get_all_start_methods(),
    reason="fork start method not available on this platform (e.g. Windows)")
def test_log_queue_is_plain_on_fork(monkeypatch):
    """With the fork context forced, a plain non-manager log queue is chosen, which covers the
    fork path where the default start method is not fork (macOS).
    """
    fork_ctx = multiprocessing.get_context("fork")
    monkeypatch.setattr(taskscheduler_module, "get_process_context",
                        lambda: fork_ctx)

    log_queue = TaskScheduler._TaskScheduler__new_log_queue()

    assert type(log_queue).__module__ != "multiprocessing.managers", \
        f"fork path must not select a SyncManager proxy queue, " \
        f"got {type(log_queue)!r}"
    assert type(log_queue).__module__ == "multiprocessing.queues", \
        f"fork path must select a plain multiprocessing queue, " \
        f"got {type(log_queue)!r}"


@pytest.mark.timeout(180)
def test_deprecated_callbacks_hear_run(large_flow):
    """Functions set with register_callback are still called through a run, each at its old
    point."""
    calls = []
    with pytest.warns(DeprecationWarning):
        TaskScheduler.register_callback("pre_run", lambda proj: calls.append("pre_run"))
        TaskScheduler.register_callback(
            "pre_node", lambda proj, step, index: calls.append("pre_node"))
        TaskScheduler.register_callback(
            "post_node", lambda proj, step, index: calls.append("post_node"))
        TaskScheduler.register_callback("post_run", lambda proj: calls.append("post_run"))

    Scheduler(large_flow).run()

    assert calls[0] == "pre_run"
    assert calls[-1] == "post_run"
    assert calls.count("pre_node") == 12
    assert calls.count("post_node") == 12


@pytest.mark.parametrize("error,called", [
    (None, True),
    (SCRuntimeError("Could not run final steps"), True),
    (ValueError("loop failed"), False),
    (SystemExit(0), False)])
def test_deprecated_post_run_follows_a_finished_loop(large_flow, error, called):
    """post_run follows a scheduling loop that finished, even if the flow then failed, and not
    one that was stopped."""
    calls = []
    with pytest.warns(DeprecationWarning):
        TaskScheduler.register_callback("post_run", calls.append)

    _CallbackListener().flow_finished(large_flow, error)

    assert calls == ([large_flow] if called else [])


@pytest.mark.timeout(180)
def test_run_listener(large_flow, make_tasks):
    """Each node is reported started, with its status and start time in the record, then
    finished with its final status."""
    class Recorder(RunListener):
        def __init__(self):
            self.started = []
            self.finished = []

        def node_started(self, project, step, index):
            record = project.get("record", field="schema")
            self.started.append((step, index, record.get("status", step=step, index=index),
                                 record.get_recorded_time(step, index, "starttime")))

        def node_finished(self, project, step, index):
            self.finished.append(
                (step, index, project.get("record", "status", step=step, index=index)))

    listener = Recorder()
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow), listener)
    scheduler.run(logging.NullHandler())

    nodes = set(scheduler.get_nodes())
    assert {(step, index) for step, index, _, _ in listener.started} == nodes
    assert all(status == NodeStatus.RUNNING and start is not None
               for _, _, status, start in listener.started)
    assert sorted(listener.finished) == sorted(
        (step, index, NodeStatus.SUCCESS) for step, index in nodes)


def test_run_control_c(large_flow, make_tasks, monkeypatch):
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))

    def dummy_loop():
        raise KeyboardInterrupt
    monkeypatch.setattr(scheduler, "_TaskScheduler__run_loop", dummy_loop)

    with pytest.raises(SystemExit):
        scheduler.run(logging.NullHandler())


class _Collect(logging.Handler):
    '''Keeps every record it is handed.'''
    def __init__(self):
        super().__init__()
        self.records = []

    def emit(self, record):
        self.records.append(record)


def _fill_log_queue(queue):
    '''Writes more log records than a pipe holds, the way a node does.

    Real LogRecords rather than raw bytes: the scheduler hands whatever it reads
    to its log handlers.
    '''
    record = logging.LogRecord("node", logging.INFO, __file__, 0,
                               "x" * 5000, None, None)
    for _ in range(200):
        queue.put(record)


def _flood_log_queue(queue):
    '''Fills the log queue, then stays alive so the interrupt finds a node running.

    The sleep is bounded so a failing test cannot leave this behind indefinitely.
    '''
    _fill_log_queue(queue)
    time.sleep(120)


@pytest.mark.timeout(60)
def test_run_control_c_halts_node_writing_logs(large_flow, make_tasks, monkeypatch):
    '''An interrupted run leaves no node process alive: nothing reads the log queue once run()
    returns, so one still writing to it would block and hang interpreter exit.
    '''
    if get_process_context().get_start_method() != "fork":
        pytest.skip("log queue is only pipe-backed on the fork path")

    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    queue = TaskScheduler._TaskScheduler__new_log_queue()

    filler = get_process_context().Process(target=_flood_log_queue, args=(queue,))

    def dummy_loop():
        filler.start()
        # Waited on as the run loop does, which reads what it writes.
        scheduler._TaskScheduler__join(filler, 2)
        raise KeyboardInterrupt

    monkeypatch.setattr(scheduler, "_TaskScheduler__run_loop", dummy_loop)
    # Present it the way a launched node appears to the cleanup path.
    scheduler._TaskScheduler__nodes[("filler", "0")] = {"proc": filler, "log_queue": queue}

    try:
        with pytest.raises(SystemExit):
            scheduler.run(logging.NullHandler())

        assert not filler.is_alive(), \
            "interrupt left a node process alive and writing to the log queue"
    finally:
        # Never leave the filler behind if the assertion above fails.
        if filler.is_alive():
            filler.kill()
        filler.join(timeout=10)


def test_run_completion_leaves_nodes_untouched(large_flow, make_tasks, monkeypatch):
    '''The interrupt cleanup does not terminate or kill any node of a normally completed run.'''
    killed = []

    class FakeProc:
        def is_alive(self):
            return False

        def terminate(self):
            killed.append("terminate")

        def kill(self):
            killed.append("kill")

    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    monkeypatch.setattr(scheduler, "_TaskScheduler__run_loop", lambda: None)
    scheduler._TaskScheduler__nodes[("done", "0")] = {"proc": FakeProc()}

    scheduler.run(logging.NullHandler())

    assert killed == [], f"completed run must not signal its nodes, got {killed}"


@pytest.mark.parametrize("exc", [
    BrokenPipeError("queue gone"),
    ConnectionResetError("reset"),
    EOFError("eof"),
    OSError("oserr"),
    RemoteError("remote"),
])
def test_run_tolerates_dead_log_queue(large_flow, make_tasks, monkeypatch, exc):
    '''A log queue whose manager has gone away, as it can have by the time an interrupted
    run is torn down, does not make run() raise.'''
    class DeadQueue:
        def get_nowait(self):
            raise exc

    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    scheduler._TaskScheduler__nodes[("dead", "0")] = {"proc": None, "log_queue": DeadQueue()}
    monkeypatch.setattr(scheduler, "_TaskScheduler__run_loop", lambda: None)

    scheduler.run(logging.NullHandler())


@pytest.mark.timeout(60)
def test_run_reads_logs_while_waiting_on_a_node(large_flow, make_tasks, monkeypatch):
    '''Node records are read while the run waits on a node, so one that queued more than the
    pipe holds can still exit.'''
    if get_process_context().get_start_method() != "fork":
        pytest.skip("log queue is only pipe-backed on the fork path")

    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    queue = TaskScheduler._TaskScheduler__new_log_queue()
    node = get_process_context().Process(target=_fill_log_queue, args=(queue,))
    scheduler._TaskScheduler__nodes[("node", "0")] = {"proc": node, "log_queue": queue}

    exited = []

    def one_node_loop():
        node.start()
        scheduler._TaskScheduler__join(node, 20)
        exited.append(not node.is_alive())

    monkeypatch.setattr(scheduler, "_TaskScheduler__run_loop", one_node_loop)
    collect = _Collect()
    try:
        scheduler.run(collect)
    finally:
        if node.is_alive():
            node.kill()
        node.join(timeout=10)

    assert exited == [True]
    assert len(collect.records) == 200


@pytest.mark.timeout(180)
def test_run_forks_nodes_with_no_thread_of_its_own(large_flow, make_tasks, monkeypatch):
    '''No thread the run started is alive when it forks a node: the child inherits the locks
    such a thread holds, and one holding sys.stdout's hangs the node on exit (issue #5747).'''
    if get_process_context().get_start_method() != "fork":
        pytest.skip("nodes are only forked on the fork path")

    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))

    before = set(threading.enumerate())
    started = []
    fork = os.fork

    def recording_fork():
        started.append(set(threading.enumerate()) - before)
        return fork()

    monkeypatch.setattr(os, "fork", recording_fork)
    scheduler.run(logging.NullHandler())

    assert len(started) == 12
    assert all(not threads for threads in started), started


def _setup_completed_node(scheduler, node, exitcode, *, pipe_has_data=False):
    '''Helper: mark a node as running with a fake process that has already
    exited. Returns the mocks so the test can inspect call args.'''
    info = scheduler._TaskScheduler__nodes[node]
    proc = MagicMock()
    proc.is_alive.return_value = False
    proc.exitcode = exitcode
    info["proc"] = proc
    info["running"] = True

    pipe = MagicMock()
    pipe.poll.return_value = pipe_has_data
    pipe.recv.return_value = {}
    info["parent_pipe"] = pipe
    return proc, pipe


def test_process_completed_nodes_uses_nonblocking_poll(large_flow, make_tasks):
    '''The scheduler must not block waiting on a child's pipe after the child
    has already exited. poll() should be called with a 0 (or no) timeout.'''
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    node = ("stepone", "0")
    _, pipe = _setup_completed_node(scheduler, node, exitcode=0)

    scheduler._TaskScheduler__process_completed_nodes()

    assert pipe.poll.called
    # poll() may be called with a positional timeout or none at all; the
    # only forbidden value is the previous 1-second blocking timeout.
    for call in pipe.poll.call_args_list:
        args, kwargs = call
        timeout = args[0] if args else kwargs.get("timeout", 0)
        assert timeout == 0, f"poll() was called with a blocking timeout: {timeout!r}"


def test_process_completed_nodes_signal_killed_is_error(large_flow, make_tasks):
    '''A child terminated by a signal is an ERROR whatever its stale record says, and the
    manifest it may have died writing is not replayed.'''
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    node = ("stepone", "0")
    # Force a stale "SUCCESS" status that a real SIGKILLed child could not
    # have written. The fix must override this.
    large_flow.set("record", "status", NodeStatus.SUCCESS,
                   step=node[0], index=node[1])
    _setup_completed_node(scheduler, node, exitcode=-9)
    manifest = scheduler._TaskScheduler__nodes[node]["manifest"]
    os.makedirs(os.path.dirname(manifest))
    open(manifest, "w").close()

    scheduler._TaskScheduler__process_completed_nodes()

    assert large_flow.get("record", "status",
                          step=node[0], index=node[1]) == NodeStatus.ERROR


def test_process_completed_nodes_clean_exit_keeps_status(large_flow, make_tasks):
    '''Regression guard: a clean (exitcode == 0) exit must continue to
    preserve whatever status the child wrote into the record.'''
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    node = ("stepone", "0")
    large_flow.set("record", "status", NodeStatus.SUCCESS,
                   step=node[0], index=node[1])
    _setup_completed_node(scheduler, node, exitcode=0)

    scheduler._TaskScheduler__process_completed_nodes()

    assert large_flow.get("record", "status",
                          step=node[0], index=node[1]) == NodeStatus.SUCCESS


def test_process_completed_nodes_nonzero_exit_is_error(large_flow, make_tasks):
    '''A positive nonzero exit (e.g. sys.exit(1) from halt()) must still be
    classified as ERROR. This existed before the signal fix but the
    rewritten comparison (!= 0) needs explicit coverage too.'''
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    node = ("stepone", "0")
    _setup_completed_node(scheduler, node, exitcode=1)

    scheduler._TaskScheduler__process_completed_nodes()

    assert large_flow.get("record", "status",
                          step=node[0], index=node[1]) == NodeStatus.ERROR


def test_process_completed_nodes_merges_paths(large_flow, make_tasks):
    '''A node resolves data sources in its own process, so the paths it found
    must be merged back into the parent.'''
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    node = ("stepone", "0")
    _, pipe = _setup_completed_node(scheduler, node, exitcode=0, pipe_has_data=True)
    pipe.recv.return_value = {
        "paths": {"someid": "/some/path"},
        "failures": {"otherid": [3, "FileNotFoundError: simulated 404"]}
    }

    scheduler._TaskScheduler__process_completed_nodes()

    assert MPManager.get_path_cache().get("someid") == "/some/path"


def test_process_completed_nodes_ignores_failures(large_flow, make_tasks):
    '''A fetch that failed for one node may still succeed for the next, so each
    node keeps its own retry budget for now.'''
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    node = ("stepone", "0")
    _, pipe = _setup_completed_node(scheduler, node, exitcode=0, pipe_has_data=True)
    pipe.recv.return_value = {
        "paths": {},
        "failures": {"otherid": [3, "FileNotFoundError: simulated 404"]},
        "permanent": ["otherid"]
    }

    scheduler._TaskScheduler__process_completed_nodes()

    assert MPManager.get_path_cache().attempts("otherid") == 0
    assert not MPManager.get_path_cache().is_permanent("otherid")
    assert not MPManager.get_path_cache().is_exhausted("otherid")


def test_process_completed_nodes_tolerates_bad_payload(large_flow, make_tasks):
    '''A garbled or truncated message must not take down the scheduler.'''
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    node = ("stepone", "0")
    large_flow.set("record", "status", NodeStatus.SUCCESS, step=node[0], index=node[1])
    _, pipe = _setup_completed_node(scheduler, node, exitcode=0, pipe_has_data=True)
    pipe.recv.return_value = "not a payload"

    scheduler._TaskScheduler__process_completed_nodes()

    assert large_flow.get("record", "status", step=node[0], index=node[1]) == NodeStatus.SUCCESS


def test_process_completed_nodes_tolerates_recv_error(large_flow, make_tasks):
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    node = ("stepone", "0")
    large_flow.set("record", "status", NodeStatus.SUCCESS, step=node[0], index=node[1])
    _, pipe = _setup_completed_node(scheduler, node, exitcode=0, pipe_has_data=True)
    pipe.recv.side_effect = EOFError("pipe is gone")

    scheduler._TaskScheduler__process_completed_nodes()

    assert large_flow.get("record", "status", step=node[0], index=node[1]) == NodeStatus.SUCCESS


def test_check(large_flow, make_tasks):
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    large_flow.set("record", "status", NodeStatus.SUCCESS, step="jointhree", index="0")
    scheduler.check()


def test_check_invalid(large_flow, make_tasks):
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))

    with pytest.raises(SCRuntimeError, match=r"^Could not run final steps: jointhree$"):
        scheduler.check()


def test_check_invalid_with_error(large_flow, make_tasks):
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    large_flow.set("record", "status", "error", step="stepone", index=0)
    large_flow.set("record", "status", "error", step="stepone", index=1)

    with pytest.raises(SCRuntimeError,
                       match=r"^Could not run final steps \(jointhree\) due to errors "
                             r"in: stepone/0, stepone/1$"):
        scheduler.check()


def test_check_reports_a_dead_branch_a_completed_run_ran_over(project_logger, large_flow,
                                                              make_tasks, caplog):
    """[option,continue] lets the flow reach its exit nodes over a failed node.
    That must not read as a run where nothing failed."""
    project_logger(large_flow)
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    large_flow.set("record", "status", NodeStatus.SUCCESS, step="jointhree", index="0")
    large_flow.set("record", "status", NodeStatus.ERROR, step="stepone", index="0")

    scheduler.check()

    assert "Run completed with errors in: stepone/0" in caplog.text


def test_check_says_nothing_when_nothing_failed(project_logger, large_flow, make_tasks, caplog):
    project_logger(large_flow)
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    large_flow.set("record", "status", NodeStatus.SUCCESS, step="jointhree", index="0")

    scheduler.check()

    assert "Run completed with errors" not in caplog.text


# A node with a breakpoint must execute in complete isolation: it takes
# priority over ordinary nodes, only starts once nothing else is running, and
# blocks all other launches until it finishes. When several breakpoints are
# ready at once they run one at a time in flowgraph execution order.
#
# The tests below drive the private scheduling primitives directly with mocked
# processes so the launch decisions are fully deterministic (no subprocess
# timing involved), plus a couple of real end-to-end runs to guard against the
# wiring breaking.


def _set_breakpoints(proj, *nodes):
    '''Set a breakpoint option on each (step, index) before scheduler build.'''
    for step, index in nodes:
        proj.option.set_breakpoint(True, step=step, index=str(index))


def _mock_all_procs(scheduler, *, alive=True, threads=1):
    '''Replace every node's real Process with a controllable MagicMock and
    normalize per-node thread counts so resource gating is deterministic.

    Returns a dict mapping (step, index) -> proc mock.'''
    procs = {}
    nodes = scheduler._TaskScheduler__nodes
    for node, info in nodes.items():
        proc = MagicMock()
        proc.is_alive.return_value = alive
        proc.exitcode = 0
        info["proc"] = proc
        info["threads"] = threads
        procs[node] = proc
    return procs


def _set_resources(scheduler, max_parallel):
    '''Pin the resource limits so launch decisions depend only on the count of
    parallel jobs, never on the host's actual core count.'''
    scheduler._TaskScheduler__max_parallel_run = max_parallel
    scheduler._TaskScheduler__max_cores = 10_000
    scheduler._TaskScheduler__max_threads = 10_000


def _launch(scheduler):
    return scheduler._TaskScheduler__launch_nodes()


def _mark_done(scheduler, proj, node, status=NodeStatus.SUCCESS):
    '''Simulate a running node finishing: flip its mocked process to dead,
    write the resulting record status, and run the completion handler so the
    scheduler clears its running/proc state exactly as it would in a real run.'''
    info = scheduler._TaskScheduler__nodes[node]
    info["proc"].is_alive.return_value = False
    info["proc"].exitcode = 0
    proj.set("record", "status", status, step=node[0], index=node[1])
    scheduler._TaskScheduler__process_completed_nodes()


def test_breakpoint_flag_detected(large_flow, make_tasks):
    '''The breakpoint option must be captured per-node at construction.'''
    _set_breakpoints(large_flow, ("steptwo", "1"))
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))

    nodes = scheduler._TaskScheduler__nodes
    assert nodes[("steptwo", "1")]["breakpoint"] is True
    assert all(info["breakpoint"] is False
               for node, info in nodes.items() if node != ("steptwo", "1"))


def test_breakpoint_launches_alone_when_idle(large_flow, make_tasks):
    '''With the machine idle, a single breakpoint entry node launches by
    itself even though its sibling entry nodes are equally ready.'''
    _set_breakpoints(large_flow, ("stepone", "0"))
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    _mock_all_procs(scheduler)
    _set_resources(scheduler, max_parallel=3)

    assert _launch(scheduler) is True
    assert scheduler.get_running_nodes() == [("stepone", "0")]


def test_breakpoint_takes_priority_over_ready_siblings(large_flow, make_tasks):
    '''Ready non-breakpoint siblings must not be co-scheduled with a ready
    breakpoint, even though resources would allow them all to run.'''
    _set_breakpoints(large_flow, ("stepone", "1"))
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    _mock_all_procs(scheduler)
    _set_resources(scheduler, max_parallel=3)

    _launch(scheduler)
    # Only the breakpoint runs; the other two ready entry nodes are held back.
    assert scheduler.get_running_nodes() == [("stepone", "1")]


def test_nothing_launches_while_breakpoint_running(large_flow, make_tasks):
    '''Once a breakpoint is running, no further node (breakpoint or not) may
    start until it completes.'''
    _set_breakpoints(large_flow, ("stepone", "0"))
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    _mock_all_procs(scheduler)
    _set_resources(scheduler, max_parallel=3)

    _launch(scheduler)
    assert scheduler.get_running_nodes() == [("stepone", "0")]

    # The breakpoint is still alive; subsequent launch passes are no-ops.
    assert _launch(scheduler) is False
    assert scheduler.get_running_nodes() == [("stepone", "0")]


def test_breakpoint_waits_for_running_nodes_to_drain(large_flow, make_tasks):
    '''A ready breakpoint must not start while other nodes are still running,
    and it must also suppress launching any new ordinary nodes in the
    meantime (so the machine can drain to idle).'''
    _set_breakpoints(large_flow, ("stepone", "0"))
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    procs = _mock_all_procs(scheduler)
    _set_resources(scheduler, max_parallel=3)

    # Pretend an ordinary sibling is already running.
    info = scheduler._TaskScheduler__nodes[("stepone", "1")]
    info["running"] = True
    procs[("stepone", "1")].is_alive.return_value = True
    large_flow.set("record", "status", NodeStatus.RUNNING, step="stepone", index="1")

    # Breakpoint cannot start (something is running) and stepone/2 must be
    # held back so the machine can drain.
    assert _launch(scheduler) is False
    assert scheduler.get_running_nodes() == [("stepone", "1")]


def test_breakpoint_runs_after_drain(large_flow, make_tasks):
    '''After the last running node drains, the held breakpoint runs alone and
    the remaining ordinary sibling still waits behind it.'''
    _set_breakpoints(large_flow, ("stepone", "0"))
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    procs = _mock_all_procs(scheduler)
    _set_resources(scheduler, max_parallel=3)

    info = scheduler._TaskScheduler__nodes[("stepone", "1")]
    info["running"] = True
    procs[("stepone", "1")].is_alive.return_value = True
    large_flow.set("record", "status", NodeStatus.RUNNING, step="stepone", index="1")

    _launch(scheduler)
    assert scheduler.get_running_nodes() == [("stepone", "1")]

    # Drain the running sibling, then the breakpoint takes the machine alone.
    _mark_done(scheduler, large_flow, ("stepone", "1"))
    assert _launch(scheduler) is True
    assert scheduler.get_running_nodes() == [("stepone", "0")]


def test_multiple_breakpoints_run_serially_in_order(large_flow, make_tasks):
    '''Two ready breakpoints run one at a time, earliest-in-execution-order
    first, and a breakpoint always preempts a ready ordinary sibling.'''
    _set_breakpoints(large_flow, ("stepone", "0"), ("stepone", "2"))
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    _mock_all_procs(scheduler)
    _set_resources(scheduler, max_parallel=3)

    # First the earliest breakpoint, alone.
    _launch(scheduler)
    assert scheduler.get_running_nodes() == [("stepone", "0")]

    _mark_done(scheduler, large_flow, ("stepone", "0"))

    # Now the second breakpoint runs alone, ahead of the ordinary stepone/1.
    assert _launch(scheduler) is True
    assert scheduler.get_running_nodes() == [("stepone", "2")]

    _mark_done(scheduler, large_flow, ("stepone", "2"))

    # Only once both breakpoints are done does the ordinary node run.
    assert _launch(scheduler) is True
    assert scheduler.get_running_nodes() == [("stepone", "1")]


def test_not_ready_breakpoint_does_not_block_others(large_flow, make_tasks):
    '''A breakpoint whose dependencies are not yet satisfied must not suppress
    ordinary nodes that are ready to run.'''
    # joinone depends on all three stepone nodes, which have not run yet.
    _set_breakpoints(large_flow, ("joinone", "0"))
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    _mock_all_procs(scheduler)
    _set_resources(scheduler, max_parallel=3)

    _launch(scheduler)
    # The not-yet-ready breakpoint is irrelevant; entry nodes launch normally.
    assert scheduler.get_running_nodes() == [
        ("stepone", "0"), ("stepone", "1"), ("stepone", "2")]


def test_no_breakpoint_launches_in_parallel(large_flow, make_tasks):
    '''Sanity: without breakpoints, all ready entry nodes launch together.'''
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    _mock_all_procs(scheduler)
    _set_resources(scheduler, max_parallel=3)

    assert _launch(scheduler) is True
    assert scheduler.get_running_nodes() == [
        ("stepone", "0"), ("stepone", "1"), ("stepone", "2")]


def test_no_breakpoint_respects_max_parallel(large_flow, make_tasks):
    '''Sanity: the ordinary resource cap is still honored when no breakpoints
    are involved.'''
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    _mock_all_procs(scheduler)
    _set_resources(scheduler, max_parallel=2)

    _launch(scheduler)
    assert scheduler.get_running_nodes() == [("stepone", "0"), ("stepone", "1")]


class _ElsewhereNode(SchedulerNode):
    '''A node whose threads run on another machine, as a Slurm node's do.'''
    @property
    def is_local(self):
        return False


@pytest.mark.parametrize("elsewhere,max_parallel,running", [
    ((), 3, [("stepone", "0")]),
    (("0", "1"), 3, [("stepone", "0"), ("stepone", "1"), ("stepone", "2")]),
    (("0", "1", "2"), 2, [("stepone", "0"), ("stepone", "1")])])
def test_only_nodes_run_here_share_its_cores(large_flow, make_tasks, elsewhere, max_parallel,
                                             running):
    '''Nodes run on this machine share its cores, while one run elsewhere neither waits for them
    nor takes them from a node run here, though maxnodes still holds it (#5363). Guards against
    Slurm nodes running one at a time.'''
    tasks = make_tasks(large_flow)
    for index in elsewhere:
        tasks[("stepone", index)] = _ElsewhereNode(large_flow, "stepone", index)
    scheduler = TaskScheduler(large_flow, tasks)
    _mock_all_procs(scheduler, threads=8)
    _set_resources(scheduler, max_parallel=max_parallel)
    scheduler._TaskScheduler__max_cores = 8

    _launch(scheduler)
    assert scheduler.get_running_nodes() == running


@pytest.mark.parametrize("elsewhere,maxnodes,running", [
    (("0", "1", "2"), 3, [("stepone", "0"), ("stepone", "1"), ("stepone", "2")]),
    (("0", "1", "2"), 2, [("stepone", "0"), ("stepone", "1")]),
    ((), 3, [("stepone", "0")]),
    (("1", "2"), 3, [("stepone", "0"), ("stepone", "1"), ("stepone", "2")]),
    (("0",), 3, [("stepone", "0"), ("stepone", "1")]),
    (("0", "1", "2"), None, [("stepone", "0")])])
def test_maxnodes_not_capped_by_local_cores(large_flow, make_tasks, monkeypatch,
                                            elsewhere, maxnodes, running):
    '''Explicit maxnodes above the local core count lets non-local nodes run in parallel while
    local nodes remain bounded by local cores (#5781).'''
    monkeypatch.setattr(imported_utils, "get_cores", lambda: 1)
    if maxnodes is not None:
        large_flow.option.scheduler.set_maxnodes(maxnodes)
    tasks = make_tasks(large_flow)
    for index in elsewhere:
        tasks[("stepone", index)] = _ElsewhereNode(large_flow, "stepone", index)
    scheduler = TaskScheduler(large_flow, tasks)
    _mock_all_procs(scheduler, threads=1)

    _launch(scheduler)
    assert scheduler.get_running_nodes() == running


def test_negative_maxnodes_clamps_to_one(large_flow, make_tasks, monkeypatch):
    '''Legacy manifests with negative maxnodes must still launch one node at a time.'''
    monkeypatch.setattr(large_flow.option.scheduler, "get_maxnodes", lambda: -1)
    tasks = make_tasks(large_flow)
    for index in ("0", "1", "2"):
        tasks[("stepone", index)] = _ElsewhereNode(large_flow, "stepone", index)
    scheduler = TaskScheduler(large_flow, tasks)
    _mock_all_procs(scheduler, threads=1)

    _launch(scheduler)
    assert scheduler.get_running_nodes() == [("stepone", "0")]


# A failed dependency normally disqualifies a node before it ever starts. The
# option excuses that failure -- read from the node it happened on, never from
# the node that consumes it -- so the consumer launches and runs on whatever
# else arrived.
#
# Nodes here are built directly rather than through Scheduler, so none of them
# carries the builtin flag and every one exercises the non-builtin path.


@pytest.mark.parametrize("error", [NodeStatus.ERROR, NodeStatus.TIMEOUT])
def test_failed_dep_prunes_a_node(large_flow, make_tasks, error):
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    _mock_all_procs(scheduler)
    _set_resources(scheduler, max_parallel=3)

    large_flow.set("record", "status", error, step="joinone", index="0")

    _launch(scheduler)
    for index in ("0", "1", "2"):
        assert scheduler._TaskScheduler__nodes[("steptwo", index)]["proc"] is None


@pytest.mark.parametrize("error", [NodeStatus.ERROR, NodeStatus.TIMEOUT])
def test_an_excused_failed_dep_still_launches_a_node(large_flow, make_tasks, error):
    # Settle the first level before building the scheduler, so the parallel
    # slots belong to steptwo/* rather than to the entry nodes.
    for index in ("0", "1", "2"):
        large_flow.set("record", "status", NodeStatus.SUCCESS, step="stepone", index=index)
    large_flow.set("record", "status", error, step="joinone", index="0")
    large_flow.option.set_continue(True, step="joinone")

    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    _mock_all_procs(scheduler)
    _set_resources(scheduler, max_parallel=3)

    _launch(scheduler)
    for index in ("0", "1", "2"):
        assert ("steptwo", index) in scheduler.get_running_nodes()


def test_continue_on_the_consumer_does_not_excuse_its_dep(large_flow, make_tasks):
    """The excuse belongs to the node that failed. Annotating the consumer is a
    plausible reading of the option and must not work."""
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    _mock_all_procs(scheduler)
    _set_resources(scheduler, max_parallel=3)

    large_flow.set("record", "status", NodeStatus.ERROR, step="joinone", index="0")
    large_flow.option.set_continue(True, step="steptwo")

    _launch(scheduler)
    for index in ("0", "1", "2"):
        assert scheduler._TaskScheduler__nodes[("steptwo", index)]["proc"] is None


def _make_tasks_marking_builtins(proj, make_tasks):
    """Build the task map the way Scheduler does, flagging builtin-tool nodes.

    ``make_tasks`` constructs SchedulerNodes directly, so nothing carries the
    builtin flag -- which is what makes this file a clean harness for the
    non-builtin gate, and also means a test about *builtin* behaviour has to opt
    in or it silently exercises the non-builtin path and passes for the wrong
    reason. Scheduler sets the flag from the node's tool; so does this.
    """
    flow = proj.get("flowgraph", proj.get("option", "flow"), field="schema")
    tasks = make_tasks(proj)
    for (step, index), node in tasks.items():
        if flow.get(step, index, "tool") == "builtin":
            node.set_builtin()
    return tasks


@pytest.mark.parametrize("error", [NodeStatus.ERROR, NodeStatus.TIMEOUT])
def test_a_builtin_with_every_dep_excused_still_launches(large_flow, make_tasks, error):
    """A builtin whose every input failed but was excused launches rather than being pruned,
    so its consumers are not left waiting on a node stuck in PENDING."""
    for index in ("0", "1", "2"):
        large_flow.set("record", "status", error, step="stepone", index=index)
    large_flow.option.set_continue(True, step="stepone")

    scheduler = TaskScheduler(large_flow, _make_tasks_marking_builtins(large_flow, make_tasks))
    _mock_all_procs(scheduler)
    _set_resources(scheduler, max_parallel=3)

    _launch(scheduler)
    assert ("joinone", "0") in scheduler.get_running_nodes()


@pytest.mark.parametrize("error", [NodeStatus.ERROR, NodeStatus.TIMEOUT])
def test_a_builtin_with_every_dep_failed_and_unexcused_is_still_pruned(
        large_flow, make_tasks, error):
    """Without the option the builtins behave exactly as they do today."""
    for index in ("0", "1", "2"):
        large_flow.set("record", "status", error, step="stepone", index=index)

    scheduler = TaskScheduler(large_flow, _make_tasks_marking_builtins(large_flow, make_tasks))
    _mock_all_procs(scheduler)
    _set_resources(scheduler, max_parallel=3)

    _launch(scheduler)
    assert scheduler._TaskScheduler__nodes[("joinone", "0")]["proc"] is None


@pytest.mark.parametrize("error", [NodeStatus.ERROR, NodeStatus.TIMEOUT])
def test_a_builtin_with_a_mix_of_excused_and_unexcused_deps_is_pruned(
        large_flow, make_tasks, error):
    """A builtin with one unexcused failed input is pruned, as a non-builtin would be; every
    failure has to be excused for it to launch."""
    for index in ("0", "1", "2"):
        large_flow.set("record", "status", error, step="stepone", index=index)
    large_flow.option.set_continue(True, step="stepone", index="0")
    large_flow.option.set_continue(True, step="stepone", index="1")
    # stepone/2 failed with no excuse of its own.

    scheduler = TaskScheduler(large_flow, _make_tasks_marking_builtins(large_flow, make_tasks))
    _mock_all_procs(scheduler)
    _set_resources(scheduler, max_parallel=3)

    _launch(scheduler)
    assert scheduler._TaskScheduler__nodes[("joinone", "0")]["proc"] is None


def test_an_excused_dep_does_not_launch_a_node_early(large_flow, make_tasks):
    """Excusing a failure says nothing about the dependencies still running:
    the node waits for its whole fan-in to reach a terminal state first."""
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    _mock_all_procs(scheduler)
    _set_resources(scheduler, max_parallel=3)

    large_flow.option.set_continue(True, step="stepone")
    large_flow.set("record", "status", NodeStatus.ERROR, step="stepone", index="0")
    large_flow.set("record", "status", NodeStatus.SUCCESS, step="stepone", index="1")
    # stepone/2 is still PENDING.

    _launch(scheduler)
    assert ("joinone", "0") not in scheduler.get_running_nodes()
    assert ("joinone", "0") in scheduler.get_nodes_waiting_to_run()


def test_breakpoint_node_with_failed_deps_is_pruned(large_flow, make_tasks):
    '''A breakpoint node whose dependencies failed must still be pruned (its
    proc cleared) rather than waiting forever for an isolated slot.'''
    _set_breakpoints(large_flow, ("steptwo", "0"))
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    _mock_all_procs(scheduler)
    _set_resources(scheduler, max_parallel=3)

    # steptwo/* depend on joinone/0; mark it failed.
    large_flow.set("record", "status", NodeStatus.ERROR, step="joinone", index="0")

    _launch(scheduler)
    info = scheduler._TaskScheduler__nodes[("steptwo", "0")]
    assert info["proc"] is None
    assert ("steptwo", "0") not in scheduler.get_running_nodes()
    assert ("steptwo", "0") not in scheduler.get_nodes_waiting_to_run()


@pytest.mark.timeout(180)
def test_run_end_to_end_with_breakpoint(large_flow, make_tasks):
    '''A full real run with a breakpoint on a middle node still completes all
    nodes successfully.'''
    _set_breakpoints(large_flow, ("steptwo", "1"))
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    scheduler.run(logging.NullHandler())

    for step, index in large_flow.get("flowgraph", "testflow", field="schema").get_nodes():
        assert large_flow.get("record", "status", step=step, index=index) == NodeStatus.SUCCESS


@pytest.mark.timeout(180)
def test_run_end_to_end_with_multiple_breakpoints(large_flow, make_tasks):
    '''A full real run with breakpoints on several nodes across different
    levels completes all nodes successfully.'''
    _set_breakpoints(large_flow,
                     ("stepone", "0"), ("steptwo", "2"), ("stepthree", "1"))
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    scheduler.run(logging.NullHandler())

    for step, index in large_flow.get("flowgraph", "testflow", field="schema").get_nodes():
        assert large_flow.get("record", "status", step=step, index=index) == NodeStatus.SUCCESS


@pytest.mark.timeout(180)
def test_run_end_to_end_single_parallel_under_breakpoint(large_flow, make_tasks,
                                                         monkeypatch):
    '''End-to-end with a breakpoint on every entry node and only a single core
    available: the run must still complete every node successfully (exercises
    the drain-then-isolate path repeatedly under tight resources).'''
    def one_core(*args, **kwargs):
        return 1
    monkeypatch.setattr(imported_utils, "get_cores", one_core)

    _set_breakpoints(large_flow,
                     ("stepone", "0"), ("stepone", "1"), ("stepone", "2"))
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    scheduler.run(logging.NullHandler())

    for step, index in large_flow.get("flowgraph", "testflow", field="schema").get_nodes():
        assert large_flow.get("record", "status", step=step, index=index) == NodeStatus.SUCCESS


def _sleep_forever():
    # Bounded so a failing test cannot leave this behind indefinitely.
    time.sleep(120)


@pytest.mark.timeout(60)
def test_halt_all_ends_node_processes(large_flow, make_tasks):
    '''halt_all() ends the node processes of a run the caller holds no handle to, as a server
    shutting down mid-job needs.
    '''
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))

    proc = get_process_context().Process(target=_sleep_forever)
    proc.start()
    # Present it the way a launched node appears to the halt path.
    scheduler._TaskScheduler__nodes[("sleeper", "0")] = {"proc": proc}

    try:
        assert TaskScheduler.halt_all() == 1
        assert not proc.is_alive()
    finally:
        if proc.is_alive():
            proc.kill()
        proc.join(timeout=10)


@pytest.mark.timeout(60)
def test_cancel_stops_the_run_from_scheduling(large_flow, make_tasks):
    '''A run canceled from node_finished launches nothing further, even with a whole next level
    ready and nothing running for the cancel to stop.
    '''
    class CancelRun(RunListener):
        def node_finished(self, project, step, index):
            scheduler.cancel()

    scheduler = TaskScheduler(large_flow, make_tasks(large_flow), CancelRun())

    scheduler.run(logging.NullHandler())

    assert scheduler.is_canceled()

    # Nothing downstream of the level that was already running was started:
    # 'stepone' is excluded because those are the nodes the cancel landed among,
    # and which of them completed before it arrived is a race.
    flow = large_flow.get("flowgraph", "testflow", field="schema")
    for step, index in flow.get_nodes():
        if step == "stepone":
            continue
        assert large_flow.get("record", "status", step=step, index=index) == \
            NodeStatus.PENDING, f"{step}/{index} was launched after the cancel"


@pytest.mark.timeout(60)
def test_cancel_ends_running_nodes(large_flow, make_tasks):
    '''Cancelling ends what is running, not just what has yet to start'''
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))

    proc = get_process_context().Process(target=_sleep_forever)
    proc.start()
    # Present it the way a launched node appears to the cancel path.
    scheduler._TaskScheduler__nodes[("sleeper", "0")] = {"proc": proc}

    try:
        assert scheduler.cancel() is True
        assert not proc.is_alive()
        assert scheduler.is_canceled()
    finally:
        if proc.is_alive():
            proc.kill()
        proc.join(timeout=10)


def test_cancel_with_nothing_running(large_flow, make_tasks):
    '''A run with no live nodes is still canceled, it just has none to end'''
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))

    assert scheduler.cancel() is False
    assert scheduler.is_canceled()


@pytest.mark.timeout(60)
def test_canceled_scheduler_runs_nothing(large_flow, make_tasks):
    '''A run canceled before its loop starts (a cancel held from setup) launches nothing.'''
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    scheduler.cancel()

    scheduler.run(logging.NullHandler())

    flow = large_flow.get("flowgraph", "testflow", field="schema")
    for step, index in flow.get_nodes():
        assert large_flow.get("record", "status", step=step, index=index) == \
            NodeStatus.PENDING, f"{step}/{index} ran despite the cancel"


def test_halt_asks_each_node_to_cancel_first(large_flow, make_tasks):
    '''A node dispatched elsewhere is not holding its work in the process about
       to be killed, and killing that process is what puts it out of reach'''
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))

    order = []

    class Node:
        def cancel(self):
            order.append("node")

    class Proc:
        def __init__(self):
            self.__alive = True

        def is_alive(self):
            return self.__alive

        def terminate(self):
            order.append("terminate")
            self.__alive = False

        def kill(self):
            pass

        def join(self, timeout=None):
            pass

    scheduler._TaskScheduler__nodes[("elsewhere", "0")] = {
        "name": "elsewhere/0", "node": Node(), "proc": Proc()}

    assert scheduler.cancel() is True
    assert order == ["node", "terminate"]


def test_halt_ends_nodes_even_when_a_cancel_fails(large_flow, make_tasks, project_logger,
                                                  caplog):
    '''A node's cancel is overridden per scheduler and can shell out. Whatever
       it does wrong, the processes still have to be ended -- leaving them alive
       is the deadlock the halt exists to prevent'''
    project_logger(large_flow)
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))

    class Node:
        def cancel(self):
            raise RuntimeError("scancel exploded")

    proc = MagicMock()
    proc.is_alive.return_value = True
    proc.terminate.side_effect = lambda: setattr(proc.is_alive, "return_value", False)

    scheduler._TaskScheduler__nodes[("elsewhere", "0")] = {
        "name": "elsewhere/0", "node": Node(), "proc": proc}

    assert scheduler.cancel() is True
    proc.terminate.assert_called_once()
    assert "Failed to cancel elsewhere/0: scancel exploded" in caplog.text


def _stuck_proc():
    '''A node process that ignores terminate() and ends only when killed.'''
    proc = MagicMock()
    proc.is_alive.return_value = True
    proc.exitcode = None
    proc.join.side_effect = lambda timeout=None: time.sleep(0.01)

    def kill():
        proc.is_alive.return_value = False
        proc.exitcode = -9

    proc.kill.side_effect = kill
    return proc


@pytest.mark.timeout(30)
def test_halt_reaches_kill_while_records_keep_coming(large_flow, make_tasks, monkeypatch):
    '''Records arriving faster than they are dispatched do not hold a wait past its deadline,
    so a node that ignores terminate() is still killed.'''
    record = logging.LogRecord("node", logging.INFO, __file__, 0, "x", None, None)

    class Endless:
        def get_nowait(self):
            return record

    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    monkeypatch.setattr(TaskScheduler, "_TaskScheduler__HALT_TIMEOUT", 0.2)
    proc = _stuck_proc()
    scheduler._TaskScheduler__nodes[("stuck", "0")] = {
        "name": "stuck/0", "proc": proc, "log_queue": Endless()}

    assert scheduler.halt() is True
    proc.kill.assert_called_once()


@pytest.mark.timeout(30)
def test_halt_stops_reading_only_the_killed_nodes_queue(large_flow, make_tasks, monkeypatch):
    '''A node killed part way through a record leaves a read of the rest waiting forever, so
    halt stops reading its queue before killing it, and goes on reading the other nodes'.'''
    stuck = _stuck_proc()

    class StuckQueue:
        def get_nowait(self):
            assert not stuck.kill.called, "read the queue of a killed node"
            raise Empty

    class ExitedQueue:
        '''What a node that exited on terminate() left behind, read only after the kill.'''
        records = [logging.LogRecord("node", logging.INFO, __file__, 0, "last", None, None)]

        def get_nowait(self):
            if not stuck.kill.called or not self.records:
                raise Empty
            return self.records.pop()

    exited = MagicMock()
    exited.is_alive.return_value = True
    exited.exitcode = None

    def terminate():
        exited.is_alive.return_value = False
        exited.exitcode = 1

    exited.terminate.side_effect = terminate

    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    collect = _Collect()
    monkeypatch.setattr(scheduler, "_TaskScheduler__log_handlers", (collect,))
    monkeypatch.setattr(TaskScheduler, "_TaskScheduler__HALT_TIMEOUT", 0.2)
    scheduler._TaskScheduler__nodes[("stuck", "0")] = {
        "name": "stuck/0", "proc": stuck, "log_queue": StuckQueue()}
    scheduler._TaskScheduler__nodes[("exited", "0")] = {
        "name": "exited/0", "proc": exited, "log_queue": ExitedQueue()}

    assert scheduler.halt() is True
    # What run() does last.
    scheduler._TaskScheduler__dispatch_logs()

    stuck.kill.assert_called_once()
    assert [record.getMessage() for record in collect.records] == ["last"]


def test_halt_keeps_the_processes_it_found(large_flow, make_tasks):
    '''The run loop can reap a node, clearing its process, while another thread halts the
    run; the halt goes on with the process it found.'''
    proc = MagicMock()
    proc.is_alive.return_value = True
    proc.exitcode = None
    proc.terminate.side_effect = lambda: setattr(proc.is_alive, "return_value", False)
    info = {"name": "reaped/0", "proc": proc}

    class Node:
        def cancel(self):
            info["proc"] = None

    info["node"] = Node()
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    scheduler._TaskScheduler__nodes[("reaped", "0")] = info

    assert scheduler.halt() is True
    proc.terminate.assert_called_once()


@pytest.mark.timeout(30)
def test_retiring_a_log_queue_waits_for_a_read_in_flight(large_flow, make_tasks):
    '''A node's log queue is retired only between reads, so no read of it is in flight once
    it is retired.'''
    reading = threading.Event()
    proceed = threading.Event()

    class SlowQueue:
        def get_nowait(self):
            reading.set()
            proceed.wait(10)
            raise Empty

    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    info = {"name": "node/0", "proc": None, "log_queue": SlowQueue()}
    scheduler._TaskScheduler__nodes[("node", "0")] = info

    reader = Thread(target=scheduler._TaskScheduler__dispatch_logs)
    reader.start()
    assert reading.wait(10)
    retirer = Thread(target=scheduler._TaskScheduler__retire_log_queue, args=(info,))
    retirer.start()
    retirer.join(0.3)
    waited = retirer.is_alive()

    proceed.set()
    reader.join(10)
    retirer.join(10)

    assert waited, "retired a queue while it was being read"
    assert info["log_queue"] is None


@pytest.mark.timeout(30)
def test_halt_kills_while_a_read_is_stuck(large_flow, make_tasks, monkeypatch):
    '''A read that never returns, as one of a node that died part way through a record does,
    does not keep halt from killing a node that ignores terminate().'''
    reading = threading.Event()
    release = threading.Event()

    class StuckQueue:
        def get_nowait(self):
            reading.set()
            release.wait(20)
            raise Empty

    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    monkeypatch.setattr(TaskScheduler, "_TaskScheduler__HALT_TIMEOUT", 0.2)
    scheduler._TaskScheduler__nodes[("dead", "0")] = {
        "name": "dead/0", "proc": None, "log_queue": StuckQueue()}
    reader = Thread(target=scheduler._TaskScheduler__dispatch_logs)
    reader.start()
    assert reading.wait(10)

    stuck = _stuck_proc()
    scheduler._TaskScheduler__nodes[("stuck", "0")] = {
        "name": "stuck/0", "proc": stuck, "log_queue": None}
    try:
        assert scheduler.halt() is True
        stuck.kill.assert_called_once()
    finally:
        release.set()
        reader.join(10)


class _LaunchRecorder(RunListener):
    """Notes, for each node reported started, whether its process had been started."""
    def __init__(self, proc):
        # The process, not the scheduler: a scheduler and its listener holding
        # each other outlive the test, and a mock process always looks alive, so
        # halt_all() in a later test would find it running.
        self.proc = proc
        self.started = []

    def node_started(self, project, step, index):
        self.started.append(self.proc.start.called)


def _launch_recorder(large_flow, make_tasks, proc):
    listener = _LaunchRecorder(proc)
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow), listener)
    scheduler._TaskScheduler__nodes[("stepone", "0")]["proc"] = proc
    return scheduler, listener


def test_node_started_follows_its_launch(large_flow, make_tasks):
    """A node is reported started, with its start time recorded, only once its process has
    been."""
    scheduler, listener = _launch_recorder(large_flow, make_tasks, MagicMock())

    scheduler._TaskScheduler__start_node(("stepone", "0"))

    assert listener.started == [True]
    assert large_flow.get("record", "starttime", step="stepone", index="0") is not None


def test_failed_launch_is_not_reported_started(large_flow, make_tasks):
    """A node whose process cannot be started is never reported started, nor given a start
    time."""
    def start():
        # Raised fresh: an instance kept on the mock would keep its traceback,
        # and with it the scheduler, alive after the test.
        raise OSError("no more processes")

    proc = MagicMock()
    proc.start.side_effect = start
    scheduler, listener = _launch_recorder(large_flow, make_tasks, proc)

    with pytest.raises(OSError, match="no more processes"):
        scheduler._TaskScheduler__start_node(("stepone", "0"))

    assert listener.started == []
    assert large_flow.get("record", "starttime", step="stepone", index="0") is None


def test_deprecated_pre_node_runs_before_launch(large_flow, make_tasks):
    """pre_node still runs before the node's process starts, so what it changes reaches the
    node."""
    proc = MagicMock()
    seen = []
    with pytest.warns(DeprecationWarning):
        TaskScheduler.register_callback(
            "pre_node", lambda project, step, index: seen.append(proc.start.called))
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    scheduler._TaskScheduler__nodes[("stepone", "0")]["proc"] = proc

    scheduler._TaskScheduler__start_node(("stepone", "0"))

    assert seen == [False]
    proc.start.assert_called_once()


def test_failing_deprecated_pre_node_does_not_stop_launch(large_flow, make_tasks,
                                                          project_logger, caplog):
    """A pre_node that raises is logged, and the node is launched anyway."""
    def pre_node(project, step, index):
        raise ValueError("callback broke")

    project_logger(large_flow)
    with pytest.warns(DeprecationWarning):
        TaskScheduler.register_callback("pre_node", pre_node)
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    proc = MagicMock()
    scheduler._TaskScheduler__nodes[("stepone", "0")]["proc"] = proc

    scheduler._TaskScheduler__start_node(("stepone", "0"))

    proc.start.assert_called_once()
    assert "pre_node callback failed: callback broke" in caplog.text


def test_a_canceled_run_refuses_to_start_a_node(large_flow, make_tasks):
    '''The check that guards a launch, on its own'''
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    scheduler.cancel()

    started = []
    scheduler._TaskScheduler__start_node = started.append

    assert scheduler._TaskScheduler__try_start_node(("stepone", "0")) is False
    assert started == []


def test_a_launch_holds_the_cancel_lock(large_flow, make_tasks):
    '''Starting a node holds the cancel lock, so a cancel cannot land between the flag check
    and the launch and miss the node it was meant to end.
    '''
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))

    held = []

    def start_node(node):
        # From another thread: the lock is reentrant, so probing it from this
        # one would succeed whether or not it is held.
        def probe():
            lock = scheduler._TaskScheduler__launch_lock
            acquired = lock.acquire(blocking=False)
            held.append(not acquired)
            if acquired:
                lock.release()

        thread = Thread(target=probe)
        thread.start()
        thread.join(timeout=10)
        assert not thread.is_alive()

    scheduler._TaskScheduler__start_node = start_node
    scheduler._TaskScheduler__allow_start = lambda node: True

    assert scheduler._TaskScheduler__try_start_node(("stepone", "0")) is True
    assert held == [True], "a node was started without the cancel lock held"


def test_check_reports_a_cancel_rather_than_a_broken_flow(large_flow, make_tasks):
    '''A canceled run did not reach its exit nodes, but reporting that as
       unreachable steps sends the reader hunting a failure that never happened'''
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    scheduler.cancel()

    with pytest.raises(SCRuntimeError, match="run was canceled before completing"):
        scheduler.check()


def _deaf_node_with_a_tool(marker):
    """A node that ignores the terminate, holding a tool the way a task does.

    Stands in for every way a node fails to clean up after itself: killed
    outright by the SIGKILL fallback, wedged in a call that never returns, or
    on a platform where the signal does not arrive as an interrupt at all. In
    each case the tool is left for the scheduler to find.
    """
    import signal as signal_module
    import subprocess

    signal_module.signal(signal_module.SIGTERM, signal_module.SIG_IGN)
    subprocess.Popen(["sleep", marker])
    time.sleep(120)


def _find_marked(marker):
    """The stand-in tool, if it is running."""
    import psutil

    for proc in psutil.process_iter(["cmdline"]):
        try:
            if marker in (proc.info["cmdline"] or []):
                return proc
        except psutil.Error:
            continue
    return None


@pytest.mark.skipif(sys.platform == "win32", reason="posix process tree")
@pytest.mark.timeout(120)
def test_cancel_ends_a_tool_its_node_did_not(large_flow, make_tasks):
    '''Canceling kills a node that ignores SIGTERM and also ends the tool it started, which
    SIGKILL alone would leave running.
    '''
    marker = f"{os.getpid()}42"
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))

    proc = get_process_context().Process(target=_deaf_node_with_a_tool, args=(marker,))
    proc.start()
    scheduler._TaskScheduler__nodes[("deaf", "0")] = {"name": "deaf/0", "proc": proc}

    tool = None
    try:
        deadline = time.time() + 30
        while time.time() < deadline:
            tool = _find_marked(marker)
            if tool:
                break
            time.sleep(0.1)
        assert tool is not None, "the stand-in tool never started"

        assert scheduler.cancel() is True

        assert not proc.is_alive(), "a node that ignores SIGTERM was not killed"
        assert _find_marked(marker) is None, \
            "the node was ended but the tool it started was left running"
    finally:
        if proc.is_alive():
            proc.kill()
            proc.join(timeout=10)
        leftover = _find_marked(marker)
        if leftover:
            leftover.kill()


def test_halt_all_with_nothing_running(large_flow, make_tasks):
    '''A run with no live nodes reports nothing to halt'''
    TaskScheduler(large_flow, make_tasks(large_flow))

    assert TaskScheduler.halt_all() == 0


def test_halt_all_forgets_collected_schedulers(large_flow, make_tasks):
    '''The registry holds schedulers weakly, so a finished run is not kept
       alive by being listed in it'''
    import gc

    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))
    ref = weakref.ref(scheduler)

    del scheduler
    gc.collect()

    assert ref() is None
    assert TaskScheduler.halt_all() == 0


class _OverlapProbeProc:
    '''Stands in for a node process, recording halts that overlap.

    The real hazard is two threads in terminate()/join() on one process racing
    on waitpid, which is timing-dependent and does not reproduce on demand. What
    is deterministic, and what the lock is for, is whether two threads are in
    that section at once.
    '''

    def __init__(self, state):
        self.__state = state
        self.__alive = True

    def is_alive(self):
        return self.__alive

    def terminate(self):
        pass

    def kill(self):
        self.__alive = False

    def join(self, timeout=None):
        with self.__state["lock"]:
            self.__state["inside"] += 1
            self.__state["peak"] = max(self.__state["peak"], self.__state["inside"])
        time.sleep(0.05)
        with self.__state["lock"]:
            self.__state["inside"] -= 1
        self.__alive = False


@pytest.mark.timeout(60)
def test_halt_all_is_serialized(large_flow, make_tasks):
    '''Concurrent halt_all() calls end a run's node processes one thread at a time.'''
    scheduler = TaskScheduler(large_flow, make_tasks(large_flow))

    state = {"lock": Lock(), "inside": 0, "peak": 0}
    for num in range(4):
        scheduler._TaskScheduler__nodes[("sleeper", str(num))] = {
            "proc": _OverlapProbeProc(state)
        }

    errors = []

    def halt():
        try:
            TaskScheduler.halt_all()
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [Thread(target=halt) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    # Checked first: a join that timed out returns just like one that finished,
    # so a thread deadlocked on the lock would otherwise leave both assertions
    # below passing -- and a deadlock is what this lock could introduce.
    for thread in threads:
        assert not thread.is_alive(), "a halting thread never came back"

    assert errors == []
    assert state["peak"] == 1, "two threads halted the same run at once"
