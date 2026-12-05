from .casper import CasperCollector
from .gillette import GilletteCollector
from .laramie_county_current import LaramieCountyCurrentCollector
from .smartgov_issued import TOWN_OF_JACKSON

COLLECTORS = [LaramieCountyCurrentCollector(), TOWN_OF_JACKSON, GilletteCollector(), CasperCollector()]
