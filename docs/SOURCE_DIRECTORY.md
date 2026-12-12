# Wyoming Permit / Prospecting Source Directory

This is the rep-facing source directory. Use permit sources to confirm that construction is actually moving; use planning/development sources to identify projects earlier in the sales cycle.

| Market | Direct source | Type / rep use |
|---|---|---|
| **Gillette** | https://gisportal.gillettewy.gov/arcgisserver/rest/services/PLDevelopmentSummaryResidentialEnerGovMS/MapServer/0 | Official City GIS layer. Collects issued detached single-family homes in the last 90 days. |
| **Gillette commercial** | https://gisportal.gillettewy.gov/arcgisserver/rest/services/PLDevelopmentSummaryCommercialEnerGovMS/MapServer/0 | Official City GIS layer. Collects issued new principal commercial buildings in the last 90 days. Site work and partial scopes are excluded. |
| **Cheyenne** | https://www.cheyennecity.org/Your-Government/Departments/Compliance-Department/Building-Permitting-Licensing | City Building Safety page links to OpenGov. Public search can be used to research building permit records by address. |
| **Cheyenne OpenGov** | https://cheyennewy.viewpointcloud.com/ | Public permit / planning portal. Useful for known-address or project research and early planning applications. |
| **Laramie County — monthly permit reports** | https://www.laramiecountywy.gov/County-Government/County-Departments/Planning-Development | Official monthly Building Permits Issued with Valuations reports. Automated collection is paused while direct access is denied. |
| **Laramie County — SmartGov** | https://co-laramie-wy.smartgovcommunity.com/Public/Home | Manual permit research. Automated collection is paused under the publisher's crawler policy. |
| **City of Laramie** | https://www.cityoflaramie.org/211/Building-Department-Code-Administration | Building department links to Civic Access for permit searches. |
| **City of Laramie — reports** | https://www.cityoflaramie.org/1161/Building-Department-Reports | Monthly building snapshots and annual permit reports. Good market pulse. |
| **City of Laramie — planning** | https://cityoflaramie.org/223/Application-Information-Fees-Submittal-S | Current planning projects plus Civic Access. Use this before building permits to catch projects earlier. |
| **City of Casper** | https://eg.casperwy.gov/EnerGov_Prod/SelfService#/search | Public EnerGov issue-date search for City-issued new homes and principal commercial buildings. Coverage is a 30-day window requiring a verified issue date and issued status. Natrona County is a separate issuer. |
| **Town of Jackson** | https://twn-jackson-wy.smartgovcommunity.com/Public/Home | Manual lookup with retained Town-issued new building records. Automated SmartGov collection is paused. |
| **Teton County / Jackson Hole** | https://co-teton-wy.smartgovcommunity.com/ApplicationPublic/ApplicationSearchAdvanced | Manual lookup with retained County-issued principal single-family dwelling records. Automated SmartGov collection is paused. |
| **Teton County records** | https://www.tetoncountywy.gov/1199/Planning-Building-Records | Official instructions for finding building and planning records via SmartGov and GIS. |
| **Teton County activity archive** | https://www.tetoncountywy.gov/Archive.aspx?AMID=55 | Building Permit Activity reports archive. Useful for historical / trend work; verify recency before prospecting. |
| **Teton County planning** | https://www.tetoncountywy.gov/559/Planning | Current projects and planning application materials; one of the best early-project sources in the state. |
| **Sheridan** | https://www.sheridanwy.gov/government/building | Permit & Licensing Portal and building information. |
| **Sheridan planning** | https://www.sheridanwy.gov/government/planning/development_process_information | OpenGov planning applications and development process information. |
| **Campbell County** | https://www.campbellcountywy.gov/284/Public-Works | County Building, Planning & Zoning information for territory outside Gillette. |
| **Green River** | https://www.grwyo.org/Archive.aspx?AMID=35 | City monthly issued reports. Collects explicit new detached single-family homes from the latest three completed editions. Includes permit-level issue date, jobsite and the City's Contractor field where provided. |

## Recommended rep routine

### Southeast Wyoming
Cheyenne → Laramie County → City of Laramie

### Northeast Wyoming
Gillette → Campbell County → Sheridan

### Central Wyoming
Casper / Natrona market

### High-value resort / custom market
Teton County / Jackson Hole

Capture:

`project → permit → address → owner/developer → builder/GC → units → valuation → issue date → source link`

Treat multiple permits by one builder in one development as one account opportunity, not unrelated leads.

## Teton County, WY — public application preview (not a production feed)

The [County archive](https://www.tetoncountywy.gov/Archive.aspx?AMID=55) labels its
monthly activity PDFs **Date Submitted**, not **Date Issued**. The reports have
an owner column and do not identify a contractor. Neither owner nor address /
free-text description is included in this pilot. This is not Town of Jackson
coverage. The [Town permit portal](https://twn-jackson-wy.smartgovcommunity.com/Public/Home)
requests registration for permit activity; no automated collection from it was
attempted. The Town's [official planning register](https://jacksonwy.gov/m/newsflash/Home/Detail/1249)
is a separate source for entitlement-stage qualification, not an issued feed.

This opt-in CLI prints JSON and does not join the existing collector registry,
write any history/artifact, classify applications as permits or deploy anything:

```sh
PYTHONPATH=src python -m wyoming_permits.teton_application_preview --months 2 --summary
```

If live access fails, the command fails closed. For independently downloaded,
official public archive files, supply `--index-file` and `--report-dir` with PDF
names based on the archive item's numeric ADID (e.g. `782.pdf`). The command
does not reclassify issuance or treat offline success as live source success.

Validation on November 26, 2026: the official HTML and selected PDFs were
downloaded using curl. Requests-based live CLI received 404 at the index in
this environment; unattended live collection is **not validated**. The same
CLI in explicit offline mode parsed 11 unique August (ADID 782) and 36 unique
July (ADID 781) applications: 47 unique IDs, newest submission August 31
(87 days old; stale), no contractor column and no counts of issued permits.
No raw source PDFs, private records, or generated output are committed.

### Issued-source boundary (Town and County)

- The [Town of Jackson Building Reports](https://www.jacksonwy.gov/195/Reports)
  page lists official historical issued records for
  [2023](https://www.jacksonwy.gov/DocumentCenter/View/7888) and
  [2024](https://www.jacksonwy.gov/DocumentCenter/View/7969), with an explicit
  Date Issued field. As checked November 26, 2026, it did not list a 2025 or
  2026 report. An independent PDF text check found 357 and 111 distinct
  building permit IDs respectively, latest December 29, 2023 and
  December 26, 2024, with no contractor field. Appropriate for historical
  reference only; not ingested by this preview or the issued feed.
- [Teton County Planning & Building Records](https://www.tetoncountywy.gov/1199/Planning-Building-Records)
  documents case-specific searches via its SmartGov and property GIS links,
  and warns that online records may be incomplete. Use government-supplied
  permit documentation with an explicit issued date/status for case
  verification only; neither the property lookup nor the activity archive
  is a verified public current issued feed. Never infer issuance from an
  application, inspection or owner field.

The exact-branch preview checks execute unit tests and the CLI help entrypoint
only. They do not pull any permits, write artifacts, or deploy. The existing
production workflow remains unchanged.
