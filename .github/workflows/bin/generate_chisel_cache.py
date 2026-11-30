"""Fills [option,cachedir]/tools/chisel with what sbt fetches for a Chisel build.

Runs the chisel test's design through the chisel task itself, so coursier
fetches exactly what the test jobs will ask for.
"""
import os
import sys
from pathlib import Path

from siliconcompiler import Design, Flowgraph, Project
from siliconcompiler.tools.chisel import convert


if __name__ == "__main__":
    design = Design("gcd")
    design.set_dataroot("root", Path(os.getcwd()) / "tests" / "tools" / "data")
    design.set_topmodule("GCD", fileset="rtl")
    design.add_file("GCD.scala", dataroot="root", fileset="rtl")

    proj = Project(design)
    proj.add_fileset("rtl")
    proj.option.set_cachedir(Path(os.getcwd()) / '.sc' / 'cache')

    flow = Flowgraph("chisel")
    flow.node("convert", convert.ConvertTask())
    proj.set_flow(flow)

    sys.exit(0 if proj.run() else 1)
