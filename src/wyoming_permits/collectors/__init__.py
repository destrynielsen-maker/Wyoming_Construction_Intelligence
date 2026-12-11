from .casper import CasperCollector
from .cody import CodyCollector
from .gillette import GilletteCollector, GilletteCommercialCollector
from .green_river import GreenRiverCollector
from .laramie_county_current import LaramieCountyCurrentCollector
from .smartgov_issued import TETON_COUNTY_WY, TOWN_OF_JACKSON

COLLECTORS = [
    LaramieCountyCurrentCollector(monthly_access_hold=True),
    TOWN_OF_JACKSON, TETON_COUNTY_WY, GilletteCollector(), GilletteCommercialCollector(), CasperCollector(), CodyCollector(),
    GreenRiverCollector(),
]
