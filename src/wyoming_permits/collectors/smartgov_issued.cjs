"use strict";

const { chromium } = require("playwright");
const { existsSync } = require("node:fs");

const SEARCH = "/ApplicationPublic/ApplicationSearchAdvanced";
const DETAIL = "/PermittingPublic/PermitLandingPagePublic/Index/";
const SMARTGOV_DOCUMENT_ORIGIN = "https://paladin-sg-prod-blobs.s3.amazonaws.com";
const PRESETS = new Set(["Prior Month", "Last 7 Days", "Last 30 Days", "Last 90 Days"]);
const ISSUERS = {
  town: {
    base: "https://twn-jackson-wy.smartgovcommunity.com",
    title: "Town of Jackson, WY Public Portal",
    permitTypes: [
      "B-Residential New Construction",
      "B-Residential new construction under 3001 sf",
      "B-Commercial New Construction",
    ],
  },
  laramie: {
    base: "https://co-laramie-wy.smartgovcommunity.com",
    title: "Laramie County, WY Public Portal",
    permitTypes: ["Residential New Single Family Permit", "Commercial New Construction"],
  },
  county: {
    base: "https://co-teton-wy.smartgovcommunity.com",
    title: "Teton County, WY Public Portal",
    permitTypes: ["Residential New Construction (Includes Remodel and Addition)"],
  },
};

function civilDate(value) {
  const match = value?.trim().match(/^(\d{1,2})\/(\d{1,2})\/(20\d{2})$/);
  if (!match) throw new Error("SmartGov did not provide a supported civil date");
  const [, month, day, year] = match;
  const iso = [year, month.padStart(2, "0"), day.padStart(2, "0")].join("-");
  if (new Date(iso).toISOString().slice(0, 10) !== iso) {
    throw new Error("SmartGov returned an invalid calendar date");
  }
  return iso;
}

function issueWindow(text) {
  const parts = text?.split(/\s+to\s+/i) || [];
  if (parts.length !== 2) throw new Error("The SmartGov issue-date filter was not applied");
  const [start, end] = parts.map(civilDate);
  if (start > end) throw new Error("The SmartGov issue-date filter has invalid bounds");
  return { start, end };
}

async function resultHeader(page) {
  const header = (await page.locator("#search-results").innerText()).split("\n")[0].trim();
  if (/^No results found$/i.test(header)) return { page: 1, count: 0 };
  const match = header.match(/^(?:Page (\d+) of )?([\d,]+) results?$/i);
  if (!match) throw new Error("SmartGov results did not report a total");
  const count = Number(match[2].replaceAll(",", ""));
  if (count > 600) throw new Error("SmartGov returned too many permits for the bounded search");
  return { page: Number(match[1] || 1), count };
}

async function resultCards(page) {
  return page.locator(".search-result-item").evaluateAll(cards => cards.map(card => {
    const link = card.querySelector(".search-result-title a");
    if (!link) throw new Error("SmartGov result is missing its permit link");
    const guid = link.getAttribute("onclick")?.match(/Detail\/([a-f0-9-]{36})/i)?.[1];
    const number = link.textContent.trim();
    const issue = card.innerText.match(/(?:^|\n)Issued,\s*(\d{1,2}\/\d{1,2}\/20\d{2})(?:\s|$)/i)?.[1];
    if (!guid || !number) throw new Error("SmartGov result is missing its official identity");
    return { guid, number, listIssue: issue || null };
  }));
}

async function searchCases(page, issuer, permitType, preset) {
  await page.goto(issuer.base + SEARCH, { waitUntil: "networkidle" });
  if (await page.title() !== issuer.title) throw new Error("Unexpected SmartGov issuer");
  if (permitType) await page.locator('select[name="CaseType.Description"]').selectOption(permitType);
  await page.locator('input[id="IssuedOn.Display"]').click();
  await page.getByText(preset, { exact: true }).click();
  const window = issueWindow(await page.locator("#IssuedOn").inputValue());
  const [response] = await Promise.all([
    page.waitForResponse(r => r.request().method() === "POST" && new URL(r.url()).pathname === SEARCH + "/Search"),
    page.locator("#Search").click(),
  ]);
  if (!response.ok()) throw new Error("SmartGov rejected the public issue-date search");
  await page.waitForLoadState("networkidle");
  const first = await resultHeader(page);
  const rows = await resultCards(page);
  for (let index = 1; rows.length < first.count; index++) {
    const next = page.locator('a[onclick*="gotoPage(' + index + ')"]').first();
    if (!await next.count()) throw new Error("SmartGov did not expose the next results page");
    const [step] = await Promise.all([
      page.waitForResponse(r => r.request().method() === "POST" && new URL(r.url()).pathname === SEARCH + "/SearchPage"),
      next.click(),
    ]);
    if (!step.ok()) throw new Error("SmartGov rejected a results page request");
    await page.waitForFunction(
      number => document.querySelector("#search-results")?.innerText.trim().startsWith("Page " + number + " of "),
      index + 1,
    );
    const pageInfo = await resultHeader(page);
    const nextRows = await resultCards(page);
    if (pageInfo.count !== first.count || pageInfo.page !== index + 1 || !nextRows.length) {
      throw new Error("SmartGov pagination did not preserve the bounded result set");
    }
    rows.push(...nextRows);
  }
  if (rows.length !== first.count || new Set(rows.map(row => row.guid)).size !== first.count) {
    throw new Error("SmartGov permit identities did not reconcile to the results count");
  }
  return { rows, count: first.count, ...window };
}

async function readDetail(page, issuer, permitType, row, window) {
  const url = issuer.base + DETAIL + row.guid;
  const laramie = issuer === ISSUERS.laramie;
  const response = await page.goto(url, {
    waitUntil: issuer === ISSUERS.county || laramie ? "domcontentloaded" : "networkidle",
  });
  if (!response?.ok() || await page.title() !== issuer.title) {
    throw new Error("SmartGov permit detail is unavailable for " + row.number);
  }
  if (laramie) {
    await page.locator("td").filter({ hasText: /^Record Number$/ }).first().waitFor({ state: "attached", timeout: 15000 });
  }
  const data = await page.locator("table tr").evaluateAll((rows, selectedType) => {
    const text = cell => (cell?.innerText || "").replace(/\s+/g, " ").trim();
    const fields = {};
    for (const row of rows) {
      if (!row.cells.length) continue;
      const label = text(row.cells[0]);
      if (["Record Number", "Issued", "Project Name", "Description", "Description of Work"].includes(label) &&
          row.cells.length === 2 && !(label in fields)) {
        fields[label] = text(row.cells[1]);
      }
      if (label === "Location" && !fields.address) {
        const first = text(row.nextElementSibling?.cells[0]);
        const second = text(row.nextElementSibling?.nextElementSibling?.cells[0]);
        fields.address = [first, second].filter(Boolean).join(", ");
      }
      if (label === "Contractor" && !fields.contractor) {
        const table = row.closest("table.contacts-table");
        const entries = Array.from(table?.tBodies || []).flatMap(body => Array.from(body.rows));
        const names = entries.map(item => text(item.cells[0]).replace(/\s*\(view notes\)$/i, ""));
        fields.contractor = Array.from(new Set(names.filter(name => name && name !== "*"))).join(" / ");
      }
      if (label === selectedType) fields.typeVerified = true;
    }
    return fields;
  }, permitType);
  const identity = data["Record Number"] || "";
  const typeVerified = data.typeVerified || await page.getByText(permitType, { exact: true }).count();
  if (!identity.toUpperCase().startsWith(row.number.toUpperCase()) || !typeVerified) {
    throw new Error("SmartGov permit identity or case type changed for " + row.number);
  }
  const issue = data.Issued ? civilDate(data.Issued) : null;
  const issueVerified = issue && issue >= window.start && issue <= window.end &&
    (!row.listIssue || civilDate(row.listIssue) === issue);
  if (!issueVerified && issuer === ISSUERS.county) {
    return { number: row.number, permitType, sourceUrl: url, issueUnverified: true };
  }
  if (!issueVerified) {
    throw new Error("SmartGov did not reconcile the issue date for " + row.number);
  }
  const countyEvidence = issuer === ISSUERS.county
    ? await countyPermitEvidence(page, issuer, row.number)
    : {};
  return {
    number: row.number,
    issue,
    permitType,
    sourceUrl: url,
    status: identity.slice(row.number.length).trim() || null,
    listIssue: row.listIssue ? civilDate(row.listIssue) : null,
    address: data.address || null,
    contractor: data.contractor || null,
    project: data["Project Name"] || null,
    description: data.Description || data["Description of Work"] || null,
    ...countyEvidence,
  };
}

async function countyPermitEvidence(page, issuer, number) {
  const notes = page.locator("#section_NotesSection");
  if (!await notes.count()) return {};
  await notes.click();
  const link = notes.locator("..").locator('a[href^="/Blob/"]').getByText(number + ".pdf", { exact: true });
  const count = await link.count();
  if (!count) return {};
  if (count !== 1) throw new Error("Ambiguous official SmartGov permit PDF for " + number);
  const pdfUrl = new URL(await link.getAttribute("href"), issuer.base);
  if (pdfUrl.origin !== issuer.base || !/^\/Blob\/[a-f0-9-]{36}$/i.test(pdfUrl.pathname)) {
    throw new Error("Unexpected official SmartGov permit PDF link for " + number);
  }
  let response = await page.request.get(pdfUrl.href, { maxRedirects: 0 });
  if (response.status() === 302) {
    const destination = new URL(response.headers().location, pdfUrl);
    if (destination.origin !== SMARTGOV_DOCUMENT_ORIGIN) {
      throw new Error("Unexpected official SmartGov document storage for " + number);
    }
    try {
      response = await page.request.get(destination.href, { maxRedirects: 0 });
    } catch {
      throw new Error("Official SmartGov permit PDF download failed for " + number);
    }
  }
  if (!response.ok()) {
    throw new Error("Official SmartGov permit PDF unavailable for " + number);
  }
  const pdf = await response.body();
  if (pdf.length > 2_000_000 || pdf.subarray(0, 5).toString() !== "%PDF-") {
    throw new Error("Unexpected official SmartGov permit document for " + number);
  }
  const structures = page.locator("#section_StructuresSection");
  let structureDescriptions = [];
  if (await structures.count()) {
    await structures.click();
    structureDescriptions = await structures.locator("..").locator("table tbody tr td:first-child").allTextContents();
  }
  return { pdfUrl: pdfUrl.href, pdfBase64: pdf.toString("base64"), structureDescriptions };
}

function chromePath() {
  const options = [
    process.env.CHROME_EXECUTABLE,
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
  ];
  const path = options.find(candidate => candidate && existsSync(candidate));
  if (!path) throw new Error("System Chromium or CHROME_EXECUTABLE is required");
  return path;
}

async function collect(name, preset) {
  const issuer = ISSUERS[name];
  if (!issuer || !PRESETS.has(preset)) throw new Error("Unknown SmartGov issuer or issue-date preset");
  const browser = await chromium.launch({ executablePath: chromePath(), headless: true });
  try {
    const context = await browser.newContext({ timezoneId: "America/Denver" });
    const resultsPage = await context.newPage();
    const detailsPage = await context.newPage();
    const permits = new Map();
    const scopes = [];
    for (const type of issuer.permitTypes) {
      const result = await searchCases(resultsPage, issuer, type, preset);
      const prior = scopes[0];
      if (prior && (result.start !== prior.start || result.end !== prior.end)) {
        throw new Error("The SmartGov date window changed during collection");
      }
      scopes.push({ type, start: result.start, end: result.end, count: result.count });
      for (const row of result.rows) {
        const record = await readDetail(detailsPage, issuer, type, row, result);
        if (permits.has(record.number)) throw new Error("Duplicate SmartGov permit number: " + record.number);
        permits.set(record.number, record);
      }
    }
    return { scopes, permits: Array.from(permits.values()) };
  } finally {
    await browser.close();
  }
}

module.exports = { ISSUERS, chromePath, civilDate, issueWindow, resultHeader, searchCases, collect };

if (require.main === module) {
  collect(process.argv[2], process.argv[3] || "Last 30 Days")
    .then(data => process.stdout.write(JSON.stringify(data) + "\n"))
    .catch(error => { console.error(error.message); process.exitCode = 1; });
}
