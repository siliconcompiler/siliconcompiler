import pytest
import logging
import re

import os.path

from unittest.mock import patch

from siliconcompiler import Design, Flowgraph, Project, Task
from siliconcompiler import NodeStatus
from siliconcompiler.schema_support.record import RecordSchema
from siliconcompiler.flowgraph import RuntimeFlowgraph
from siliconcompiler.schema import BaseSchema
from siliconcompiler.schema import Parameter
from siliconcompiler.tools.builtin.nop import NOPTask
from siliconcompiler.tools.builtin.join import JoinTask


@pytest.fixture
def large_flow():
    flow = Flowgraph("testflow")

    flow.node("joinone", "siliconcompiler.tools.builtin.join/JoinTask")
    for n in range(3):
        flow.node("stepone", "siliconcompiler.tools.builtin.nop/NOPTask", index=n)
        flow.edge("stepone", "joinone", tail_index=n)

    flow.node("jointwo", "siliconcompiler.tools.builtin.join/JoinTask")
    for n in range(3):
        flow.node("steptwo", "siliconcompiler.tools.builtin.nop/NOPTask", index=n)

        flow.edge("joinone", "steptwo", head_index=n)
        flow.edge("steptwo", "jointwo", tail_index=n)

    flow.node("jointhree", "siliconcompiler.tools.builtin.join/JoinTask")
    for n in range(3):
        flow.node("stepthree", "siliconcompiler.tools.builtin.nop/NOPTask", index=n)

        flow.edge("jointwo", "stepthree", head_index=n)
        flow.edge("stepthree", "jointhree", tail_index=n)

    return flow


class DummyFlow(Flowgraph):
    def __init__(self, name: str = "dummy", dummy: bool = False):
        super().__init__(name)

        if dummy:
            self.node("dummy", "siliconcompiler.tools.builtin.nop/NOPTask")
        else:
            self.node("notdummy", "siliconcompiler.tools.builtin.nop/NOPTask")


def test_init():
    flow = Flowgraph("testflow")
    assert flow.name == "testflow"


def test_node():
    flow = Flowgraph("testflow")
    flow.node("teststep", NOPTask())

    assert flow.get("teststep", "0", "tool") == "builtin"
    assert flow.get("teststep", "0", "task") == "nop"
    assert flow.get("teststep", "0", "taskmodule") == "siliconcompiler.tools.builtin.nop/NOPTask"


def test_node_callback():
    class CheckCallback:
        callbacks = []

        def callback(self, flow: Flowgraph, task: Task):
            self.callbacks.append((flow.name, task))

    check = CheckCallback()
    task = NOPTask()

    flow = Flowgraph("testflow")
    flow._set_callback(check.callback)
    flow.node("teststep", task)

    assert flow.get("teststep", "0", "tool") == "builtin"
    assert flow.get("teststep", "0", "task") == "nop"
    assert flow.get("teststep", "0", "taskmodule") == "siliconcompiler.tools.builtin.nop/NOPTask"
    assert check.callbacks == [("testflow", task)]


def test_node_callback_multiple():
    class CheckCallback:
        callbacks = []

        def callback(self, flow: Flowgraph, task: Task):
            self.callbacks.append((flow.name, task))

    check = CheckCallback()
    task0 = NOPTask()
    task1 = NOPTask()

    flow = Flowgraph("testflow")
    flow._set_callback(check.callback)
    flow.node("teststep0", task0)
    flow.node("teststep1", task1)

    assert flow.get("teststep0", "0", "tool") == "builtin"
    assert flow.get("teststep0", "0", "task") == "nop"
    assert flow.get("teststep0", "0", "taskmodule") == "siliconcompiler.tools.builtin.nop/NOPTask"
    assert flow.get("teststep1", "0", "tool") == "builtin"
    assert flow.get("teststep1", "0", "task") == "nop"
    assert flow.get("teststep1", "0", "taskmodule") == "siliconcompiler.tools.builtin.nop/NOPTask"
    assert check.callbacks == [("testflow", task0), ("testflow", task1)]


def test_node_class():
    flow = Flowgraph("testflow")
    flow.node("teststep", NOPTask)

    assert flow.get("teststep", "0", "tool") == "builtin"
    assert flow.get("teststep", "0", "task") == "nop"
    assert flow.get("teststep", "0", "taskmodule") == "siliconcompiler.tools.builtin.nop/NOPTask"


def test_node_str():
    flow = Flowgraph("testflow")
    flow.node("teststep", "siliconcompiler.tools.builtin.nop/NOPTask")

    assert flow.get("teststep", "0", "tool") == "builtin"
    assert flow.get("teststep", "0", "task") == "nop"
    assert flow.get("teststep", "0", "taskmodule") == "siliconcompiler.tools.builtin.nop/NOPTask"


def test_node_invalid_task():
    flow = Flowgraph("testflow")

    with pytest.raises(ValueError, match=r"^12 is not a string, Task class, or Task instance and "
                                         r"cannot be used to setup a task\.$"):
        flow.node("teststep", 12)


def test_node_step_name():
    flow = Flowgraph("testflow")

    # Valid step
    flow.node("teststep", NOPTask())

    # Invalid step
    with pytest.raises(ValueError, match=r"^teststep/ is not a valid step, it cannot contain '/'$"):
        flow.node("teststep/", NOPTask())


def test_node_index_name():
    flow = Flowgraph("testflow")

    # Valid index
    flow.node("teststep", NOPTask(), index="index")

    # Invalid index
    with pytest.raises(ValueError, match=r"^index/ is not a valid index, it cannot contain '/'$"):
        flow.node("teststep", NOPTask(), index="index/")


@pytest.mark.parametrize("name,message", [
    ("", "'' is not a valid {what}"),
    (".", "'.' is not a valid {what}"),
    ("..", "'..' is not a valid {what}"),
    ("a\\b", "a\\b is not a valid {what}, it cannot contain '\\\\'"),
    ("a\0b", "a\0b is not a valid {what}, it cannot contain '\\x00'"),
], ids=["empty", "dot", "dotdot", "backslash", "nul"])
@pytest.mark.parametrize("what", ["step", "index"])
def test_node_name_not_path_segment(what, name, message):
    # A step and an index each name one directory of the build.
    names = {"step": "teststep", "index": "0"}
    names[what] = name

    with pytest.raises(ValueError, match=rf"^{re.escape(message.format(what=what))}$"):
        Flowgraph("testflow").node(names["step"], NOPTask(), index=names["index"])


@pytest.mark.parametrize("what", ["step", "index"])
def test_node_name_with_dot(what):
    flow = Flowgraph("testflow")
    names = {"step": "teststep", "index": "0"}
    names[what] = "synthesis.timing"

    flow.node(names["step"], NOPTask(), index=names["index"])
    assert flow.get(names["step"], names["index"], "task") == "nop"


def test_node_index():
    flow = Flowgraph("testflow")
    flow.node("teststep", "siliconcompiler.tools.builtin.nop/NOPTask", index=1)

    assert flow.get("teststep", "0", "tool") is None
    assert flow.get("teststep", "0", "task") is None
    assert flow.get("teststep", "0", "taskmodule") is None

    assert flow.get("teststep", "1", "tool") == "builtin"
    assert flow.get("teststep", "1", "task") == "nop"
    assert flow.get("teststep", "1", "taskmodule") == "siliconcompiler.tools.builtin.nop/NOPTask"


@pytest.mark.parametrize("step", [Parameter.GLOBAL_KEY, "default",
                                  "sc_collected_files", "sc_config", "sc_blah"])
def test_node_reserved_step(step):
    flow = Flowgraph("testflow")

    with pytest.raises(ValueError, match=rf"^{re.escape(step)} is a reserved name$"):
        flow.node(step, "siliconcompiler.tools.builtin.nop/NOPTask")


def test_node_allow_step():
    Flowgraph("testflow").node("scblah", "siliconcompiler.tools.builtin.nop/NOPTask")


@pytest.mark.parametrize("name", ["global", "globals"])
def test_node_allow_global_step(name):
    # "global" is no longer reserved: the global sentinel serializes under
    # GLOBAL_KEY ("*"), freeing the bare word for flow nodes.
    Flowgraph("testflow").node(name, "siliconcompiler.tools.builtin.nop/NOPTask")


@pytest.mark.parametrize("index", [Parameter.GLOBAL_KEY, "default"])
def test_node_reserved_index(index):
    flow = Flowgraph("testflow")

    with pytest.raises(ValueError, match=rf"^{re.escape(index)} is a reserved name$"):
        flow.node("teststep", "siliconcompiler.tools.builtin.nop/NOPTask", index=index)


def test_node_allow_global_index():
    Flowgraph("testflow").node(
        "teststep", "siliconcompiler.tools.builtin.nop/NOPTask", index="global")


@pytest.mark.parametrize("index", ["0", 0])
def test_check_node_name(index):
    Flowgraph.check_node_name("place", index)


@pytest.mark.parametrize("step,index", [
    ("default", "0"),
    (Parameter.GLOBAL_KEY, "0"),
    ("", "0"),
    ("place/route", "0"),
    ("..", "0"),
    ("place", "default"),
    ("place", Parameter.GLOBAL_KEY),
    ("place", "0/1"),
    ("place", ".."),
])
def test_check_node_name_invalid(step, index):
    with pytest.raises(ValueError):
        Flowgraph.check_node_name(step, index)


def test_edge():
    flow = Flowgraph("testflow")
    flow.node("stepone", "siliconcompiler.tools.builtin.nop/NOPTask")
    flow.node("steptwo", "siliconcompiler.tools.builtin.nop/NOPTask")

    flow.edge("stepone", "steptwo")

    assert flow.get("steptwo", "0", "input") == [("stepone", "0")]


def test_edge_double():
    flow = Flowgraph("testflow")
    flow.node("stepone", "siliconcompiler.tools.builtin.nop/NOPTask")
    flow.node("steptwo", "siliconcompiler.tools.builtin.nop/NOPTask")

    flow.edge("stepone", "steptwo")
    flow.edge("stepone", "steptwo")

    assert flow.get("steptwo", "0", "input") == [("stepone", "0")]


def test_edge_multiple_inputs():
    flow = Flowgraph("testflow")
    flow.node("stepone", "siliconcompiler.tools.builtin.nop/NOPTask", index=0)
    flow.node("stepone", "siliconcompiler.tools.builtin.nop/NOPTask", index=1)
    flow.node("steptwo", "siliconcompiler.tools.builtin.nop/NOPTask", index=0)
    flow.node("steptwo", "siliconcompiler.tools.builtin.nop/NOPTask", index=1)

    flow.edge("stepone", "steptwo", tail_index=0)
    flow.edge("stepone", "steptwo", tail_index=1)

    assert flow.get("steptwo", "0", "input") == [("stepone", "0"), ("stepone", "1")]
    assert flow.get("steptwo", "1", "input") == []


def test_edge_multiple_outputs():
    flow = Flowgraph("testflow")
    flow.node("stepone", "siliconcompiler.tools.builtin.nop/NOPTask", index=0)
    flow.node("stepone", "siliconcompiler.tools.builtin.nop/NOPTask", index=1)
    flow.node("steptwo", "siliconcompiler.tools.builtin.nop/NOPTask", index=0)
    flow.node("steptwo", "siliconcompiler.tools.builtin.nop/NOPTask", index=1)

    flow.edge("stepone", "steptwo", head_index=0)
    flow.edge("stepone", "steptwo", head_index=1)

    assert flow.get("steptwo", "0", "input") == [("stepone", "0")]
    assert flow.get("steptwo", "1", "input") == [("stepone", "0")]


def test_edge_undefined():
    flow = Flowgraph("testflow")
    flow.node("stepone", "siliconcompiler.tools.builtin.nop/NOPTask")

    with pytest.raises(ValueError, match=r"^steptwo/0 is not a defined node in testflow\.$"):
        flow.edge("stepone", "steptwo")


def test_remove_node_one_index(large_flow):
    large_flow.remove_node("steptwo", "1")

    assert large_flow.getkeys("steptwo") == ("0", "2")
    assert large_flow.get("jointwo", "0", "input") == [
        ('joinone', '0'), ('steptwo', '0'), ('steptwo', '2')]


def test_remove_node_all_index(large_flow):
    large_flow.remove_node("steptwo")

    assert 'steptwo' not in large_flow.getkeys()
    assert large_flow.get("jointwo", "0", "input") == [('joinone', '0')]


def test_remove_node_no_step(large_flow):
    with pytest.raises(ValueError,
                       match='^invalidstep is not a valid step in testflow$'):
        large_flow.remove_node("invalidstep")


def test_remove_node_no_index(large_flow):
    with pytest.raises(ValueError,
                       match='^4 is not a valid index for steptwo in testflow$'):
        large_flow.remove_node('steptwo', 4)


def test_insert_node(large_flow):
    large_flow.insert_node(
        "newnode", "siliconcompiler.tools.builtin.nop/NOPTask", before_step="joinone"
    )

    assert ("newnode", "0") in large_flow.get_nodes()
    assert large_flow.get_execution_order() == (
        (('stepone', '0'), ('stepone', '1'), ('stepone', '2')),
        (('joinone', '0'),),
        (('newnode', '0'),),
        (('steptwo', '0'), ('steptwo', '1'), ('steptwo', '2')),
        (('jointwo', '0'),),
        (('stepthree', '0'), ('stepthree', '1'), ('stepthree', '2')),
        (('jointhree', '0'),))
    assert large_flow.get_node_outputs("joinone", "0") == (('newnode', '0'),)
    assert large_flow.get_node_outputs("newnode", "0") == \
        (('steptwo', '0'), ('steptwo', '1'), ('steptwo', '2'))


def test_insert_node_callback(large_flow):
    class CheckCallback:
        callbacks = []

        def callback(self, flow: Flowgraph, task: Task):
            self.callbacks.append((flow.name, task))

    check = CheckCallback()

    large_flow._set_callback(check.callback)
    large_flow.insert_node(
        "newnode", "siliconcompiler.tools.builtin.nop/NOPTask", before_step="joinone"
    )

    assert ("newnode", "0") in large_flow.get_nodes()
    assert large_flow.get_execution_order() == (
        (('stepone', '0'), ('stepone', '1'), ('stepone', '2')),
        (('joinone', '0'),),
        (('newnode', '0'),),
        (('steptwo', '0'), ('steptwo', '1'), ('steptwo', '2')),
        (('jointwo', '0'),),
        (('stepthree', '0'), ('stepthree', '1'), ('stepthree', '2')),
        (('jointhree', '0'),))
    assert large_flow.get_node_outputs("joinone", "0") == (('newnode', '0'),)
    assert large_flow.get_node_outputs("newnode", "0") == \
        (('steptwo', '0'), ('steptwo', '1'), ('steptwo', '2'))

    assert [(name, task.task()) for name, task in check.callbacks] == [("testflow", "nop")]


def test_insert_node_branch(large_flow):
    large_flow.insert_node(
        "newnode", "siliconcompiler.tools.builtin.nop/NOPTask",
        before_step="stepone",
        before_index=2
    )

    assert ("newnode", "0") in large_flow.get_nodes()
    assert large_flow.get_execution_order() == (
        (('stepone', '0'), ('stepone', '1'), ('stepone', '2')),
        (('newnode', '0'),),
        (('joinone', '0'),),
        (('steptwo', '0'), ('steptwo', '1'), ('steptwo', '2')),
        (('jointwo', '0'),),
        (('stepthree', '0'), ('stepthree', '1'), ('stepthree', '2')),
        (('jointhree', '0'),))
    assert large_flow.get_node_outputs("stepone", "0") == (('joinone', '0'),)
    assert large_flow.get_node_outputs("stepone", "1") == (('joinone', '0'),)
    assert large_flow.get_node_outputs("stepone", "2") == (('newnode', '0'),)
    assert large_flow.get_node_outputs("joinone", "0") == \
        (('steptwo', '0'), ('steptwo', '1'), ('steptwo', '2'))


def test_insert_node_invalid(large_flow):
    with pytest.raises(ValueError, match=r"^invalid/0 is not a valid node in testflow$"):
        large_flow.insert_node(
            "newnode", "siliconcompiler.tools.builtin.nop/NOPTask", before_step="invalid"
        )


def test_rename_node_preserves_task(large_flow):
    # joinone is a single-index node feeding all steptwo indices
    large_flow.rename_node("joinone", "merge")

    assert "joinone" not in large_flow.getkeys()
    assert "merge" in large_flow.getkeys()

    # Task binding follows the rename
    assert large_flow.get("merge", "0", "tool") == "builtin"
    assert large_flow.get("merge", "0", "task") == "join"
    assert large_flow.get("merge", "0", "taskmodule") == \
        "siliconcompiler.tools.builtin.join/JoinTask"


def test_rename_node_rewires_inputs(large_flow):
    large_flow.rename_node("joinone", "merge")

    # merge inherits joinone's inputs...
    assert large_flow.get("merge", "0", "input") == [
        ("stepone", "0"), ("stepone", "1"), ("stepone", "2")]

    # ...and the downstream steptwo nodes now point at merge
    for n in range(3):
        assert large_flow.get("steptwo", str(n), "input") == [("merge", "0")]


def test_rename_node_multi_index(large_flow):
    # stepone has three indices; rename must carry them all
    large_flow.rename_node("stepone", "start")

    assert "stepone" not in large_flow.getkeys()
    assert large_flow.getkeys("start") == ("0", "1", "2")

    # downstream joinone now references start for every index
    assert large_flow.get("joinone", "0", "input") == [
        ("start", "0"), ("start", "1"), ("start", "2")]


def test_rename_node_preserves_topology(large_flow):
    large_flow.rename_node("steptwo", "middle")

    assert large_flow.get_execution_order() == (
        (('stepone', '0'), ('stepone', '1'), ('stepone', '2')),
        (('joinone', '0'),),
        (('middle', '0'), ('middle', '1'), ('middle', '2')),
        (('jointwo', '0'),),
        (('stepthree', '0'), ('stepthree', '1'), ('stepthree', '2')),
        (('jointhree', '0'),))


def test_rename_node_preserves_goals():
    flow = Flowgraph("testflow")
    flow.node("synthesis", NOPTask())
    flow.get_graph_node("synthesis", "0").add_goal("errors", 0)

    flow.rename_node("synthesis", "syn")

    assert "synthesis" not in flow.getkeys()
    assert flow.get_graph_node("syn", "0").get_goal("errors") == 0


def test_rename_node_entry_node(large_flow):
    # renaming an entry node keeps it an entry node
    large_flow.rename_node("stepone", "start")
    assert large_flow.get_entry_nodes() == (
        ("start", "0"), ("start", "1"), ("start", "2"))


def test_rename_node_exit_node(large_flow):
    large_flow.rename_node("jointhree", "finish")
    assert large_flow.get_exit_nodes() == (("finish", "0"),)


def test_rename_node_dotted_name(large_flow):
    # dotted names (the grouping convention) are valid targets
    large_flow.rename_node("joinone", "synthesis.min")
    assert "synthesis.min" in large_flow.getkeys()
    assert large_flow.get_node_outputs("synthesis.min", "0") == (
        ("steptwo", "0"), ("steptwo", "1"), ("steptwo", "2"))


def test_rename_node_clears_cache(large_flow):
    # populate caches
    assert ("joinone", "0") in large_flow.get_nodes()

    large_flow.rename_node("joinone", "merge")

    nodes = large_flow.get_nodes()
    assert ("joinone", "0") not in nodes
    assert ("merge", "0") in nodes


def test_rename_node_same_name_noop(large_flow):
    before = large_flow.get_execution_order()
    large_flow.rename_node("joinone", "joinone")
    assert large_flow.get_execution_order() == before
    assert "joinone" in large_flow.getkeys()


def test_rename_node_invalid_step(large_flow):
    with pytest.raises(ValueError,
                       match=r"^invalidstep is not a valid step in testflow$"):
        large_flow.rename_node("invalidstep", "whatever")


def test_rename_node_existing_target(large_flow):
    with pytest.raises(ValueError,
                       match=r"^steptwo is already defined in testflow$"):
        large_flow.rename_node("joinone", "steptwo")


def test_rename_node_reserved_target(large_flow):
    with pytest.raises(ValueError, match=r"^default is a reserved name$"):
        large_flow.rename_node("joinone", "default")


def test_rename_node_slash_target(large_flow):
    with pytest.raises(ValueError,
                       match=r"^bad/name is not a valid step, it cannot contain '/'$"):
        large_flow.rename_node("joinone", "bad/name")


def test_rename_node_self_referential_indices():
    # a step whose indices feed a shared node, then a join fanning back:
    # ensure references from the renamed step to itself are rewired too
    flow = Flowgraph("testflow")
    flow.node("a", NOPTask())
    flow.node("b", NOPTask())
    flow.edge("a", "b")
    flow.node("c", NOPTask())
    flow.edge("b", "c")

    flow.rename_node("b", "b.renamed")

    assert flow.get("b.renamed", "0", "input") == [("a", "0")]
    assert flow.get("c", "0", "input") == [("b.renamed", "0")]
    assert flow.get_execution_order() == (
        (("a", "0"),),
        (("b.renamed", "0"),),
        (("c", "0"),))


def test_rename_node_intra_step_reference():
    # An edge between two indices of the *same* step: after copying the step
    # to its new name, that input still references the old name and must be
    # rewired to the new name too.
    flow = Flowgraph("testflow")
    flow.node("s", NOPTask(), index=0)
    flow.node("s", NOPTask(), index=1)
    flow.edge("s", "s", tail_index=0, head_index=1)

    flow.rename_node("s", "renamed")

    assert "s" not in flow.getkeys()
    assert flow.get("renamed", "0", "input") == []
    assert flow.get("renamed", "1", "input") == [("renamed", "0")]
    assert flow.get_execution_order() == (
        (("renamed", "0"),),
        (("renamed", "1"),))


def test_rename_node_preserves_arbitrary_fields():
    # Fields beyond task/goal (e.g. weight) are copied generically.
    flow = Flowgraph("testflow")
    flow.node("synthesis", NOPTask())
    flow.get_graph_node("synthesis", "0").add_weight("area_cells", 2.5)

    flow.rename_node("synthesis", "syn")

    assert flow.get_graph_node("syn", "0").get_weight("area_cells") == 2.5


def test_rename_node_keeps_graph_valid(large_flow):
    assert large_flow.validate()
    large_flow.rename_node("steptwo", "middle")
    assert large_flow.validate()


def test_get_nodes(large_flow):
    assert large_flow.get_nodes() == (
        ('joinone', '0'), ('jointhree', '0'), ('jointwo', '0'),
        ('stepone', '0'), ('stepone', '1'), ('stepone', '2'),
        ('stepthree', '0'), ('stepthree', '1'), ('stepthree', '2'),
        ('steptwo', '0'), ('steptwo', '1'), ('steptwo', '2'))

    # check cache
    assert large_flow.get_nodes() is large_flow.get_nodes()


def test_get_nodes_cache_update(large_flow):
    assert large_flow.get_nodes() == (
        ('joinone', '0'), ('jointhree', '0'), ('jointwo', '0'),
        ('stepone', '0'), ('stepone', '1'), ('stepone', '2'),
        ('stepthree', '0'), ('stepthree', '1'), ('stepthree', '2'),
        ('steptwo', '0'), ('steptwo', '1'), ('steptwo', '2'))

    large_flow.node("testnode", NOPTask())

    assert large_flow.get_nodes() == (
        ('joinone', '0'), ('jointhree', '0'), ('jointwo', '0'),
        ('stepone', '0'), ('stepone', '1'), ('stepone', '2'),
        ('stepthree', '0'), ('stepthree', '1'), ('stepthree', '2'),
        ('steptwo', '0'), ('steptwo', '1'), ('steptwo', '2'),
        ('testnode', '0'))


def test_get_entry_nodes(large_flow):
    large_flow.node("testnode", NOPTask())

    assert large_flow.get_entry_nodes() == (('stepone', '0'), ('stepone', '1'), ('stepone', '2'),
                                            ('testnode', '0'))

    # check cache
    assert large_flow.get_entry_nodes() is large_flow.get_entry_nodes()


def test_get_exit_nodes(large_flow):
    large_flow.node("testnode", NOPTask())

    assert large_flow.get_exit_nodes() == (('jointhree', '0'), ('testnode', '0'))

    # check cache
    assert large_flow.get_exit_nodes() is large_flow.get_exit_nodes()


def test_get_execution_order_forward(large_flow):
    large_flow.node("testnode", NOPTask())

    assert large_flow.get_execution_order() == (
        (('stepone', '0'), ('stepone', '1'), ('stepone', '2'), ('testnode', '0')),
        (('joinone', '0'),),
        (('steptwo', '0'), ('steptwo', '1'), ('steptwo', '2')),
        (('jointwo', '0'),),
        (('stepthree', '0'), ('stepthree', '1'), ('stepthree', '2')),
        (('jointhree', '0'),))

    # check cache
    assert large_flow.get_execution_order() is large_flow.get_execution_order()
    assert large_flow.get_execution_order() is not large_flow.get_execution_order(reverse=True)


def test_get_execution_order_reverse(large_flow):
    large_flow.node("testnode", NOPTask())

    assert large_flow.get_execution_order(reverse=True) == (
        (('jointhree', '0'), ('testnode', '0')),
        (('stepthree', '0'), ('stepthree', '1'), ('stepthree', '2')),
        (('jointwo', '0'),),
        (('steptwo', '0'), ('steptwo', '1'), ('steptwo', '2')),
        (('joinone', '0'),),
        (('stepone', '0'), ('stepone', '1'), ('stepone', '2')))

    # check cache
    assert large_flow.get_execution_order(reverse=True) is \
        large_flow.get_execution_order(reverse=True)
    assert large_flow.get_execution_order(reverse=True) is not large_flow.get_execution_order()


def test_get_node_outputs(large_flow):
    large_flow.node("testnode", NOPTask())

    assert large_flow.get_node_outputs("testnode", "0") == tuple()
    assert large_flow.get_node_outputs("stepone", "0") == (("joinone", "0"),)
    assert large_flow.get_node_outputs("stepone", "1") == (("joinone", "0"),)
    assert large_flow.get_node_outputs("stepone", "2") == (("joinone", "0"),)
    assert large_flow.get_node_outputs("joinone", "0") == (
        ('steptwo', '0'), ('steptwo', '1'), ('steptwo', '2'))
    assert large_flow.get_node_outputs("steptwo", "0") == (("jointwo", "0"),)
    assert large_flow.get_node_outputs("steptwo", "1") == (("jointwo", "0"),)
    assert large_flow.get_node_outputs("steptwo", "2") == (("jointwo", "0"),)
    assert large_flow.get_node_outputs("jointwo", "0") == (
        ('stepthree', '0'), ('stepthree', '1'), ('stepthree', '2'))
    assert large_flow.get_node_outputs("stepthree", "0") == (("jointhree", "0"),)
    assert large_flow.get_node_outputs("stepthree", "1") == (("jointhree", "0"),)
    assert large_flow.get_node_outputs("stepthree", "2") == (("jointhree", "0"),)
    assert large_flow.get_node_outputs("jointhree", "0") == tuple()

    # check cache
    assert large_flow.get_node_outputs("testnode", "0") is \
        large_flow.get_node_outputs("testnode", "0")


def test_get_node_outputs_invalid(large_flow):
    with pytest.raises(ValueError, match=r"^testnode/0 is not a valid node$"):
        large_flow.get_node_outputs("testnode", "0")


def test_graph():
    rtl_flow = Flowgraph("rtl")
    rtl_flow.node("import", NOPTask())
    rtl_flow.node("syn", NOPTask())
    rtl_flow.node("export", NOPTask())
    rtl_flow.edge("import", "syn")
    rtl_flow.edge("syn", "export")

    apr_flow = Flowgraph("apr")
    apr_flow.node("floorplan", NOPTask())
    apr_flow.node("place", NOPTask())
    apr_flow.node("cts", NOPTask())
    apr_flow.node("route", NOPTask())
    apr_flow.edge("floorplan", "place")
    apr_flow.edge("place", "cts")
    apr_flow.edge("cts", "route")

    signoff_flow = Flowgraph("signoff")
    signoff_flow.node("extspice", NOPTask())
    signoff_flow.node("drc", NOPTask())
    signoff_flow.node("lvs", NOPTask())
    signoff_flow.edge("drc", "lvs")

    flow = Flowgraph("composite")
    flow.graph(rtl_flow, name="rtl")
    flow.graph(apr_flow, name="apr")
    flow.graph(signoff_flow, name="signoff")

    flow.edge("rtl.export", "apr.floorplan")
    flow.edge("apr.route", "signoff.extspice")
    flow.edge("apr.route", "signoff.drc")

    assert flow.get_execution_order() == (
        (('rtl.import', '0'),),
        (('rtl.syn', '0'),),
        (('rtl.export', '0'),),
        (('apr.floorplan', '0'),),
        (('apr.place', '0'),),
        (('apr.cts', '0'),),
        (('apr.route', '0'),),
        (('signoff.drc', '0'), ('signoff.extspice', '0')),
        (('signoff.lvs', '0'),))


def test_graph_no_names():
    rtl_flow = Flowgraph("rtl")
    rtl_flow.node("import", NOPTask())
    rtl_flow.node("syn", NOPTask())
    rtl_flow.node("export", NOPTask())
    rtl_flow.edge("import", "syn")
    rtl_flow.edge("syn", "export")

    apr_flow = Flowgraph("apr")
    apr_flow.node("floorplan", NOPTask())
    apr_flow.node("place", NOPTask())
    apr_flow.node("cts", NOPTask())
    apr_flow.node("route", NOPTask())
    apr_flow.edge("floorplan", "place")
    apr_flow.edge("place", "cts")
    apr_flow.edge("cts", "route")

    signoff_flow = Flowgraph("signoff")
    signoff_flow.node("extspice", NOPTask())
    signoff_flow.node("drc", NOPTask())
    signoff_flow.node("lvs", NOPTask())
    signoff_flow.edge("drc", "lvs")

    flow = Flowgraph("composite")
    flow.graph(rtl_flow)
    flow.graph(apr_flow)
    flow.graph(signoff_flow)

    flow.edge("export", "floorplan")
    flow.edge("route", "extspice")
    flow.edge("route", "drc")

    assert flow.get_execution_order() == (
        (('import', '0'),),
        (('syn', '0'),),
        (('export', '0'),),
        (('floorplan', '0'),),
        (('place', '0'),),
        (('cts', '0'),),
        (('route', '0'),),
        (('drc', '0'), ('extspice', '0')),
        (('lvs', '0'),))


def test_graph_overlapping_names():
    rtl_flow = Flowgraph("rtl")
    rtl_flow.node("import", NOPTask())

    apr_flow = Flowgraph("apr")
    apr_flow.node("import", NOPTask())

    flow = Flowgraph("composite")
    flow.graph(rtl_flow)

    with pytest.raises(ValueError, match=r"^import is already defined$"):
        flow.graph(apr_flow)


def test_graph_invalid_subgraph_type():
    rtl_flow = Flowgraph("rtl")
    rtl_flow.node("import", NOPTask())

    apr_flow = BaseSchema()

    flow = Flowgraph("composite")
    flow.graph(rtl_flow)

    with pytest.raises(ValueError,
                       match=r"^subflow must a Flowgraph, not: "
                             r"<class 'siliconcompiler\.schema\.baseschema\.BaseSchema'>$"):
        flow.graph(apr_flow)


def test_graph_callback():
    class CheckCallback:
        callbacks = []

        def callback(self, flow: Flowgraph, task: Task):
            self.callbacks.append((flow.name, task))

    check = CheckCallback()
    task = NOPTask()

    flow = Flowgraph("testflow")
    flow._set_callback(check.callback)
    flow.node("teststep", task)

    other_flow = Flowgraph("rtl")
    other_task = NOPTask()
    other_flow.node("import", other_task)

    flow.graph(other_flow)

    assert flow.get("teststep", "0", "tool") == "builtin"
    assert flow.get("teststep", "0", "task") == "nop"
    assert flow.get("teststep", "0", "taskmodule") == "siliconcompiler.tools.builtin.nop/NOPTask"
    assert flow.get("import", "0", "tool") == "builtin"
    assert flow.get("import", "0", "task") == "nop"
    assert flow.get("import", "0", "taskmodule") == "siliconcompiler.tools.builtin.nop/NOPTask"
    assert [(flow, task.task()) for flow, task in check.callbacks] == \
        [("testflow", "nop"), ("testflow", "nop")]


def test_validate(large_flow):
    assert large_flow.validate()


def test_validate_duplicate_edge(large_flow, caplog):
    large_flow.add("joinone", "0", "input", ("stepone", "0"))
    assert not large_flow.validate(logger=logging.getLogger())
    assert "Duplicate edge from stepone/0 to joinone/0 in the testflow flowgraph" in caplog.text


def test_validate_missing_node(large_flow, caplog):
    large_flow.add("joinone", "0", "input", ("notvalid", "0"))
    assert not large_flow.validate(logger=logging.getLogger())
    assert "notvalid/0 is missing in the testflow flowgraph" in caplog.text


@pytest.mark.parametrize("item", ["tool", "task", "taskmodule"])
def test_validate_missing_config(large_flow, caplog, item):
    large_flow.unset("joinone", "0", item)
    assert not large_flow.validate(logger=logging.getLogger())
    assert f"joinone/0 is missing a {item} definition in the testflow flowgraph" in caplog.text


def test_validate_loop(large_flow, caplog):
    large_flow.add("stepone", "2", "input", ("jointwo", "0"))
    assert not large_flow.validate(logger=logging.getLogger())
    assert "Loop detected in testflow: stepone/0 -> joinone/0 -> steptwo/0 -> jointwo/0 -> " \
        "stepone/2 -> joinone/0" in caplog.text
    assert "Loop detected in testflow: stepone/1 -> joinone/0 -> steptwo/0 -> jointwo/0 -> " \
        "stepone/2 -> joinone/0" in caplog.text


@pytest.mark.parametrize("with_entry", [False, True])
def test_validate_disconnected_loop(with_entry, caplog):
    """A cycle can have no path from any entry node."""
    flow = Flowgraph("testflow")
    if with_entry:
        flow.node("start", NOPTask())
        flow.node("finish", NOPTask())
        flow.edge("start", "finish")
    flow.node("a", NOPTask())
    flow.node("b", NOPTask())
    flow.edge("a", "b")
    flow.edge("b", "a")

    assert not flow.validate(logger=logging.getLogger())
    assert "Loop detected in testflow: a/0 -> b/0 -> a/0" in caplog.text


def test_validate_deep_flow():
    """A valid sequence of steps need not fit in the Python call stack."""
    flow = Flowgraph("deep")
    for index in range(1100):
        flow.node("step", NOPTask(), index=index)
        if index:
            flow.edge("step", "step", tail_index=index - 1, head_index=index)
    assert flow.validate()


def test_validate_shared_branches_not_revisited(monkeypatch):
    """A shared successor should be expanded once, not once per path."""
    flow = Flowgraph("diamond")
    for name in ("start", "left", "right", "join", "finish", "other"):
        flow.node(name, NOPTask())
    for tail, head in (("start", "left"), ("start", "right"),
                       ("left", "join"), ("right", "join"),
                       ("other", "join"), ("join", "finish")):
        flow.edge(tail, head)

    expansions = []
    find_loops = Flowgraph._Flowgraph__find_loops

    class CountedOutputs(dict):
        def __getitem__(self, node):
            expansions.append(node)
            return super().__getitem__(node)

    def count_expansions(start, outputs, finished):
        return find_loops(start, CountedOutputs(outputs), finished)

    monkeypatch.setattr(Flowgraph, "_Flowgraph__find_loops", staticmethod(count_expansions))
    assert flow.validate()
    assert sorted(expansions) == sorted(flow.get_nodes())


def test_validate_disconnected_loop_with_duplicate_edge(caplog):
    flow = Flowgraph("testflow")
    for name in ("start", "finish", "a", "b"):
        flow.node(name, NOPTask())
    flow.edge("start", "finish")
    flow.add("finish", "0", "input", ("start", "0"))
    flow.edge("a", "b")
    flow.edge("b", "a")

    assert not flow.validate(logger=logging.getLogger())
    assert "Duplicate edge from start/0 to finish/0" in caplog.text
    assert "Loop detected in testflow:" in caplog.text


@pytest.mark.parametrize("linked", [False, True])
def test_validate_entry_and_entryless_loops(linked, caplog):
    flow = Flowgraph("testflow")
    for name in ("entry", "first", "second", "z_a", "z_b"):
        flow.node(name, NOPTask())
    flow.edge("entry", "first")
    flow.edge("first", "second")
    flow.edge("second", "first")
    flow.edge("z_a", "z_b")
    flow.edge("z_b", "z_a")
    if linked:
        # The entryless loop can reach the entry-reachable loop, but not vice versa.
        flow.edge("z_b", "first")

    assert not flow.validate(logger=logging.getLogger())
    reports = [message for message in caplog.messages if message.startswith("Loop detected")]
    assert len(reports) == 2
    assert "entry/0 -> first/0 -> second/0 -> first/0" in reports[0]
    assert "z_a/0 -> z_b/0 -> z_a/0" in reports[1]


def test_runtime_init():
    with pytest.raises(ValueError,
                       match=r"^base must a Flowgraph, not: "
                             r"<class 'siliconcompiler\.schema\.baseschema\.BaseSchema'>$"):
        RuntimeFlowgraph(BaseSchema())


def test_runtime_nodes_from():
    apr_flow = Flowgraph("apr")
    apr_flow.node("floorplan", NOPTask())
    apr_flow.node("place", NOPTask())
    apr_flow.node("cts", NOPTask())
    apr_flow.node("route", NOPTask())
    apr_flow.edge("floorplan", "place")
    apr_flow.edge("place", "cts")
    apr_flow.edge("cts", "route")

    runtime = RuntimeFlowgraph(apr_flow, from_steps=["place"])
    assert runtime.get_nodes() == (('cts', '0'), ('place', '0'), ('route', '0'))
    assert runtime.get_execution_order() == ((('place', '0'),), (('cts', '0'),), (('route', '0'),))


def test_runtime_nodes_to():
    apr_flow = Flowgraph("apr")
    apr_flow.node("floorplan", NOPTask())
    apr_flow.node("place", NOPTask())
    apr_flow.node("cts", NOPTask())
    apr_flow.node("route", NOPTask())
    apr_flow.edge("floorplan", "place")
    apr_flow.edge("place", "cts")
    apr_flow.edge("cts", "route")

    runtime = RuntimeFlowgraph(apr_flow, to_steps=["place"])
    assert runtime.get_nodes() == (('floorplan', '0'), ('place', '0'))
    assert runtime.get_execution_order() == ((('floorplan', '0'),), (('place', '0'),))


def test_runtime_nodes_from_to():
    apr_flow = Flowgraph("apr")
    apr_flow.node("floorplan", NOPTask())
    apr_flow.node("place", NOPTask())
    apr_flow.node("cts", NOPTask())
    apr_flow.node("route", NOPTask())
    apr_flow.edge("floorplan", "place")
    apr_flow.edge("place", "cts")
    apr_flow.edge("cts", "route")

    runtime = RuntimeFlowgraph(apr_flow, from_steps=["place"], to_steps=["cts"])
    assert runtime.get_nodes() == (('cts', '0'), ('place', '0'))
    assert runtime.get_execution_order() == ((('place', '0'),), (('cts', '0'),))


def test_runtime_nodes_from_with_bypass_edge():
    # Regression: when a downstream node has a bypass edge from an entry node
    # that does not pass through the `from` step, the runtime graph must still
    # only contain nodes at or after `from`. A previous bug in __walk_graph
    # mutated a shared path list across sibling recursive calls, which caused
    # the bypass entry chain to leak into the returned set when a sibling
    # walk subsequently reached the `from` node.
    flow = Flowgraph("bypass")
    flow.node("entry_bypass", NOPTask())
    flow.node("entry_main", NOPTask())
    flow.node("upstream", NOPTask())
    flow.node("from_node", NOPTask())
    flow.node("converge", NOPTask())
    flow.node("exit_node", NOPTask())

    # Main chain: entry_main -> upstream -> from_node -> converge -> exit_node
    flow.edge("entry_main", "upstream")
    flow.edge("upstream", "from_node")
    flow.edge("from_node", "converge")
    flow.edge("converge", "exit_node")

    # Bypass edge into converge that does NOT pass through from_node.
    # Add it BEFORE the from_node edge so converge's input list visits the
    # bypass first, exercising the path-mutation bug.
    flow_bypass = Flowgraph("bypass2")
    flow_bypass.node("entry_bypass", NOPTask())
    flow_bypass.node("entry_main", NOPTask())
    flow_bypass.node("upstream", NOPTask())
    flow_bypass.node("from_node", NOPTask())
    flow_bypass.node("converge", NOPTask())
    flow_bypass.node("exit_node", NOPTask())
    flow_bypass.edge("entry_bypass", "converge")  # bypass first
    flow_bypass.edge("entry_main", "upstream")
    flow_bypass.edge("upstream", "from_node")
    flow_bypass.edge("from_node", "converge")
    flow_bypass.edge("converge", "exit_node")

    runtime = RuntimeFlowgraph(flow_bypass, from_steps=["from_node"])
    # Must include only from_node and downstream; must NOT include
    # entry_bypass, entry_main, or upstream.
    assert runtime.get_nodes() == (
        ('converge', '0'), ('exit_node', '0'), ('from_node', '0'))
    assert runtime.get_entry_nodes() == (('from_node', '0'),)


def test_runtime_nodes_from_with_upstream_chain_bypass():
    # Regression: stronger version of the bypass bug -- a multi-step upstream
    # chain (entry -> A -> B -> C) feeds into a downstream node via a bypass
    # edge, while the linear chain also leads to `from`. Without the fix,
    # the upstream chain (A, B, C) leaks into the runtime nodes.
    flow = Flowgraph("upstream_bypass")
    flow.node("entry", NOPTask())
    flow.node("a", NOPTask())
    flow.node("b", NOPTask())
    flow.node("c", NOPTask())
    flow.node("from_node", NOPTask())
    flow.node("downstream", NOPTask())
    flow.node("exit_node", NOPTask())

    # entry -> a -> b -> c -> from_node -> downstream -> exit_node  (main chain)
    flow.edge("entry", "a")
    flow.edge("a", "b")
    flow.edge("b", "c")
    flow.edge("c", "from_node")
    flow.edge("from_node", "downstream")
    flow.edge("downstream", "exit_node")

    # Bypass: c also feeds directly into downstream, skipping from_node.
    # Add this edge first so walk visits it before the from_node edge.
    # Use a new flow built in the right order to control input ordering.
    flow2 = Flowgraph("upstream_bypass2")
    flow2.node("entry", NOPTask())
    flow2.node("a", NOPTask())
    flow2.node("b", NOPTask())
    flow2.node("c", NOPTask())
    flow2.node("from_node", NOPTask())
    flow2.node("downstream", NOPTask())
    flow2.node("exit_node", NOPTask())
    flow2.edge("entry", "a")
    flow2.edge("a", "b")
    flow2.edge("b", "c")
    flow2.edge("c", "downstream")  # bypass -- added BEFORE from_node edge
    flow2.edge("c", "from_node")
    flow2.edge("from_node", "downstream")
    flow2.edge("downstream", "exit_node")

    runtime = RuntimeFlowgraph(flow2, from_steps=["from_node"])
    # Must NOT include entry, a, b, c -- they are upstream of from_node.
    assert runtime.get_nodes() == (
        ('downstream', '0'), ('exit_node', '0'), ('from_node', '0'))
    assert runtime.get_entry_nodes() == (('from_node', '0'),)


def test_runtime_get_nodes_args_none(large_flow):
    runtime = RuntimeFlowgraph(large_flow, args=(None, None))
    assert runtime.get_entry_nodes() == (('stepone', '0'), ('stepone', '1'), ('stepone', '2'))


def test_runtime_get_nodes_args(large_flow):
    runtime = RuntimeFlowgraph(large_flow, args=("stepone", "0"))
    assert runtime.get_nodes() == (('stepone', '0'),)


def test_runtime_get_entry_nodes_args(large_flow):
    runtime = RuntimeFlowgraph(large_flow, args=("stepone", "0"))
    assert runtime.get_entry_nodes() == (('stepone', '0'),)


def test_runtime_get_exit_nodes_args(large_flow):
    runtime = RuntimeFlowgraph(large_flow, args=("stepone", "0"))
    assert runtime.get_exit_nodes() == (('stepone', '0'),)


def test_runtime_get_nodes_args_just_step(large_flow):
    runtime = RuntimeFlowgraph(large_flow, args=("stepone", None))
    assert runtime.get_nodes() == (('stepone', '0'), ('stepone', '1'), ('stepone', '2'))


def test_runtime_get_entry_nodes_args_just_step(large_flow):
    runtime = RuntimeFlowgraph(large_flow, args=("stepone", None))
    assert runtime.get_entry_nodes() == (('stepone', '0'), ('stepone', '1'), ('stepone', '2'))


def test_runtime_get_exit_nodes_args_just_step(large_flow):
    runtime = RuntimeFlowgraph(large_flow, args=("stepone", None))
    assert runtime.get_exit_nodes() == (('stepone', '0'), ('stepone', '1'), ('stepone', '2'))


def test_runtime_nodes_prune(large_flow):
    runtime = RuntimeFlowgraph(large_flow, prune_nodes=[
        ("stepone", "0"), ("steptwo", "1"), ("stepthree", "2")])
    assert runtime.get_nodes() == (
        ('joinone', '0'), ('jointhree', '0'), ('jointwo', '0'),
        ('stepone', '1'), ('stepone', '2'),
        ('stepthree', '0'), ('stepthree', '1'),
        ('steptwo', '0'), ('steptwo', '2'))
    assert runtime.get_execution_order() == (
        (('stepone', '1'), ('stepone', '2')),
        (('joinone', '0'),),
        (('steptwo', '0'), ('steptwo', '2')),
        (('jointwo', '0'),),
        (('stepthree', '0'), ('stepthree', '1')),
        (('jointhree', '0'),))


def test_runtime_get_entry_nodes_prune_from(large_flow):
    runtime = RuntimeFlowgraph(large_flow, prune_nodes=[
        ("stepone", "0"), ("steptwo", "1"), ("stepthree", "2")])
    assert runtime.get_entry_nodes() == (('stepone', '1'), ('stepone', '2'))


def test_runtime_from_project(large_flow):
    project = Project(Design("test"))
    project.set_flow(large_flow)
    project.option.add_from("steptwo")
    project.option.add_to("jointwo")
    project.option.add_prune(("steptwo", "1"))

    runtime = RuntimeFlowgraph.from_project(project)
    assert runtime.get_nodes() == (('jointwo', '0'), ('steptwo', '0'), ('steptwo', '2'))


def test_runtime_from_project_no_flow():
    with pytest.raises(KeyError):
        RuntimeFlowgraph.from_project(Project(Design("test")))


def test_runtime_get_nodes_starting_at_invalid(large_flow):
    runtime = RuntimeFlowgraph(large_flow, prune_nodes=[
        ("stepone", "0"), ("steptwo", "1"), ("stepthree", "2")])
    with pytest.raises(ValueError, match=r"^stepone/0 is not a valid node$"):
        runtime.get_nodes_starting_at("stepone", "0")


def test_runtime_get_nodes_starting_at(large_flow):
    runtime = RuntimeFlowgraph(large_flow, prune_nodes=[
        ("stepone", "0"), ("steptwo", "1"), ("stepthree", "2")])
    assert runtime.get_nodes_starting_at("steptwo", "0") == (
        ('jointhree', '0'), ('jointwo', '0'),
        ('stepthree', '0'), ('stepthree', '1'),
        ('steptwo', '0'))


def test_runtime_get_nodes_starting_at_forward_bypass():
    # Regression: the path-mutation bug fixed in __walk_graph could also
    # manifest in forward walks (reverse=False). When a node has multiple
    # outputs and one branch leads to a dead-end (no path to a `to` node),
    # the dead-end branch must not pollute the result returned for the
    # branch that DOES reach `to`.
    #
    # get_node_outputs returns sorted children, so we name nodes so the
    # dead-end branch ('dead_*') sorts BEFORE the to-reaching branch
    # ('reach_*'). This forces the walk to visit the dead-end first,
    # mutating the shared path, then walk the reaching branch which would
    # incorrectly return set(path) including the dead-end nodes pre-fix.
    flow = Flowgraph("forward_bypass")
    flow.node("start", NOPTask())
    flow.node("dead_x", NOPTask())
    flow.node("dead_y", NOPTask())
    flow.node("reach_m", NOPTask())
    flow.node("target", NOPTask())

    flow.edge("start", "dead_x")
    flow.edge("dead_x", "dead_y")
    flow.edge("start", "reach_m")
    flow.edge("reach_m", "target")

    runtime = RuntimeFlowgraph(flow, to_steps=["target"])
    # Sanity: runtime nodes computed via reverse walk are correct.
    assert runtime.get_nodes() == (
        ('reach_m', '0'), ('start', '0'), ('target', '0'))
    # Forward walk from `start` should only return nodes that lead to
    # `target`. Without the fix, `dead_x` and `dead_y` leak in because
    # walking them first pollutes the shared path, and the subsequent
    # reach_m -> target walk returns set(path) carrying that pollution.
    assert runtime.get_nodes_starting_at("start", "0") == (
        ('reach_m', '0'), ('start', '0'), ('target', '0'))


def test_runtime_get_entry_nodes(large_flow):
    runtime = RuntimeFlowgraph(large_flow, prune_nodes=[
        ("stepone", "0"), ("steptwo", "1"), ("stepthree", "2")])
    assert runtime.get_entry_nodes() == (('stepone', '1'), ('stepone', '2'))


def test_runtime_get_exit_nodes(large_flow):
    runtime = RuntimeFlowgraph(large_flow, prune_nodes=[
        ("stepone", "0"), ("steptwo", "1"), ("stepthree", "2")])
    assert runtime.get_exit_nodes() == (('jointhree', '0'),)


def test_runtime_invalid_from_step_raises(large_flow):
    with pytest.raises(ValueError,
                       match=r"from_steps \['step1'\] are not defined in flow 'testflow'"):
        RuntimeFlowgraph(large_flow, from_steps=["step1"])


def test_runtime_invalid_to_step_raises(large_flow):
    with pytest.raises(ValueError,
                       match=r"to_steps \['step1'\] are not defined in flow 'testflow'"):
        RuntimeFlowgraph(large_flow, to_steps=["step1"])


def test_runtime_invalid_from_step_partial_raises(large_flow):
    # Even when one valid step is mixed with an invalid one, we should raise
    # rather than silently ignore the typo.
    with pytest.raises(ValueError,
                       match=r"from_steps \['typo'\] are not defined in flow 'testflow'"):
        RuntimeFlowgraph(large_flow, from_steps=["stepone", "typo"])


def test_runtime_args_invalid_step_raises(large_flow):
    with pytest.raises(ValueError,
                       match=r"step 'nope' is not defined in flow 'testflow'"):
        RuntimeFlowgraph(large_flow, args=("nope", None))


def test_runtime_args_int_index(large_flow):
    # Indices passed as ints must be normalized to strings so membership
    # checks against get_nodes() (which always returns string indices) don't
    # silently miss the node.
    runtime = RuntimeFlowgraph(large_flow, args=("stepone", 1))
    assert runtime.get_nodes() == (("stepone", "1"),)
    assert runtime.get_entry_nodes() == (("stepone", "1"),)
    assert runtime.get_exit_nodes() == (("stepone", "1"),)


def test_runtime_get_entry_nodes_jumbled_values(large_flow):
    all_steps = ["stepone", "joinone", "steptwo", "jointwo", "stepthree", "jointhree"]
    runtime = RuntimeFlowgraph(large_flow, from_steps=all_steps, to_steps=all_steps)
    assert runtime.get_entry_nodes() == (('stepone', '0'), ('stepone', '1'), ('stepone', '2'))
    assert runtime.get_exit_nodes() == (('jointhree', '0'),)


def test_runtime_get_exit_nodes_jumbled_values(large_flow):
    all_steps = ["stepone", "joinone", "steptwo", "jointwo", "stepthree", "jointhree"]
    runtime = RuntimeFlowgraph(large_flow, from_steps=all_steps, to_steps=all_steps)
    assert runtime.get_entry_nodes() == (('stepone', '0'), ('stepone', '1'), ('stepone', '2'))
    assert runtime.get_exit_nodes() == (('jointhree', '0'),)


def test_runtime_get_nodes_flows():
    '''
    A -- B -- C -- D
    |              |
    ----------------
    '''
    flow = Flowgraph('test')
    flow.node('A', JoinTask())

    flow.node('B', JoinTask())
    flow.edge('A', 'B')

    flow.node('C', JoinTask())
    flow.edge('B', 'C')

    flow.node('D', JoinTask())
    flow.edge('A', 'D')
    flow.edge('C', 'D')

    assert RuntimeFlowgraph(flow).get_nodes() == (
        ('A', '0'), ('B', '0'), ('C', '0'), ('D', '0'))


def test_runtime_get_nodes_flows_to():
    '''
    Check to ensure forked graph is handled properly with to
    A -- B -- C -- D
    |    |    |    |
    Aa  [Ba]  Ca   Da
    '''
    flow = Flowgraph('test')

    prev = None
    for n in ('A', 'B', 'C', 'D'):
        flow.node(n, NOPTask())
        flow.node(n + 'a', NOPTask())
        flow.edge(n, n + 'a')

        if prev:
            flow.edge(prev, n)

        prev = n

    assert RuntimeFlowgraph(flow, to_steps=["Ba"]).get_nodes() == (
        ('A', '0'),
        ('B', '0'),
        ('Ba', '0')
    )


def test_runtime_get_nodes_flows_to_multiple():
    '''
    Check to ensure forked graph is handled properly with to and multiple ends
    A -- B -- C -- D
    |    |    |    |
    Aa  [Ba]  Ca  [Da]
    '''
    flow = Flowgraph('test')

    prev = None
    for n in ('A', 'B', 'C', 'D'):
        flow.node(n, NOPTask())
        flow.node(n + 'a', NOPTask())
        flow.edge(n, n + 'a')

        if prev:
            flow.edge(prev, n)

        prev = n

    assert RuntimeFlowgraph(flow, to_steps=["Ba", "Da"]).get_nodes() == (
        ('A', '0'),
        ('B', '0'),
        ('Ba', '0'),
        ('C', '0'),
        ('D', '0'),
        ('Da', '0')
    )


def test_runtime_get_nodes_flows_from():
    '''
    Check to ensure forked graph is handled properly with from
    A --{B}-- C -- D
    |    |    |    |
    Aa   Ba   Ca   Da
    '''
    flow = Flowgraph('test')

    prev = None
    for n in ('A', 'B', 'C', 'D'):
        flow.node(n, NOPTask())
        flow.node(n + 'a', NOPTask())
        flow.edge(n, n + 'a')

        if prev:
            flow.edge(prev, n)

        prev = n

    assert RuntimeFlowgraph(flow, from_steps=["B"]).get_nodes() == (
        ('B', '0'),
        ('Ba', '0'),
        ('C', '0'),
        ('Ca', '0'),
        ('D', '0'),
        ('Da', '0')
    )


def test_runtime_get_nodes_flows_from_to():
    '''
    Check to ensure forked graph is handled properly with from/to
    A --{B}-- C -- D
    |    |    |    |
    Aa   Ba  [Ca]  Da
    '''
    flow = Flowgraph('test')

    prev = None
    for n in ('A', 'B', 'C', 'D'):
        flow.node(n, NOPTask())
        flow.node(n + 'a', NOPTask())
        flow.edge(n, n + 'a')

        if prev:
            flow.edge(prev, n)

        prev = n

    assert RuntimeFlowgraph(flow, from_steps=["B"], to_steps=["Ca"]).get_nodes() == (
        ('B', '0'),
        ('C', '0'),
        ('Ca', '0')
    )


def test_runtime_get_nodes_flows_disjoint_graph_from():
    '''
    get_nodes from B on a disjoint flowgraph returns B onward and none of the other graph.
    A --{B}-- C -- D
    E -- F -- G -- H
    '''
    flow = Flowgraph('test')

    prev = None
    for n in ('A', 'B', 'C', 'D'):
        flow.node(n, NOPTask())

        if prev:
            flow.edge(prev, n)

        prev = n

    prev = None
    for n in ('E', 'F', 'G', 'H'):
        flow.node(n, NOPTask())

        if prev:
            flow.edge(prev, n)

        prev = n

    assert RuntimeFlowgraph(flow, from_steps=["B"]).get_nodes() == (
        ('B', '0'),
        ('C', '0'),
        ('D', '0')
    )


def test_runtime_get_nodes_flows_disjoint_graph_to():
    '''
    get_nodes to C on a disjoint flowgraph returns up to C and none of the other graph.
    A -- B --[C]-- D
    E -- F -- G -- H
    '''
    flow = Flowgraph('test')

    prev = None
    for n in ('A', 'B', 'C', 'D'):
        flow.node(n, NOPTask())

        if prev:
            flow.edge(prev, n)

        prev = n

    prev = None
    for n in ('E', 'F', 'G', 'H'):
        flow.node(n, NOPTask())

        if prev:
            flow.edge(prev, n)

        prev = n

    assert RuntimeFlowgraph(flow, to_steps=["C"]).get_nodes() == (
        ('A', '0'),
        ('B', '0'),
        ('C', '0')
    )


def test_runtime_get_nodes_flows_disjoint_graph_from_to():
    '''
    get_nodes from B to C on a disjoint flowgraph returns B..C and none of the other graph.
    A --{B}--[C]-- D
    E -- F -- G -- H
    '''
    flow = Flowgraph('test')

    prev = None
    for n in ('A', 'B', 'C', 'D'):
        flow.node(n, NOPTask())

        if prev:
            flow.edge(prev, n)

        prev = n

    prev = None
    for n in ('E', 'F', 'G', 'H'):
        flow.node(n, NOPTask())

        if prev:
            flow.edge(prev, n)

        prev = n

    assert RuntimeFlowgraph(flow, from_steps=["B"], to_steps=["C"]).get_nodes() == (
        ('B', '0'),
        ('C', '0')
    )


def test_runtime_get_nodes_flows_cut_middle():
    '''
    Check to ensure get_nodes properly handles pruning the middle node
    {A} -- {X} --C -- [D]
    '''
    flow = Flowgraph('test')

    prev = None
    for n in ('A', 'B', 'C', 'D'):
        flow.node(n, NOPTask())

        if prev:
            flow.edge(prev, n)

        prev = n

    assert RuntimeFlowgraph(flow, prune_nodes=[("B", "0")]).get_nodes() == tuple()


def test_get_node_inputs_no_record(large_flow):
    runtime = RuntimeFlowgraph(large_flow, prune_nodes=[
        ("stepone", "0"), ("steptwo", "1"), ("stepthree", "2")])
    assert runtime.get_node_inputs("stepone", "1") == []
    assert runtime.get_node_inputs("joinone", "0") == [('stepone', '1'), ('stepone', '2')]
    assert runtime.get_node_inputs("steptwo", "0") == [('joinone', '0')]


def test_get_node_inputs_no_record_from(large_flow):
    runtime = RuntimeFlowgraph(large_flow, from_steps=["jointwo"], prune_nodes=[
        ("stepone", "0"), ("steptwo", "1"), ("stepthree", "2")])
    assert runtime.get_node_inputs("jointwo", "0") == [('steptwo', '0'), ('steptwo', '2')]
    assert runtime.get_node_inputs("stepthree", "0") == [('jointwo', '0')]


def test_get_node_inputs_record_skipped(large_flow):
    runtime = RuntimeFlowgraph(large_flow, prune_nodes=[
        ("stepone", "0"), ("steptwo", "1"), ("stepthree", "2")])

    record = RecordSchema()
    record.set("status", NodeStatus.SKIPPED, step="stepone", index="1")

    assert runtime.get_node_inputs("stepone", "1", record=record) == []
    assert runtime.get_node_inputs("joinone", "0", record=record) == [('stepone', '2')]
    assert runtime.get_node_inputs("steptwo", "0", record=record) == [('joinone', '0')]


def test_get_node_inputs_record_skipped_from(large_flow):
    runtime = RuntimeFlowgraph(large_flow, from_steps=["jointwo"], prune_nodes=[
        ("stepone", "0"), ("steptwo", "1"), ("stepthree", "2")])

    record = RecordSchema()
    record.set("status", NodeStatus.SKIPPED, step="steptwo", index="0")

    assert runtime.get_node_inputs("jointwo", "0", record=record) == [
        ('joinone', '0'), ('steptwo', '2')]


def test_get_node_inputs_skipped_outside_runtime_filters_pruned(large_flow):
    # Regression: when a SKIPPED input node is outside the runtime view
    # (e.g. excluded by `from`), get_node_inputs must still apply prune
    # filtering when falling back to the base flowgraph's inputs. Previously
    # the fallback used self.__base.get(..., "input") directly and could
    # leak pruned nodes into the returned dependency list.
    runtime = RuntimeFlowgraph(
        large_flow,
        from_steps=["steptwo"],
        prune_nodes=[("stepone", "0")])

    record = RecordSchema()
    # joinone/0 is upstream of `from` (so it's outside runtime) AND it is
    # marked SKIPPED, which forces the fallback path.
    record.set("status", NodeStatus.SKIPPED, step="joinone", index="0")

    # joinone/0's base inputs are stepone/[0,1,2], but stepone/0 is pruned.
    # The result must NOT include the pruned node.
    assert runtime.get_node_inputs("steptwo", "0", record=record) == [
        ('stepone', '1'), ('stepone', '2')]
    assert runtime.get_node_inputs("stepthree", "0", record=record) == [('jointwo', '0')]


def test_get_node_inputs_invalid(large_flow):
    runtime = RuntimeFlowgraph(large_flow, prune_nodes=[
        ("stepone", "0"), ("steptwo", "1"), ("stepthree", "2")])

    with pytest.raises(ValueError, match=r"^stepone/0 is not a valid node$"):
        runtime.get_node_inputs("stepone", "0")


def test_runtime_get_completed_nodes_no_record(large_flow):
    assert RuntimeFlowgraph(large_flow).get_completed_nodes() == []


def test_runtime_get_completed_nodes_with_record(large_flow):
    record = RecordSchema()
    record.set("status", NodeStatus.SKIPPED, step="stepone", index="1")
    record.set("status", NodeStatus.SUCCESS, step="stepone", index="0")

    assert RuntimeFlowgraph(large_flow).get_completed_nodes(record=record) == [
        ('stepone', '0'), ('stepone', '1')]


def test_runtime_validate_nothing(large_flow):
    assert RuntimeFlowgraph.validate(large_flow) is True


def test_runtime_validate_invalid_steps(large_flow, caplog):
    assert RuntimeFlowgraph.validate(
        large_flow,
        from_steps=["nothere"],
        to_steps=["notthere"], logger=logging.getLogger()) is False

    assert "From nothere is not defined in the testflow flowgraph" in caplog.text
    assert "To notthere is not defined in the testflow flowgraph" in caplog.text


def test_runtime_validate_invalid_node(large_flow, caplog):
    assert RuntimeFlowgraph.validate(
        large_flow,
        prune_nodes=[("notthis", "0")], logger=logging.getLogger()) is False

    assert "notthis/0 is not defined in the testflow flowgraph" in caplog.text


def test_runtime_validate_prune_exits(large_flow, caplog):
    assert RuntimeFlowgraph.validate(
        large_flow,
        prune_nodes=[("jointhree", "0")], logger=logging.getLogger()) is False

    assert "pruning removed all exit nodes for jointhree in the testflow flowgraph" in caplog.text


def test_runtime_validate_prune_entry(large_flow, caplog):
    assert RuntimeFlowgraph.validate(
        large_flow,
        prune_nodes=[("stepone", "0"), ("stepone", "1"), ("stepone", "2")],
        logger=logging.getLogger()) is False

    assert "pruning removed all entry nodes for stepone in the testflow flowgraph" in caplog.text


def test_runtime_validate_prune_entry_valid(large_flow, caplog):
    assert RuntimeFlowgraph.validate(
        large_flow,
        prune_nodes=[("stepone", "0"), ("stepone", "1")], logger=logging.getLogger()) is True


def test_runtime_validate_prune_path(large_flow, caplog):
    assert RuntimeFlowgraph.validate(
        large_flow,
        prune_nodes=[("joinone", "0"), ("stepone", "2")], logger=logging.getLogger()) is False

    assert "pruning removed all entry nodes for stepone in the testflow flowgraph" in caplog.text


def test_runtime_validate_disjoint(caplog):
    flow = Flowgraph("testflow")

    flow.node("stepone", "siliconcompiler.tools.builtin.nop/NOPTask")
    flow.node("steptwo", "siliconcompiler.tools.builtin.nop/NOPTask")

    assert RuntimeFlowgraph.validate(
        flow,
        from_steps=["stepone"],
        to_steps=["steptwo"], logger=logging.getLogger()) is False

    assert "no path from stepone/0 to steptwo/0 in the testflow flowgraph" in caplog.text


def test_runtime_validate_with_from():
    flow = Flowgraph("testflow")

    flow.node("stepone", "siliconcompiler.tools.builtin.nop/NOPTask")
    flow.node("steptwo", "siliconcompiler.tools.builtin.nop/NOPTask")
    flow.node("stepthree", "siliconcompiler.tools.builtin.nop/NOPTask")
    flow.node("stepfour", "siliconcompiler.tools.builtin.nop/NOPTask")
    flow.node("leaf", "siliconcompiler.tools.builtin.nop/NOPTask", index=0)
    flow.node("leaf", "siliconcompiler.tools.builtin.nop/NOPTask", index=1)
    flow.node("leaf", "siliconcompiler.tools.builtin.nop/NOPTask", index=2)
    flow.node("leaf", "siliconcompiler.tools.builtin.nop/NOPTask", index=3)
    flow.edge("stepone", "leaf", head_index=0)
    flow.edge("steptwo", "leaf", head_index=1)
    flow.edge("stepthree", "leaf", head_index=2)
    flow.edge("stepfour", "leaf", head_index=3)
    flow.edge("stepone", "steptwo")
    flow.edge("steptwo", "stepthree")
    flow.edge("stepthree", "stepfour")

    runtime = RuntimeFlowgraph(flow, from_steps=["stepthree"])
    assert runtime.get_execution_order() == (
        (('stepthree', '0'),),
        (('leaf', '2'), ('stepfour', '0')),
        (('leaf', '3'),)
    )
    assert runtime.get_entry_nodes() == (('stepthree', '0'),)
    assert runtime.get_exit_nodes() == (('leaf', '2'), ('leaf', '3'))


def test_get_task_module_invalid():
    with pytest.raises(ValueError, match=r"^teststep/testindex is not a valid node in testflow\.$"):
        Flowgraph("testflow").get_task_module("teststep", "testindex")


def test_get_task_module(large_flow):
    assert large_flow.get_task_module("joinone", "0") is JoinTask
    assert large_flow.get_task_module("stepone", "0") is NOPTask


def test_get_task_module_ensure_cache(large_flow):
    assert large_flow.get_task_module("joinone", "0") is JoinTask

    with patch.dict(large_flow._Flowgraph__cache_tasks,
                    {"siliconcompiler.tools.builtin.join/JoinTask": None}):
        assert large_flow.get_task_module("joinone", "0") is None


def test_get_task_module_error(large_flow):
    assert large_flow.set("joinone", "0", "taskmodule", "notvalid.module/cls")
    with pytest.raises(ModuleNotFoundError, match=r"^No module named 'notvalid'$"):
        large_flow.get_task_module("joinone", "0")


def test_get_task_cls_not_found(large_flow):
    assert large_flow.set("joinone", "0", "taskmodule", "siliconcompiler/notaclass")
    with pytest.raises(AttributeError,
                       match=r"^module 'siliconcompiler' has no attribute 'notaclass'$"):
        large_flow.get_task_module("joinone", "0")


def test_get_task_formatting_error(large_flow):
    assert large_flow.set("joinone", "0", "taskmodule", "notvalid.module")
    with pytest.raises(ValueError,
                       match=r"^Task module name is not correctly formatted as <full\.module\."
                             r"path>/<ClassName>: notvalid\.module$"):
        large_flow.get_task_module("joinone", "0")


def test_get_all_tasks(large_flow):
    assert set(large_flow.get_all_tasks()) == set([
        NOPTask, JoinTask
    ])


def test_write_flowgraph(large_flow, has_graphviz):
    large_flow.write_flowgraph("test.png")
    assert os.path.isfile("test.png")


def test_get_task_module_invalid_format():
    with pytest.raises(ValueError,
                       match=r"^Task module name is not correctly formatted as <full\.module\."
                             r"path>/<ClassName>: something$"):
        Flowgraph()._Flowgraph__get_task_module("something")


def test_get_task_module_invalid_type():
    with pytest.raises(ValueError,
                       match=r"^Task module name is not correctly formatted as <full\.module\."
                             r"path>/<ClassName>: None$"):
        Flowgraph()._Flowgraph__get_task_module(None)


def test_flowgraph_recovery():
    base = DummyFlow(dummy=True)
    check = DummyFlow.from_manifest(cfg=base.getdict(), lazyload=False)
    assert base.getdict() == check.getdict()


def test_flowgraph_recovery_cache_from_dict():
    base = DummyFlow(dummy=True)
    check = DummyFlow()
    start_nodes = check.get_nodes()
    check._from_dict(base.getdict(), [], [])
    assert check.get_nodes() != start_nodes
    assert check.get_nodes() == base.get_nodes()
