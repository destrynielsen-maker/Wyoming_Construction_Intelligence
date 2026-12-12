window.PermitDashboardConfig = Object.freeze({
  filename: 'wyoming-construction-matching.csv',
  showConfidence: true,
  showOwner: true,
  evidence(url, permit) {
    if (url.protocol !== 'https:' || url.username || url.password || url.port) return '';
    const route = url.pathname.toLowerCase();
    if (permit.jurisdiction === 'Casper' && url.hostname === 'eg.casperwy.gov' &&
        route === '/energov_prod/selfservice' && !url.search && /^#\/permit\/[a-f0-9-]{36}$/i.test(url.hash)) return url.href;
    if (permit.jurisdiction === 'Gillette' && url.hostname === 'gisportal.gillettewy.gov' &&
        /^\/arcgisserver\/rest\/services\/pldevelopmentsummary(?:residential|commercial)energovms\/mapserver\/0\/query$/.test(route) &&
        !url.hash && url.searchParams.getAll('where').length === 1 &&
        url.searchParams.get('where') === "PMPERMIT_NUMBER = '" + permit.permit_number + "'") return url.href;
    if (permit.jurisdiction === 'Green River' && url.host === 'www.grwyo.org' &&
        url.hash === '#page=' + permit.raw?.source_pdf_page && /^#page=[1-9][0-9]*$/.test(url.hash) &&
        (/^\/archivecenter\/viewfile\/item\/[1-9][0-9]*$/.test(route) ||
          (route === '/archive.aspx' && /^\?ADID=[1-9][0-9]*$/.test(url.search)))) return url.href;
    if (permit.jurisdiction === 'Cody' && url.host === 'app06.cityworksonline.com' &&
        /^\/client_codywy\/gis\/1\/1\/rest\/services\/qe\/featureserver\/[0-9]+\/query$/.test(route) &&
        /^BLD[0-9]{4}-[0-9]+$/.test(permit.permit_number) && !url.hash &&
        url.searchParams.getAll('where').length === 1 &&
        url.searchParams.get('where') === "CaseNumber = '" + permit.permit_number + "'") return url.href;
    const smartGov = {
      'Town of Jackson': 'twn-jackson-wy.smartgovcommunity.com',
      'Teton County': 'co-teton-wy.smartgovcommunity.com',
      'Laramie County': 'co-laramie-wy.smartgovcommunity.com'
    };
    if (smartGov[permit.jurisdiction] === url.hostname && !url.search && !url.hash &&
        /^\/permittingpublic\/permitlandingpagepublic\/index\/[a-f0-9-]{36}$/.test(route)) return url.href;
    return '';
  }
});
