// Globe seed data. Curated by hand from public filings and news; NOT live. Market caps are rounded approximations in $B
// (log-scaled on screen, so small errors do not change what you see). HQ = city of the principal executive office.
// Relations: 'c' = competitors (undirected), 's' = [supplier, customer] (supplier sells to customer). Verify before relying on any single link.
import { W_CITIES, W_SECTORS, W_ROWS } from './globe-world.js';
export const AS_OF = 'seed, Dec 2026';
export const LAND = { w: 180, h: 90, b64: 'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAf4AP/AAAAAAAAAAAAAAAAAAAAAAAAX/z///+AAAAAAAABAAAAAAAAAAAAAYd8P///wAA+AAAAAA8AAAAAAAAAAAwAnw////4AAIAAAAAAGAAAAAAAAAAADivwAf//wAAAAADAAf/wAHYAAAAAADoi3sAP//gAAAAAMAD///sAAAAgBgACfwz/AD/+gAAAwAEHf///+/8gBAP/7/nJdjwD/+AAAH/AA7f///////f4P//////h8H/gAAAf/6//f////////Mf/////9H4D8AeAA+ev///////////AP/////4A0B4AAAD5/////////////Af3////gHgA4AAAH5///////////LwAHgH///gHkAAAAAH4/////////+CIAABAB///4D+AAAAGCx/////////4A8AAIAAf///n/gAAAOCD/////////wA4AAAAAf///n/wAAAbP///////////AgAAAAAP/////wAAADf//////////9AAAAAAAF////0YAAAB///////////9AAAAAAAD////8EAAAB///////////5AAAAAAAD////2AAAAB/f5fP//////wAAAAAAAD////gAAAAfxnwPP//////jAAAAAAAD////AAAAAPCb3/n/////+CAAAAAAAD///8AAAAAfALf/n////+ECAAAAAAAB///8AAAAAGHQP/n/////mMAAAAAAAA///8AAAAAH+Ai///////E8AAAAAAAAf//wAAAAAP/AA///////BgAAAAAAAAP//gAAAAAf/73///////gAAAAAAAAAD/AQAAAAAf////f/////gAAAAAAAAAF+AQAAAAB///+/n/////AAAAAAAAAAC+AAAAAAB///+f0H////AAAAAAAAAAAeAwAAAAD////f/B///8gAAAAAAAAAAeGEAAAAH////v+B/z/AAAAAAAAAAAAPMAgAAAD////n+A/B+gAAAAAAAAAAAD8AAAAAD////n4AeB/AgAAAAAAAAAAAPAAAAAH////3gAcAfAgAAAAAAAAAAADAAAAAD////6AAcAfggAAAAAAAAAAABDwAAAD////8wAMATAIAAAAAAAAAAAAr/AAAB/////gAKASAAAAAAAAAAAAAAH/gAAA/////gACAAAIAAAAAAAAAAAAH/8AAAaH///AAAAsGAAAAAAAAAAAAAH/+AAAAB//+AAAAUOAAAAAAAAAAAAAP/+AAAAB//8AAAAYegAAAAAAAAAAAAP//gAAAD//4AAAAMeBgAAAAAAAAAAAP//8AAAB//wAAAAGdiuAAAAAAAAAAAf///AAAA//wAAAACAQHgAAAAAAAAAAP///gAAA//wAAAABwAHwgAAAAAAAAAH///AAAA//wAAAAACIDQIAAAAAAAAAH//+AAAAf/wAAAAAAAAAAAAAAAAAAAD//+AAAA//wgAAAAABxAAAAAAAAAAAD//+AAAA//wgAAAAAPxgBAAAAAAAAAA//8AAAA//jgAAAAAf5gAAAAAAAAAAAf/8AAAA//DgAAAAAf/gAAAAAAAAAAAf/8AAAAf/DAAAAAD//4CAAAAAAAAAAf/wAAAAf/DAAAAAH//4AAAAAAAAAAAf/AAAAAf+CAAAAAH//8AAAAAAAAAAAf/AAAAAP8AAAAAAH//+AAAAAAAAAAA/+AAAAAP8AAAAAAH//+AAAAAAAAAAA/+AAAAAH4AAAAAAD//+AAAAAAAAAAA/8AAAAAHwAAAAAADwf8AAAAAAAAAAA/gAAAAAAAAAAAAACAH4AIAAAAAAAAB/wAAAAAAAAAAAAAAAD4AEAAAAAAAAB+AAAAAAAAAAAAAAAAAAAGAAAAAAAAB6AAAAAAAAAAAAAAAAAwAMAAAAAAAAA8AAAAAAAAAAAAAAAAAQAYAAAAAAAAB4AAAAAAAAAAAAAAAAAAAwAAAAAAAAB4AAAAAAAAAAAAAAAAAAAAAAAAAAAADwAAAAAAAAAACAAAAAAAAAAAAAAAAADgAAAAAAAAAAAAAAAAAAAAAAAAAAAABwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACAAAAAAAAAAAAAAAAAAAAAAAAAAAAAMAAAAAAAAAeAAIP+f/gAAAAAAAAAAAMAAAAAAABP/+H//////AAAAAAAAAAA+AAAAAf////8////////AAAAAAAOEAPAAAB///////////////gAAAP//T//8AAAH//////////////+AAAH/////4AAAH///////////////8AAE//////4ABw////////////////8AAAD//////gCA////////////////wAAAf/////////////////////////+A/4A///////////////////////////////////////////////////////////////////////////////////////' }; // 2-degree land mask (Natural Earth 110m, public domain), 1 bit per cell, row-major from 90N/180W

// sym, name, sector, city, lat, lon, capB, role, us (US-listed shares: 13F applies)
const C = [
  ['NVDA', 'NVIDIA', 'Semis', 'Santa Clara, US', 37.37, -121.96, 4500, 'AI accelerators and the CUDA software moat', 1],
  ['AMD', 'Advanced Micro Devices', 'Semis', 'Santa Clara, US', 37.38, -121.97, 350, 'CPUs and GPUs; the challenger to NVIDIA and Intel', 1],
  ['INTC', 'Intel', 'Semis', 'Santa Clara, US', 37.39, -121.96, 150, 'x86 CPUs plus a rebuilding foundry arm', 1],
  ['AVGO', 'Broadcom', 'Semis', 'Palo Alto, US', 37.44, -122.14, 1600, 'Custom AI chips (XPU), networking, infrastructure software', 1],
  ['QCOM', 'Qualcomm', 'Semis', 'San Diego, US', 32.9, -117.2, 180, 'Phone modems and SoCs, expanding to PCs and cars', 1],
  ['MRVL', 'Marvell', 'Semis', 'Santa Clara, US', 37.4, -121.95, 80, 'Custom silicon and data-center connectivity', 1],
  ['TXN', 'Texas Instruments', 'Semis', 'Dallas, US', 32.9, -96.75, 170, 'Analog and embedded chips, own fabs', 1],
  ['ADI', 'Analog Devices', 'Semis', 'Wilmington MA, US', 42.55, -71.17, 110, 'High-performance analog and mixed-signal', 1],
  ['NXPI', 'NXP Semiconductors', 'Semis', 'Eindhoven, NL', 51.44, 5.48, 55, 'Automotive and industrial microcontrollers', 1],
  ['ARM', 'Arm Holdings', 'Semis', 'Cambridge, UK', 52.2, 0.12, 150, 'CPU architecture licensed to nearly every phone chip', 1],
  ['MTK', 'MediaTek', 'Semis', 'Hsinchu, TW', 24.78, 121.0, 60, 'Mobile SoCs, the main Qualcomm rival in Android', 0],
  ['TSM', 'TSMC', 'Foundry', 'Hsinchu, TW', 24.77, 120.99, 1500, 'Makes the leading-edge chips for almost everyone', 1],
  ['GFS', 'GlobalFoundries', 'Foundry', 'Malta NY, US', 42.97, -73.85, 20, 'Mature-node foundry', 1],
  ['SMIC', 'SMIC', 'Foundry', 'Shanghai, CN', 31.23, 121.47, 50, 'China\'s largest foundry', 0],
  ['SSNLF', 'Samsung Electronics', 'Memory', 'Suwon, KR', 37.26, 127.03, 400, 'Memory, foundry and phones', 0],
  ['HYNIX', 'SK Hynix', 'Memory', 'Icheon, KR', 37.28, 127.44, 250, 'DRAM and HBM, key NVIDIA supplier', 0],
  ['MU', 'Micron', 'Memory', 'Boise, US', 43.6, -116.2, 250, 'DRAM, NAND and HBM; the US memory maker', 1],
  ['ASML', 'ASML', 'Equipment', 'Veldhoven, NL', 51.41, 5.46, 400, 'Sole maker of EUV lithography machines', 1],
  ['AMAT', 'Applied Materials', 'Equipment', 'Santa Clara, US', 37.36, -121.98, 200, 'Deposition and etch equipment', 1],
  ['LRCX', 'Lam Research', 'Equipment', 'Fremont, US', 37.55, -121.99, 180, 'Etch and deposition equipment', 1],
  ['KLAC', 'KLA', 'Equipment', 'Milpitas, US', 37.43, -121.9, 150, 'Inspection and process control', 1],
  ['TEL', 'Tokyo Electron', 'Equipment', 'Tokyo, JP', 35.68, 139.69, 80, 'Coater/developers and etch', 0],
  ['SNPS', 'Synopsys', 'EDA', 'Sunnyvale, US', 37.37, -122.03, 90, 'Chip-design software (EDA)', 1],
  ['CDNS', 'Cadence', 'EDA', 'San Jose, US', 37.33, -121.89, 85, 'Chip-design software (EDA)', 1],
  ['AAPL', 'Apple', 'Big tech', 'Cupertino, US', 37.33, -122.01, 4000, 'Devices and services; designs its own chips', 1],
  ['MSFT', 'Microsoft', 'Big tech', 'Redmond, US', 47.67, -122.12, 3800, 'Azure, Office, OpenAI partner', 1],
  ['GOOGL', 'Alphabet', 'Big tech', 'Mountain View, US', 37.42, -122.08, 3500, 'Search, YouTube, Cloud, TPU chips', 1],
  ['AMZN', 'Amazon', 'Big tech', 'Seattle, US', 47.62, -122.34, 2400, 'Retail and AWS; builds Trainium chips', 1],
  ['META', 'Meta Platforms', 'Big tech', 'Menlo Park, US', 37.48, -122.15, 1700, 'Social apps; one of the largest AI buyers', 1],
  ['TSLA', 'Tesla', 'Big tech', 'Austin, US', 30.22, -97.62, 1200, 'EVs, energy, self-driving compute', 1],
  ['ORCL', 'Oracle', 'Software', 'Austin, US', 30.27, -97.74, 700, 'Databases and a fast-growing AI cloud', 1],
  ['CRM', 'Salesforce', 'Software', 'San Francisco, US', 37.79, -122.4, 250, 'Enterprise CRM software', 1],
  ['CSCO', 'Cisco', 'Hardware', 'San Jose, US', 37.33, -121.94, 280, 'Networking gear', 1],
  ['DELL', 'Dell Technologies', 'Hardware', 'Round Rock, US', 30.51, -97.68, 90, 'AI servers built on NVIDIA parts', 1],
  ['SMCI', 'Super Micro', 'Hardware', 'San Jose, US', 37.38, -121.92, 25, 'AI server maker', 1],
  ['FOXC', 'Foxconn (Hon Hai)', 'Hardware', 'New Taipei, TW', 25.01, 121.46, 90, 'Assembles iPhones and AI servers', 0],
];
const REG = { US: 'US', NL: 'EU', UK: 'UK', TW: 'TW', CN: 'CN', KR: 'KR', JP: 'JP' };
const SEED = C.map(([sym, name, sector, city, lat, lon, cap, role, us]) => ({ sym, name, sector, city, lat, lon, cap, role, us: !!us, reg: REG[city.split(', ').pop()] || 'US', seed: true }));
// Worldwide set (generated by tools/globe/build_globe.py): approximate caps, city-level HQ coordinates, no supply links mapped.
const WORLD = W_ROWS.map(([sym, name, si, ci, cap, us]) => { const [city, lat, lon, reg] = W_CITIES[ci], sector = W_SECTORS[si]; return { sym, name, sector, city, lat, lon, cap, role: sector + ' company headquartered in ' + city + '. Approximate seed entry: no supply links mapped.', us: !!us, reg }; });
export const REGIONS = [['US', 'United States'], ['CA', 'Canada'], ['LATAM', 'Latin America'], ['EU', 'Europe'], ['UK', 'UK'], ['ME', 'Middle East'], ['AF', 'Africa'], ['IN', 'India and South Asia'], ['CN', 'China and Hong Kong'], ['JP', 'Japan'], ['KR', 'Korea'], ['TW', 'Taiwan'], ['SEA', 'Southeast Asia'], ['AU', 'Australia and NZ']];
export const COMPANIES = [...SEED, ...WORLD];

// Build on first search. The public seed supplies names only, never prices.
let directory;
export function searchCompanies(text, limit=6) {
  const key=text.trim().toLowerCase();
  if (!key) return [];
  directory ??= COMPANIES.map(c=>({sym:c.sym, name:c.name, cap:c.cap,
    code:c.sym.toLowerCase(), label:c.name.toLowerCase()})).sort((a,b)=>b.cap-a.cap);
  const matches=[];
  let exact;
  for (const row of directory) {
    if (row.code===key) exact=row;
    else if (matches.length<limit && (row.code.startsWith(key)||row.label.includes(key))) matches.push(row);
  }
  if (exact) matches.unshift(exact);
  return matches.slice(0,limit).map(({sym,name})=>({sym,name}));
}

export const COMP = [
  ['NVDA', 'AMD'], ['NVDA', 'INTC'], ['NVDA', 'AVGO'], ['AMD', 'INTC'], ['AVGO', 'MRVL'], ['QCOM', 'MTK'], ['ADI', 'TXN'], ['TXN', 'NXPI'],
  ['TSM', 'SSNLF'], ['TSM', 'INTC'], ['TSM', 'SMIC'], ['TSM', 'GFS'], ['SSNLF', 'HYNIX'], ['MU', 'HYNIX'], ['MU', 'SSNLF'],
  ['AMAT', 'LRCX'], ['AMAT', 'KLAC'], ['AMAT', 'TEL'], ['LRCX', 'TEL'], ['SNPS', 'CDNS'],
  ['AAPL', 'MSFT'], ['AAPL', 'GOOGL'], ['GOOGL', 'MSFT'], ['GOOGL', 'META'], ['AMZN', 'MSFT'], ['AMZN', 'GOOGL'], ['ORCL', 'MSFT'], ['ORCL', 'AMZN'], ['MSFT', 'CRM'],
  ['DELL', 'SMCI'], ['CSCO', 'AVGO'],
];
export const SUP = [ // [supplier, customer]
  ['ASML', 'TSM'], ['ASML', 'SSNLF'], ['ASML', 'INTC'], ['ASML', 'HYNIX'], ['ASML', 'MU'],
  ['AMAT', 'TSM'], ['LRCX', 'TSM'], ['KLAC', 'TSM'], ['TEL', 'TSM'], ['AMAT', 'MU'], ['LRCX', 'HYNIX'],
  ['SNPS', 'NVDA'], ['CDNS', 'AMD'], ['SNPS', 'AVGO'],
  ['TSM', 'NVDA'], ['TSM', 'AMD'], ['TSM', 'AAPL'], ['TSM', 'QCOM'], ['TSM', 'AVGO'], ['TSM', 'MRVL'], ['TSM', 'MTK'],
  ['HYNIX', 'NVDA'], ['SSNLF', 'NVDA'], ['MU', 'NVDA'], ['MU', 'AMD'], ['HYNIX', 'AMD'],
  ['ARM', 'AAPL'], ['ARM', 'QCOM'], ['ARM', 'NVDA'],
  ['QCOM', 'AAPL'], ['GFS', 'AMD'], ['SSNLF', 'AAPL'],
  ['FOXC', 'AAPL'], ['FOXC', 'NVDA'],
  ['NVDA', 'MSFT'], ['NVDA', 'META'], ['NVDA', 'AMZN'], ['NVDA', 'GOOGL'], ['NVDA', 'ORCL'], ['NVDA', 'DELL'], ['NVDA', 'SMCI'], ['NVDA', 'TSLA'],
  ['AMD', 'MSFT'], ['AMD', 'META'], ['AMD', 'ORCL'], ['AMD', 'DELL'],
  ['AVGO', 'GOOGL'], ['AVGO', 'META'], ['AVGO', 'AAPL'], ['AVGO', 'CSCO'],
  ['INTC', 'DELL'], ['MRVL', 'AMZN'], ['MRVL', 'MSFT'],
];

// Largest 13F holders. No percentages here: shown as a typical-holder list until a live 13F pull is wired.
const BASE = ['Vanguard', 'BlackRock', 'State Street', 'Fidelity (FMR)', 'Geode Capital'];
export const HOLDERS = { AAPL: ['Vanguard', 'BlackRock', 'Berkshire Hathaway', 'State Street', 'Geode Capital'], TSM: ['Capital Group', 'Vanguard', 'BlackRock'], ASML: ['Capital Group', 'BlackRock', 'Vanguard'], ARM: ['SoftBank (parent, not 13F)', 'Vanguard', 'BlackRock'], NXPI: BASE };
export const holdersOf = (c) => (c.us ? (HOLDERS[c.sym] || BASE) : null);

// Per-link records. Every link here is a hand-curated seed link: verified=false, basis='curated' (written from public filings and news by hand,
// NOT checked against a data feed). Equibles GetSupplyChain is not used (the paid tier hides names), and a link is never inferred or guessed.
// A company that appears in no record has no known links; the UI says so instead of filling the gap.
export const LINKS = [
  ...COMP.map(([a, b]) => ({ a, b, t: 'c', verified: false, basis: 'curated' })),
  ...SUP.map(([a, b]) => ({ a, b, t: 's', verified: false, basis: 'curated' })),
];
