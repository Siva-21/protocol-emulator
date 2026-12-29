"""
LibreLane step Project.ExtendPowerStripes: runs odb_stripes.py after
OpenROAD.GeneratePDN to connect the SRAM macro's Metal4 power columns at its
edges (see odb_stripes.py). Keep this file wherever your current plugin is
loaded from; the step id is unchanged.
"""

import os
from typing import List

from librelane.config import Variable
from librelane.steps import OdbpyStep, Step


@Step.factory.register()
class ExtendPowerStripes(OdbpyStep):
    id = "Project.ExtendPowerStripes"
    name = "Connect SRAM power columns at the macro edges"

    config_vars = [
        Variable("SRAM_PDN_GAP", float,
                 "Distance from a macro edge to the jog or bar.", default=2.0, units="µm"),
        Variable("SRAM_PDN_WIDTH", float,
                 "Width of the jogs and the bottom VPWR bar.", default=2.1, units="µm"),
        Variable("SRAM_PDN_SPACING", float,
                 "Clearance from shapes of the other supply net.", default=1.0, units="µm"),
    ]

    def get_script_path(self) -> str:
        return os.path.join(os.path.dirname(os.path.abspath(__file__)), "odb_stripes.py")

    def get_command(self) -> List[str]:
        return super().get_command() + [
            "--power-net", "VPWR",
            "--ground-net", "VGND",
            "--gap", str(self.config["SRAM_PDN_GAP"]),
            "--width", str(self.config["SRAM_PDN_WIDTH"]),
            "--spacing", str(self.config["SRAM_PDN_SPACING"]),
        ]
