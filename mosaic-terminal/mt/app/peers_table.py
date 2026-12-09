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
