import re

from typing import Optional, Union

from siliconcompiler import sc_open

from siliconcompiler.tools.magic import MagicTask


class DRCTask(MagicTask):
    def __init__(self):
        super().__init__()

        self.add_parameter("drc_margin", "float<0.0..>",
                           "distance in microns to grow the cell box when collecting DRC errors, "
                           "overrides the value set by the PDK. Error areas can extend past the "
                           "cell boundary by up to the DRC halo (largest rule distance) of the "
                           "tech, so this should be at least that distance. When neither this "
                           "nor the PDK sets a value, errors are only collected inside the cell "
                           "box.",
                           unit="um")

    def set_magic_drcmargin(self, margin: float,
                            step: Optional[str] = None,
                            index: Optional[Union[int, str]] = None):
        """
        Sets the distance to grow the cell box when collecting DRC errors.

        This overrides the value set by :meth:`.MagicPDK.set_magic_drcmargin`.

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

        if self.get("var", "drc_margin") is None:
            pdk = self.project.get_library(self.project.get("asic", "pdk"))
            if pdk.valid("tool", "magic", "drc_margin") and \
                    pdk.get("tool", "magic", "drc_margin") is not None:
                self.add_required_key(pdk, "tool", "magic", "drc_margin")
                self.set("var", "drc_margin", pdk.get("tool", "magic", "drc_margin"))

        if self.get("var", "drc_margin") is not None:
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
