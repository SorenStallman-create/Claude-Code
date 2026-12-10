"""Industry peer groups for large US-listed companies, keyed by Yahoo's industry name (normalised), biggest first.
Hand-curated; used so a search for KO shows PEP/KDP/MNST instead of random mega-caps. A company's peers are the other members
of its group (top 5 by list order). Industries not listed here get no peers rather than wrong ones."""
import re

G = {
    "Beverages—Non-Alcoholic": "KO PEP KDP MNST CELH COKE PRMW FIZZ",
    "Beverages—Brewers": "TAP SAM BUD STZ",
    "Beverages—Wineries & Distilleries": "STZ BF-B DEO MGPI",
    "Packaged Foods": "NSRGY MDLZ GIS KHC HSY CAG SJM CPB K HRL MKC",
    "Household & Personal Products": "PG CL KMB CHD CLX EL KVUE",
    "Tobacco": "PM MO BTI",
    "Grocery Stores": "KR ACI SFM",
    "Discount Stores": "WMT COST TGT DG DLTR BJ",
    "Home Improvement Retail": "HD LOW",
    "Internet Retail": "AMZN BABA PDD MELI EBAY ETSY CHWY",
    "Specialty Retail": "HD LOW TJX ORLY AZO ULTA BBY TSCO",
    "Apparel Retail": "TJX ROST GAP ANF AEO",
    "Footwear & Accessories": "NKE DECK ONON SKX CROX",
    "Apparel Manufacturing": "LULU VFC PVH RL",
    "Restaurants": "MCD SBUX CMG YUM DRI QSR DPZ",
    "Lodging": "MAR HLT H",
    "Resorts & Casinos": "LVS MGM WYNN CZR",
    "Auto Manufacturers": "TSLA TM F GM STLA HMC RIVN LCID",
    "Auto Parts": "APTV BWA LEA GPC",
    "Banks—Diversified": "JPM BAC WFC C GS MS",
    "Banks—Regional": "USB PNC TFC MTB FITB CFG RF KEY HBAN",
    "Capital Markets": "GS MS SCHW BLK RJF LPLA",
    "Asset Management": "BLK BX KKR APO TROW BEN",
    "Credit Services": "V MA AXP COF DFS PYPL SYF",
    "Insurance—Diversified": "BRK-B AIG MET PRU",
    "Insurance—Property & Casualty": "PGR CB TRV ALL AIG HIG",
    "Insurance Brokers": "MMC AON AJG WTW BRO",
    "Financial Data & Stock Exchanges": "SPGI ICE CME MCO MSCI NDAQ",
    "Drug Manufacturers—General": "LLY JNJ ABBV MRK PFE AZN NVS BMY GILD AMGN SNY GSK",
    "Biotechnology": "AMGN GILD VRTX REGN BIIB MRNA",
    "Medical Devices": "ABT MDT SYK BSX ISRG EW BDX ZBH",
    "Healthcare Plans": "UNH ELV CI HUM CNC MOH",
    "Medical Care Facilities": "HCA UHS THC DVA",
    "Diagnostics & Research": "TMO DHR A IQV ILMN",
    "Oil & Gas Integrated": "XOM CVX SHEL BP TTE COP",
    "Oil & Gas E&P": "COP EOG OXY DVN FANG APA",
    "Oil & Gas Midstream": "WMB KMI OKE ET EPD MPLX",
    "Oil & Gas Refining & Marketing": "MPC VLO PSX",
    "Oil & Gas Equipment & Services": "SLB HAL BKR",
    "Utilities—Regulated Electric": "NEE DUK SO D AEP EXC XEL SRE",
    "Telecom Services": "T VZ TMUS CMCSA CHTR",
    "Entertainment": "DIS NFLX WBD PARA SPOT LYV",
    "Internet Content & Information": "GOOGL META PINS SNAP RDDT BIDU",
    "Software—Infrastructure": "MSFT ORCL PLTR PANW CRWD FTNT NOW SNOW DDOG NET ZS",
    "Software—Application": "CRM ADBE INTU SAP NOW WDAY SHOP TEAM UBER",
    "Information Technology Services": "ACN IBM CTSH IT EPAM",
    "Semiconductors": "NVDA AVGO TSM AMD QCOM TXN INTC MU ADI MRVL NXPI ON",
    "Semiconductor Equipment & Materials": "ASML AMAT LRCX KLAC TER",
    "Consumer Electronics": "AAPL SONY",
    "Computer Hardware": "DELL HPQ SMCI HPE WDC STX NTAP",
    "Communication Equipment": "CSCO ANET MSI JNPR",
    "Aerospace & Defense": "RTX LMT BA GD NOC LHX TDG HWM",
    "Airlines": "DAL UAL LUV AAL ALK",
    "Railroads": "UNP CSX NSC",
    "Integrated Freight & Logistics": "UPS FDX CHRW EXPD",
    "Farm & Heavy Construction Machinery": "CAT DE CNH PCAR",
    "Specialty Industrial Machinery": "HON ETN ITW EMR PH ROK",
    "Conglomerates": "GE HON MMM",
    "Specialty Chemicals": "LIN SHW APD ECL DD PPG",
    "Chemicals": "DOW LYB CE",
    "Gold": "NEM GOLD AEM FNV WPM",
    "Copper": "FCX SCCO",
    "Steel": "NUE STLD CLF X",
    "REIT—Specialty": "AMT PLD EQIX CCI DLR",
    "REIT—Residential": "AVB EQR MAA ESS",
    "REIT—Retail": "SPG O KIM REG",
    "Building Products & Equipment": "CARR JCI TT LII",
    "Residential Construction": "DHI LEN PHM NVR",
    "Packaging & Containers": "BALL AMCR PKG IP",
    "Waste Management": "WM RSG WCN",
    "Rental & Leasing Services": "URI AER",
    "Staffing & Employment Services": "RHI ADP PAYX",
    "Advertising Agencies": "OMC IPG TTD",
    "Travel Services": "BKNG ABNB EXPE",
    "Gambling": "DKNG FLUT PENN",
    "Electronic Gaming & Multimedia": "EA TTWO RBLX",
    "Solar": "ENPH FSLR SEDG RUN",
    "Utilities—Renewable": "AES CWEN NEP",
}


def norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


_IDX = {norm(k): v.split() for k, v in G.items()}


def peers_for(industry, sym, n=5):
    """-> up to n peer tickers from the same industry group (excluding sym), biggest first; [] if the industry is not in the table."""
    lst = _IDX.get(norm(industry))
    if not lst:
        return []
    return [t for t in lst if t != sym.upper()][:n]


# Coverage hubs: a place plus large companies headquartered there (membership only; each company's drawn position still comes from its own HQ lookup).
HUBS = {
    "silicon-valley": ("Silicon Valley", 37.4, -122.0, "AAPL GOOGL META NVDA AMD INTC AVGO CSCO ADBE PANW NFLX AMAT LRCX KLAC SNPS"),
    "san-francisco": ("San Francisco", 37.78, -122.42, "CRM UBER ABNB DASH PINS RBLX"),
    "seattle": ("Seattle", 47.6, -122.3, "AMZN MSFT COST SBUX EXPE ALK"),
    "austin": ("Austin", 30.3, -97.7, "TSLA ORCL DELL"),
    "dallas": ("Dallas and Fort Worth", 32.85, -96.9, "TXN T AAL LUV KMB"),
    "houston": ("Houston", 29.76, -95.37, "XOM CVX COP SLB KMI EOG OXY PSX"),
    "new-york": ("New York", 40.75, -74.0, "JPM GS MS C BLK PFE MET BX KKR NDAQ SPGI MCO IBM"),
    "boston": ("Boston", 42.36, -71.06, "GE VRTX BIIB TMO ADI STT"),
    "chicago": ("Chicago", 41.88, -87.63, "MCD ABBV CME UAL ADM ALL"),
    "atlanta": ("Atlanta", 33.75, -84.39, "KO UPS DAL HD SO ICE"),
    "washington-dc": ("Washington DC area", 38.9, -77.1, "LMT GD NOC BA MAR COF"),
    "minneapolis": ("Minneapolis", 44.98, -93.27, "UNH TGT BBY MMM GIS USB"),
    "charlotte": ("Charlotte", 35.23, -80.84, "BAC TFC LOW"),
    "toronto": ("Toronto", 43.65, -79.38, "SHOP RY TD BNS ENB BMO"),
    "sao-paulo": ("Sao Paulo and Rio", -23.55, -46.63, "VALE PBR ITUB"),
    "london": ("London", 51.5, -0.12, "SHEL BP AZN GSK HSBC DEO BTI RIO"),
    "paris": ("Paris", 48.86, 2.35, "TTE SNY LVMUY LRLCY"),
    "netherlands": ("Netherlands", 52.0, 5.1, "ASML NXPI STLA PHG ING"),
    "switzerland": ("Switzerland", 47.4, 8.5, "NVS UBS NSRGY ABBNY"),
    "germany": ("Germany", 50.1, 8.7, "SAP DB SIEGY ALIZY"),
    "ireland": ("Dublin", 53.35, -6.26, "ACN MDT ICLR"),
    "israel": ("Israel", 32.09, 34.78, "CHKP TEVA NICE CYBR"),
    "india": ("India", 12.97, 77.59, "INFY WIT HDB IBN"),
    "china": ("China (Beijing, Shanghai, Shenzhen)", 31.2, 121.5, "BABA PDD BIDU JD NIO LI XPEV"),
    "taiwan": ("Taiwan", 24.8, 121.0, "TSM UMC ASX CHT"),
    "japan": ("Tokyo", 35.68, 139.7, "TM SONY HMC MUFG SMFG TOELY NTDOY"),
    "korea": ("Seoul", 37.57, 126.98, "SKM KB PKX SSNLF"),
    "australia": ("Australia", -33.9, 151.2, "BHP CMWAY NABZY"),
}


def industries():
    """[{name, n}] for the industry picker, largest groups first."""
    return sorted(({"name": k, "n": len(v.split())} for k, v in G.items()), key=lambda r: (-r["n"], r["name"]))


HUB_ALIAS = {"london": "uk united kingdom britain england", "japan": "tokyo", "china": "beijing shanghai shenzhen guangzhou hangzhou", "netherlands": "holland amsterdam eindhoven",
             "australia": "sydney melbourne aussie", "taiwan": "taipei hsinchu", "korea": "south korea seoul", "silicon-valley": "california bay area san jose palo alto cupertino",
             "san-francisco": "california bay area", "new-york": "nyc manhattan wall street", "switzerland": "zurich basel geneva", "germany": "frankfurt munich berlin",
             "india": "bangalore mumbai", "israel": "tel aviv", "dallas": "texas fort worth", "houston": "texas", "austin": "texas", "toronto": "canada", "sao-paulo": "brazil rio",
             "washington-dc": "virginia maryland", "paris": "france", "ireland": "dublin"}


def hubs():
    return [{"id": k, "name": v[0], "lat": v[1], "lon": v[2], "n": len(v[3].split()), "q": (v[0] + " " + k.replace("-", " ") + " " + HUB_ALIAS.get(k, "")).lower()} for k, v in HUBS.items()]


def members(kind, key, limit=10):
    """Tickers for an industry name or hub id (empty list when unknown)."""
    if kind == "hub":
        h = HUBS.get(key)
        return h[3].split()[:limit] if h else []
    lst = _IDX.get(norm(key))
    return lst[:limit] if lst else []
