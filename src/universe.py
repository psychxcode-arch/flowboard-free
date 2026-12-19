# F&O-style universe for the free scanner.
# Format: (NSE symbol, sector). Symbol must be the Yahoo ".NS" ticker base.
# Edit freely: add/remove symbols; failed symbols are skipped silently by the scanner.
UNIVERSE = [
    # Banks & Finance
    ("HDFCBANK", "Bank"), ("ICICIBANK", "Bank"), ("SBIN", "Bank"), ("AXISBANK", "Bank"),
    ("KOTAKBANK", "Bank"), ("INDUSINDBK", "Bank"), ("BANKBARODA", "Bank"), ("PNB", "Bank"),
    ("CANBK", "Bank"), ("UNIONBANK", "Bank"), ("BANKINDIA", "Bank"), ("IDFCFIRSTB", "Bank"),
    ("BANDHANBNK", "Bank"), ("FEDERALBNK", "Bank"), ("RBLBANK", "Bank"), ("AUBANK", "Bank"),
    ("BAJFINANCE", "Finance"), ("BAJAJFINSV", "Finance"), ("CHOLAFIN", "Finance"),
    ("SHRIRAMFIN", "Finance"), ("MUTHOOTFIN", "Finance"), ("PFC", "Finance"), ("RECLTD", "Finance"),
    ("IRFC", "Finance"), ("LICHSGFIN", "Finance"), ("SBILIFE", "Finance"), ("HDFCLIFE", "Finance"),
    ("ICICIPRULI", "Finance"), ("LICGI", "Finance"), ("PBFINTECH", "Finance"), ("M&MFIN", "Finance"),
    ("POONAWALLA", "Finance"), ("BSE", "Finance"), ("CDSL", "Finance"), ("MCX", "Finance"),
    ("CAMS", "Finance"), ("ANGELONE", "Finance"), ("MOTILALOFS", "Finance"),
    # IT
    ("TCS", "IT"), ("INFY", "IT"), ("HCLTECH", "IT"), ("WIPRO", "IT"), ("TECHM", "IT"),
    ("LTIM", "IT"), ("COFORGE", "IT"), ("PERSISTENT", "IT"), ("MPHASIS", "IT"), ("OFSS", "IT"),
    # Energy / Power / Infra
    ("RELIANCE", "Energy"), ("ONGC", "Energy"), ("BPCL", "Energy"), ("IOC", "Energy"),
    ("HINDPETRO", "Energy"), ("GAIL", "Energy"), ("PETRONET", "Energy"), ("ATGL", "Energy"),
    ("MGL", "Energy"), ("IGL", "Energy"), ("GUJGASLTD", "Energy"),
    ("NTPC", "Power"), ("POWERGRID", "Power"), ("TATAPOWER", "Power"), ("ADANIGREEN", "Power"),
    ("ADANIPOWER", "Power"), ("NHPC", "Power"), ("SJVN", "Power"), ("CGPOWER", "Infra"),
    ("SIEMENS", "Infra"), ("ABB", "Infra"), ("BEL", "Infra"), ("HAL", "Infra"), ("LT", "Infra"),
    ("IRCON", "Infra"), ("RVNL", "Infra"), ("KEI", "Infra"), ("POLYCAB", "Infra"),
    ("ADANIENT", "Infra"), ("ADANIPORTS", "Infra"),
    # Auto
    ("TMPV", "Auto"), ("MARUTI", "Auto"), ("M&M", "Auto"), ("BAJAJ-AUTO", "Auto"),
    ("EICHERMOT", "Auto"), ("HEROMOTOCO", "Auto"), ("TVSMOTOR", "Auto"), ("ASHOKLEY", "Auto"),
    ("BHARATFORG", "Auto"), ("EXIDEIND", "Auto"), ("MOTHERSON", "Auto"), ("BOSCHLTD", "Auto"),
    ("APOLLOTYRE", "Auto"), ("BALKRISIND", "Auto"),
    # Pharma
    ("SUNPHARMA", "Pharma"), ("CIPLA", "Pharma"), ("DRREDDY", "Pharma"), ("AUROPHARMA", "Pharma"),
    ("DIVISLAB", "Pharma"), ("ZYDUSLIFE", "Pharma"), ("BIOCON", "Pharma"), ("LUPIN", "Pharma"),
    ("GLENMARK", "Pharma"), ("MANKIND", "Pharma"), ("LAURUSLABS", "Pharma"), ("ALKEM", "Pharma"),
    # Consumer / FMCG / New-age
    ("HINDUNILVR", "Consumer"), ("ITC", "Consumer"), ("NESTLEIND", "Consumer"), ("BRITANNIA", "Consumer"),
    ("DABUR", "Consumer"), ("MARICO", "Consumer"), ("GODREJCP", "Consumer"), ("COLPAL", "Consumer"),
    ("VBL", "Consumer"), ("UNITDSPR", "Consumer"), ("PIDILITIND", "Consumer"), ("BERGEPAINT", "Consumer"),
    ("ASIANPAINT", "Consumer"), ("TITAN", "Consumer"), ("TRENT", "Consumer"), ("DMART", "Consumer"),
    ("INDIGO", "Consumer"), ("ETERNAL", "NewAge"), ("SWIGGY", "NewAge"), ("NYKAA", "NewAge"),
    ("PAYTM", "NewAge"), ("HAVELLS", "Consumer"), ("VOLTAS", "Consumer"), ("WHIRLPOOL", "Consumer"),
    ("CROMPTON", "Consumer"),
    # Metals / Mining
    ("TATASTEEL", "Metal"), ("JSWSTEEL", "Metal"), ("HINDALCO", "Metal"), ("VEDL", "Metal"),
    ("COALINDIA", "Metal"), ("NMDC", "Metal"), ("JINDALSTEL", "Metal"), ("SAIL", "Metal"),
    ("NATIONALUM", "Metal"), ("HINDZINC", "Metal"), ("MOIL", "Metal"),
    # Realty / Cement
    ("DLF", "Realty"), ("GODREJPROP", "Realty"), ("PRESTIGE", "Realty"), ("PHOENIXLTD", "Realty"),
    ("OBEROIRLTY", "Realty"), ("BRIGADE", "Realty"), ("SOBHA", "Realty"),
    ("ULTRACEMCO", "Cement"), ("SHREECEM", "Cement"), ("GRASIM", "Cement"), ("AMBUJACEM", "Cement"),
    ("ACC", "Cement"), ("DALBHARAT", "Cement"), ("JKCEMENT", "Cement"),
    # Telecom / Media
    ("BHARTIARTL", "Telecom"), ("IDEA", "Telecom"), ("TATACOMM", "Telecom"),
    ("ZEEL", "Media"), ("SUNTV", "Media"), ("PVRINOX", "Media"), ("SAREGAMA", "Media"),
    # Chemicals / Sugar
    ("UPL", "Chemical"), ("SRF", "Chemical"), ("DEEPAKNTR", "Chemical"), ("AARTIIND", "Chemical"),
    ("TATACHEM", "Chemical"), ("GNFC", "Chemical"), ("BALRAMCHIN", "Chemical"),
    # Defence / Shipping / Railways / Other F&O majors
    ("MAZDOCK", "Defence"), ("COCHINSHIP", "Defence"), ("IRCTC", "Other"), ("JUBLFOOD", "Consumer"),
    ("WESTLIFE", "Consumer"), ("TATACOMM", "Telecom"), ("GMRINFRA", "Infra"), ("PATANJALI", "Consumer"),
    ("UJJIVANSFB", "Bank"), ("RBLBANK", "Bank"), ("IDBI", "Bank"), ("IOB", "Bank"),
    ("CENTRALBK", "Bank"), ("INDIANB", "Bank"), ("PSUBNK", "Bank"), ("PNB", "Bank"),
    ("EQUITAS", "Bank"), ("UJJIVANSFB", "Bank"), ("SOUTHBANK", "Bank"), ("DCBBANK", "Bank"),
    ("KARURVYSYA", "Bank"), ("CUB", "Bank"), ("J&KBANK", "Bank"), ("BANDHANBNK", "Bank"),
]

# de-duplicate while keeping first sector assignment
_seen = set()
_deduped = []
for _sym, _sec in UNIVERSE:
    if _sym not in _seen:
        _seen.add(_sym)
        _deduped.append((_sym, _sec))
UNIVERSE = _deduped
