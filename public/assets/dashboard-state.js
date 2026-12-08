window.PermitDashboardConfig = Object.freeze({
  filename: 'wyoming-construction-matching.csv',
  showConfidence: true,
  showOwner: true,
  evidence(url) {
    const route = url.pathname.toLowerCase();
    if (url.hostname === 'eg.casperwy.gov' && url.hash.startsWith('#/permit/')) return url.href;
    if (url.hostname === 'gisportal.gillettewy.gov' && route.endsWith('/query') &&
        url.searchParams.has('where')) return url.href;
    if (url.protocol === 'https:' && url.host === 'app06.cityworksonline.com' &&
        /^\/client_codywy\/gis\/1\/1\/rest\/services\/qe\/featureserver\/[0-9]+\/query$/.test(route) &&
        /^CaseNumber = 'BLD[0-9]{4}-[0-9]+'$/.test(url.searchParams.get('where') || '')) return url.href;
    if (url.hostname === 'twn-jackson-wy.smartgovcommunity.com' &&
        route.startsWith('/permittingpublic/permitlandingpagepublic/index/')) return url.href;
    if (url.hostname === 'co-teton-wy.smartgovcommunity.com' && url.protocol === 'https:' &&
        route.startsWith('/permittingpublic/permitlandingpagepublic/index/')) return url.href;
    if (url.hostname === 'co-laramie-wy.smartgovcommunity.com' && url.protocol === 'https:' &&
        /^\/permittingpublic\/permitlandingpagepublic\/index\/[a-f0-9-]{36}$/.test(route)) return url.href;
    return '';
  }
});
