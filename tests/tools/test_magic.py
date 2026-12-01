import pytest

from siliconcompiler import Flowgraph
from siliconcompiler.scheduler import SchedulerNode
from siliconcompiler.tools.magic import MagicPDK, drc, extspice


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
