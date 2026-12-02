import pytest

import os.path

from lambdapdk.sky130 import Sky130PDK

from siliconcompiler import ASIC, PDK, Design, Flowgraph
from siliconcompiler.flows.drcflow import DRCFlow
from siliconcompiler.scheduler import SchedulerNode
from siliconcompiler.targets import skywater130_demo
from siliconcompiler.tools.magic import MagicPDK, drc, extspice


class _MagicSky130PDK(Sky130PDK, MagicPDK):
    pass


def _edge_violation_project(datadir, pdk_margin=None):
    # sky130 layout with a 5um x 5um met1 square and, as its rightmost shape, a
    # 0.10um wide met1 strip (met1.1 requires 0.14um). Magic marks the width
    # error from 6.100 to 6.140, 0.04um past the cell's bounding box.
    design = Design("edge_violation")
    with design.active_fileset("layout"):
        design.set_topmodule("edge_violation")
        design.add_file(os.path.join(datadir, "magic_edge_violation.gds"))

    proj = ASIC(design)
    proj.add_fileset("layout")
    pdk = _MagicSky130PDK()
    # Always set, so a margin from the PDK package itself cannot leak in.
    pdk.set_magic_drcmargin(pdk_margin)
    proj.set_pdk(pdk)
    skywater130_demo(proj)
    proj.set_flow(DRCFlow(tool="magic"))
    return proj


def _drc_report(proj):
    with open(proj.find_result("drc", step="drc", directory="reports")) as f:
        return f.read().splitlines()


@pytest.mark.eda
@pytest.mark.quick
@pytest.mark.timeout(300)
def test_version(asic_gcd):
    flow = Flowgraph("testflow")
    flow.node("version", drc.DRCTask())
    asic_gcd.set_flow(flow)

    node = SchedulerNode(asic_gcd, "version", "0")
    with node.runtime():
        assert node.setup() is True
        assert node.task.check_exe_version(node.task.get_exe_version()) is True


@pytest.mark.eda
@pytest.mark.quick
@pytest.mark.timeout(300)
def test_extspice_version(asic_gcd):
    flow = Flowgraph("testflow")
    flow.node("version", extspice.ExtractTask())
    asic_gcd.set_flow(flow)

    node = SchedulerNode(asic_gcd, "version", "0")
    with node.runtime():
        assert node.setup() is True
        assert node.task.check_exe_version(node.task.get_exe_version()) is True


def test_magic_pdk_set_drcmargin():
    pdk = MagicPDK()
    assert pdk.get("tool", "magic", "drc_margin") is None
    pdk.set_magic_drcmargin(19.66)
    assert pdk.get("tool", "magic", "drc_margin") == 19.66


def test_drc_parameter_drcmargin():
    task = drc.DRCTask()
    assert task.get("var", "drc_margin") is None
    task.set_magic_drcmargin(10)
    assert task.get("var", "drc_margin") == 10
    task.set_magic_drcmargin(0.5, step='drc', index='1')
    assert task.get("var", "drc_margin", step='drc', index='1') == 0.5
    assert task.get("var", "drc_margin") == 10


@pytest.mark.parametrize("pdk_margin,task_margin,margin", [
    (None, None, None),
    (20, None, 20),
    (20, 0, 0),
    (None, 5, 5)])
def test_drc_setup_drcmargin(datadir, pdk_margin, task_margin, margin):
    proj = _edge_violation_project(datadir, pdk_margin=pdk_margin)
    if task_margin is not None:
        drc.DRCTask.find_task(proj).set_magic_drcmargin(task_margin)

    node = SchedulerNode(proj, "drc", "0")
    with node.runtime():
        node.setup()
        assert node.task.get("var", "drc_margin") == margin
        required = node.task.get("require")
        assert ("tool,magic,task,drc,var,drc_margin" in required) is (margin is not None)
        assert ("library,skywater130,tool,magic,drc_margin" in required) is \
            (pdk_margin is not None and task_margin is None)


def test_drc_setup_drcmargin_pdk_without_magic(datadir):
    design = Design("edge_violation")
    with design.active_fileset("layout"):
        design.set_topmodule("edge_violation")
        design.add_file(os.path.join(datadir, "magic_edge_violation.gds"))

    proj = ASIC(design)
    proj.add_fileset("layout")
    proj.set_pdk(PDK("nomagic"))
    proj.set_flow(DRCFlow(tool="magic"))

    node = SchedulerNode(proj, "drc", "0")
    with node.runtime():
        node.setup()
        assert node.task.get("var", "drc_margin") is None


@pytest.mark.eda
@pytest.mark.quick
@pytest.mark.timeout(300)
@pytest.mark.parametrize("pdk_margin,drcs,coords", [
    (None, 0, None),
    (0.02, 1, " 6.100 0.000 6.120 5.000"),
    (20, 1, " 6.100 0.000 6.140 5.000")])
def test_drc_reports_error_outside_cell_bbox(datadir, pdk_margin, drcs, coords):
    # Without a margin only the cell's bounding box is queried and the error is
    # missed; a margin below the overhang reports it clipped to the grown box.
    proj = _edge_violation_project(datadir, pdk_margin=pdk_margin)

    assert proj.run()
    assert proj.history("job0").get('metric', 'drcs', step='drc', index='0') == drcs

    if coords:
        assert coords in _drc_report(proj)
