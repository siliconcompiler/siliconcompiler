import re

from typing import Optional, Union

from siliconcompiler import sc_open

from siliconcompiler.tools.magic import MagicTask


class DRCTask(MagicTask):
    def __init__(self):
        super().__init__()

        self.add_parameter("drc_margin", "float<0.0..>",
                           "distance in microns past the cell bounding box in which DRC errors "
                           "are reported. Error areas can extend past the cell boundary by up to "
                           "the largest rule distance of the DRC style (the DRC halo in Magic), "
                           "so this must be at least that distance.",
                           defvalue=100, unit="um")

    def set_magic_drcmargin(self, margin: float,
                            step: Optional[str] = None,
                            index: Optional[Union[int, str]] = None):
        """
        Sets the distance past the cell bounding box in which DRC errors are reported.

        Args:
            margin (float): The distance in microns.
            step (str, optional): The specific step to apply this configuration to.
            index (str, optional): The specific index to apply this configuration to.
        """
        self.set("var", "drc_margin", margin, step=step, index=index)

    def task(self):
        return "drc"

    def setup(self):
        super().setup()

        self.add_output_file(ext="drc.mag")

        self.add_required_key("var", "drc_margin")

    def post_process(self):
        report_path = f'reports/{self.design_topmodule}.drc'
        drcs = 0
        with sc_open(report_path) as f:
            for line in f:
                errors = re.search(r'^\[INFO\]: COUNT: (\d+)', line)

                if errors:
                    drcs = errors.group(1)
        self.record_metric('drcs', drcs, report_path)
