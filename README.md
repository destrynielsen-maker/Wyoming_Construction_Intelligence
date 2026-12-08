# Wyoming Construction Intelligence

Public building-permit prospecting for Wyoming, focused on new:

- single-family construction
- multifamily / apartments / townhomes / duplexes
- commercial and industrial construction

The project follows the same operating model as Utah, Idaho, and Colorado Construction Intelligence:

- scheduled public-data collection
- persistent permit history
- new-construction classification and opportunity scoring
- source-health monitoring
- sortable/filterable browser dashboard
- builder / GC rollups
- RSS feeds
- GitHub Actions + GitHub Pages

## Initial automated source

**Laramie County — monthly Building Permits Issued with Valuations reports**

Laramie County Planning & Development publishes official monthly permit reports organized by classification and purpose. The reports provide permit number, site address, date issued, and valuation, including explicit categories such as `COMMERCIAL NEW CONSTRUCTION` and `RESIDENTIAL NEW SINGLE FAMILY`.

The collector discovers current-year monthly reports from the official county page, uses verified direct report URLs as fallback, and validates each PDF contains the expected Laramie County identity before accepting any records.


Laramie County supplements its official monthly Building Permits Issued reports with the county's public SmartGov issuance search. The rolling 90-day search verifies each permit's official issue date and is limited to new single-family and commercial building case types. Source health identifies which route failed when the other succeeds. Monthly report history keeps its existing IDs, issue dates and valuations. County issuance is separate from the City of Cheyenne and the City of Laramie.

### Town of Jackson

The Town collector uses the official signed-out SmartGov issue-date search. It selects exact commercial-new and residential-new building case types, reconciles the number of unique permit IDs across all results pages, and checks the separate Issued field on each public detail page. Finaled or closed records require the same verified issue date. This search is independent of the oversized annual-report PDF route. [Town guest search](https://twn-jackson-wy.smartgovcommunity.com/ApplicationPublic/ApplicationSearchAdvanced)

Town residential-new records are eligible for the general new-construction feed. Their category remains residential when the public evidence does not identify a single-family or multifamily subtype.

The November 2026 acceptance run reconciled 52 Town results across all permit types. Three were in the scoped new-building cases. The two known report controls match their public permit detail dates. [B23-0244 issued Nov. 2](https://twn-jackson-wy.smartgovcommunity.com/PermittingPublic/PermitLandingPagePublic/Index/62b9a1ee-1af0-4da1-90c0-b013013f4ed3) · [B26-0204 issued Nov. 17](https://twn-jackson-wy.smartgovcommunity.com/PermittingPublic/PermitLandingPagePublic/Index/0dd5aa3e-5844-4e0c-93b9-b48600fc0402)

Run the read-only guest check with Playwright 1.62.1 and system Chrome available.

```sh
node src/wyoming_permits/collectors/smartgov_issued.cjs town "Prior Month"
```

### Teton County

The county collector covers new principal single-family dwellings issued in the 90-day public SmartGov window. It checks every candidate in the county's mixed residential case type and requires both a reconciled issue date and positive scope evidence from the official permit PDF in Notes. A generic new-residential description also requires a public Structures entry identifying a new principal dwelling. Candidates without a reconciled issue date or sufficient scope evidence are counted in source health. County commercial and multifamily issuance remain outside this collector. [County guest search](https://co-teton-wy.smartgovcommunity.com/ApplicationPublic/ApplicationSearchAdvanced) · [BDR2026-0116 issued Nov. 24](https://co-teton-wy.smartgovcommunity.com/PermittingPublic/PermitLandingPagePublic/Index/6563bda3-4556-4f05-ad16-b49300c98112)

### City of Gillette

The [City’s Residential New Buildings EnerGov layer](https://gisportal.gillettewy.gov/arcgisserver/rest/services/PLDevelopmentSummaryResidentialEnerGovMS/MapServer/0) identifies permits with separate work class, status and issue date. The collector uses the City’s exact `New Single Family Detached` class and `Issued` status, reconciles source object identifiers, and reads `ISSUEDATE` in Mountain civil time. Coverage is limited to the latest 90 days of verified detached-home issuances within the City’s source. [Nov. 20 control](https://gisportal.gillettewy.gov/arcgisserver/rest/services/PLDevelopmentSummaryResidentialEnerGovMS/MapServer/0/query?where=PMPERMIT_NUMBER%3D%27BPR2026-0178%27&outFields=%2A&returnGeometry=false&f=pjson) · [Nov. 23 control](https://gisportal.gillettewy.gov/arcgisserver/rest/services/PLDevelopmentSummaryResidentialEnerGovMS/MapServer/0/query?where=PMPERMIT_NUMBER%3D%27BPR2026-0185%27&outFields=%2A&returnGeometry=false&f=pjson)

## Run locally

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
PYTHONPATH=src python -m unittest discover -s tests -v
PYTHONPATH=src python -m wyoming_permits.main
python -m http.server 8000 -d public
```

## GitHub Pages

Set **Settings → Pages → Source → GitHub Actions**.

The workflow runs every six hours, manually, and automatically after code changes reach `main`.
