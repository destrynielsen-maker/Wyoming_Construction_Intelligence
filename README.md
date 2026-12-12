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


Automated monthly report collection is paused while direct access is denied. The supplemental SmartGov search is also paused under the publisher's crawler policy. Previously verified permits retain their IDs, issue dates and valuations. County issuance is separate from the City of Cheyenne and the City of Laramie. [County reports](https://www.laramiecountywy.gov/County-Government/County-Departments/Planning-Development) · [SmartGov publisher policy](https://co-laramie-wy.smartgovcommunity.com/robots.txt)

### Town of Jackson

Automated Town collection is paused because the publisher excludes the SmartGov search and detail paths. Verified history remains available. The Town's accepted coverage includes exact commercial-new and residential-new building case types and separate official issue dates. [Town guest search](https://twn-jackson-wy.smartgovcommunity.com/ApplicationPublic/ApplicationSearchAdvanced) · [Publisher policy](https://twn-jackson-wy.smartgovcommunity.com/robots.txt)

Town residential-new records are eligible for the general new-construction feed. Their category remains residential when the public evidence does not identify a single-family or multifamily subtype.

The November 2026 acceptance run reconciled 52 Town results across all permit types. Three were in the scoped new-building cases. The two known report controls match their public permit detail dates. [B23-0244 issued Nov. 2](https://twn-jackson-wy.smartgovcommunity.com/PermittingPublic/PermitLandingPagePublic/Index/62b9a1ee-1af0-4da1-90c0-b013013f4ed3) · [B26-0204 issued Nov. 17](https://twn-jackson-wy.smartgovcommunity.com/PermittingPublic/PermitLandingPagePublic/Index/0dd5aa3e-5844-4e0c-93b9-b48600fc0402)

### Teton County

Automated County collection is paused because the publisher excludes the SmartGov search and detail paths. The retained scope covers new principal single-family dwellings with a reconciled original issue date and scope evidence from a County permit document. The County and Town remain separate issuers in the dashboard and exports. [County guest search](https://co-teton-wy.smartgovcommunity.com/ApplicationPublic/ApplicationSearchAdvanced) · [Publisher policy](https://co-teton-wy.smartgovcommunity.com/robots.txt) · [BDR2026-0116 issued Nov. 24](https://co-teton-wy.smartgovcommunity.com/PermittingPublic/PermitLandingPagePublic/Index/6563bda3-4556-4f05-ad16-b49300c98112)

### City of Gillette

The [City’s Residential New Buildings EnerGov layer](https://gisportal.gillettewy.gov/arcgisserver/rest/services/PLDevelopmentSummaryResidentialEnerGovMS/MapServer/0) identifies permits with separate work class, status and issue date. The collector uses the City’s exact `New Single Family Detached` class and `Issued` status, reconciles source object identifiers, and reads `ISSUEDATE` in Mountain civil time. Coverage is limited to the latest 90 days of verified detached-home issuances within the City’s source. [Nov. 20 control](https://gisportal.gillettewy.gov/arcgisserver/rest/services/PLDevelopmentSummaryResidentialEnerGovMS/MapServer/0/query?where=PMPERMIT_NUMBER%3D%27BPR2026-0178%27&outFields=%2A&returnGeometry=false&f=pjson) · [Nov. 23 control](https://gisportal.gillettewy.gov/arcgisserver/rest/services/PLDevelopmentSummaryResidentialEnerGovMS/MapServer/0/query?where=PMPERMIT_NUMBER%3D%27BPR2026-0185%27&outFields=%2A&returnGeometry=false&f=pjson)

The separate commercial layer uses the same official issue-date window and stable City permit IDs. Scope requires the `BI Building Commercial`, `New Building`, and `Issued` classes plus explicit new principal-building work. The commercial health row identifies the latest issue date observed and the subset qualifying today. Records keep Gillette as the issuing authority. The City’s source does not establish contractor or purchasing roles. [Commercial layer](https://gisportal.gillettewy.gov/arcgisserver/rest/services/PLDevelopmentSummaryCommercialEnerGovMS/MapServer/0) · [Commercial control BPC2026-0133](https://gisportal.gillettewy.gov/arcgisserver/rest/services/PLDevelopmentSummaryCommercialEnerGovMS/MapServer/0/query?where=PMPERMIT_NUMBER%3D%27BPC2026-0133%27&outFields=PMPERMIT_NUMBER,ISSUEDATE,ADDRESS,DESCRIPTION&returnGeometry=false&f=pjson)

### City of Green River

The City's monthly issued reports publish permit numbers, original issue days, site addresses and labeled Contractor fields. The collector verifies the latest three completed reports against their printed row sequence and currency totals. It covers explicit new detached single-family homes. The separate health row gives the full report period, latest permit issue in the report, and newest qualifying issue. [Official archive](https://www.grwyo.org/Archive.aspx?AMID=35) · [October issuance 2026-233](https://www.grwyo.org/ArchiveCenter/ViewFile/Item/1211#page=1)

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

## Town of Jackson development planning

The planning reader publishes a reviewed selection from the [Town Council meeting archive](https://www.jacksonwy.gov/491/Agendas-Minutes). Each row distinguishes an official Town action from an agenda entry. The Town’s planning milestones and Teton County’s issuing authority have separate records. The Town’s permit-source access hold continues.

Update `data/jackson-town-planning-intake.json` after reviewing new public meeting material. Include the Town case ID, date, evidence attachment, Council packet page, and PDF hash. The ordinary workflow republishes the dated review.
