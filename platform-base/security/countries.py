"""countries — a country as the owner reads it: its flag and its Hebrew name (DGO-1639).

The owner, MEET-28: the new-country alert should say the country, not its code. «כניסה ממדינה חדשה: ZA»
told him nothing. The names are CLDR's Hebrew region names (macOS NSLocale «he»), 257 regions; the flag
is the two regional-indicator letters of the code, which every phone and Telegram draws as the flag.
"""
from __future__ import annotations

HE = {
    "AC": "האי אסנשן", "AD": "אנדורה", "AE": "איחוד האמירויות הערביות", "AF": "אפגניסטן", "AG": "אנטיגואה וברבודה",
    "AI": "אנגווילה", "AL": "אלבניה", "AM": "ארמניה", "AO": "אנגולה", "AQ": "אנטארקטיקה", "AR": "ארגנטינה",
    "AS": "סמואה האמריקנית", "AT": "אוסטריה", "AU": "אוסטרליה", "AW": "ארובה", "AX": "איי אולנד", "AZ": "אזרבייג׳ן",
    "BA": "בוסניה והרצגובינה", "BB": "ברבדוס", "BD": "בנגלדש", "BE": "בלגיה", "BF": "בורקינה פאסו", "BG": "בולגריה",
    "BH": "בחריין", "BI": "בורונדי", "BJ": "בנין", "BL": "סנט ברתולומיאו", "BM": "ברמודה", "BN": "ברוניי",
    "BO": "בוליביה", "BQ": "האיים הקריביים ההולנדיים", "BR": "ברזיל", "BS": "איי בהאמה", "BT": "בהוטן",
    "BV": "האי בובה", "BW": "בוטסואנה", "BY": "בלארוס", "BZ": "בליז", "CA": "קנדה", "CC": "איי קוקוס (קילינג)",
    "CD": "קונגו - קינשאסה", "CF": "הרפובליקה המרכז-אפריקאית", "CG": "קונגו - ברזאויל", "CH": "שווייץ",
    "CI": "חוף השנהב", "CK": "איי קוק", "CL": "צ׳ילה", "CM": "קמרון", "CN": "סין היבשתית", "CO": "קולומביה",
    "CP": "האי קליפרטון", "CQ": "סרק", "CR": "קוסטה ריקה", "CU": "קובה", "CV": "כף ורדה", "CW": "קוראסאו",
    "CX": "אי חג המולד", "CY": "קפריסין", "CZ": "צ׳כיה", "DE": "גרמניה", "DG": "דייגו גרסיה", "DJ": "ג׳יבוטי",
    "DK": "דנמרק", "DM": "דומיניקה", "DO": "הרפובליקה הדומיניקנית", "DZ": "אלג׳יריה", "EA": "סאוטה ומלייה",
    "EC": "אקוודור", "EE": "אסטוניה", "EG": "מצרים", "EH": "סהרה המערבית", "ER": "אריתריאה", "ES": "ספרד",
    "ET": "אתיופיה", "FI": "פינלנד", "FJ": "פיג׳י", "FK": "איי פוקלנד", "FM": "מיקרונזיה", "FO": "איי פארו",
    "FR": "צרפת", "GA": "גבון", "GB": "בריטניה", "GD": "גרנדה", "GE": "גאורגיה", "GF": "גיאנה הצרפתית",
    "GG": "גרנזי", "GH": "גאנה", "GI": "גיברלטר", "GL": "גרינלנד", "GM": "גמביה", "GN": "גינאה", "GP": "גוואדלופ",
    "GQ": "גינאה המשוונית", "GR": "יוון", "GS": "ג׳ורג׳יה הדרומית ואיי סנדוויץ׳ הדרומיים", "GT": "גואטמלה",
    "GU": "גואם", "GW": "גינאה-ביסאו", "GY": "גיאנה", "HK": "הונג קונג", "HM": "איי הרד ומקדונלד", "HN": "הונדורס",
    "HR": "קרואטיה", "HT": "האיטי", "HU": "הונגריה", "IC": "האיים הקנריים", "ID": "אינדונזיה", "IE": "אירלנד",
    "IL": "ישראל", "IM": "האי מאן", "IN": "הודו", "IO": "ארכיפלג צ׳גוס", "IQ": "עיראק", "IR": "איראן", "IS": "איסלנד",
    "IT": "איטליה", "JE": "ג׳רזי", "JM": "ג׳מייקה", "JO": "ירדן", "JP": "יפן", "KE": "קניה", "KG": "קירגיזסטן",
    "KH": "קמבודיה", "KI": "קיריבאטי", "KM": "קומורו", "KN": "סנט קיטס ונוויס", "KP": "קוריאה הצפונית",
    "KR": "קוריאה הדרומית", "KW": "כווית", "KY": "איי קיימן", "KZ": "קזחסטן", "LA": "לאוס", "LB": "לבנון",
    "LC": "סנט לוסיה", "LI": "ליכטנשטיין", "LK": "סרי לנקה", "LR": "ליבריה", "LS": "לסוטו", "LT": "ליטא",
    "LU": "לוקסמבורג", "LV": "לטביה", "LY": "לוב", "MA": "מרוקו", "MC": "מונקו", "MD": "מולדובה", "ME": "מונטנגרו",
    "MF": "סן מרטן", "MG": "מדגסקר", "MH": "איי מרשל", "MK": "מקדוניה הצפונית", "ML": "מאלי", "MM": "מיאנמר (בורמה)",
    "MN": "מונגוליה", "MO": "מקאו", "MP": "איי מריאנה הצפוניים", "MQ": "מרטיניק", "MR": "מאוריטניה", "MS": "מונסראט",
    "MT": "מלטה", "MU": "מאוריציוס", "MV": "האיים המלדיביים", "MW": "מלאווי", "MX": "מקסיקו", "MY": "מלזיה",
    "MZ": "מוזמביק", "NA": "נמיביה", "NC": "קלדוניה החדשה", "NE": "ניז׳ר", "NF": "האי נורפוק", "NG": "ניגריה",
    "NI": "ניקרגואה", "NL": "הולנד", "NO": "נורווגיה", "NP": "נפאל", "NR": "נאורו", "NU": "ניווה", "NZ": "ניו זילנד",
    "OM": "עומאן", "PA": "פנמה", "PE": "פרו", "PF": "פולינזיה הצרפתית", "PG": "פפואה גינאה החדשה", "PH": "הפיליפינים",
    "PK": "פקיסטן", "PL": "פולין", "PM": "סנט פייר ומיקלון", "PN": "איי פיטקרן", "PR": "פוארטו ריקו",
    "PS": "השטחים הפלסטיניים", "PT": "פורטוגל", "PW": "פלאו", "PY": "פרגוואי", "QA": "קטאר", "RE": "ראוניון",
    "RO": "רומניה", "RS": "סרביה", "RU": "רוסיה", "RW": "רואנדה", "SA": "ערב הסעודית", "SB": "איי שלמה",
    "SC": "איי סיישל", "SD": "סודן", "SE": "שוודיה", "SG": "סינגפור", "SH": "סנט הלנה", "SI": "סלובניה",
    "SJ": "סבאלברד ויאן מאיין", "SK": "סלובקיה", "SL": "סיירה לאון", "SM": "סן מרינו", "SN": "סנגל", "SO": "סומליה",
    "SR": "סורינאם", "SS": "דרום סודן", "ST": "סאו טומה ופרינסיפה", "SV": "אל סלבדור", "SX": "סנט מארטן",
    "SY": "סוריה", "SZ": "אסוואטיני", "TA": "טריסטן דה קונה", "TC": "איי טרקס וקייקוס", "TD": "צ׳אד",
    "TF": "הטריטוריות הדרומיות של צרפת", "TG": "טוגו", "TH": "תאילנד", "TJ": "טג׳יקיסטן", "TK": "טוקלאו",
    "TL": "טימור-לסטה", "TM": "טורקמניסטן", "TN": "תוניסיה", "TO": "טונגה", "TR": "טורקיה", "TT": "טרינידד וטובגו",
    "TV": "טובאלו", "TW": "טייוואן", "TZ": "טנזניה", "UA": "אוקראינה", "UG": "אוגנדה",
    "UM": "האיים המרוחקים הקטנים של ארה״ב", "US": "ארצות הברית", "UY": "אורוגוואי", "UZ": "אוזבקיסטן",
    "VA": "הוותיקן", "VC": "סנט וינסנט והגרנדינים", "VE": "ונצואלה", "VG": "איי הבתולה הבריטיים",
    "VI": "איי הבתולה של ארצות הברית", "VN": "וייטנאם", "VU": "ונואטו", "WF": "איי ווליס ופוטונה", "WS": "סמואה",
    "XK": "קוסובו", "YE": "תימן", "YT": "מאיוט", "ZA": "דרום אפריקה", "ZM": "זמביה", "ZW": "זימבבואה",
}


#: A region inside a country, as an office's home (msg 1978, DGO-2619: «רק מישראל וטקסס במקרה של exf וexw»).
#: Its ISO 3166-2 code is what the office writes (`US-TX`); the location database (DB-IP lite) names the region
#: only in English, without a code, so the code is read as the name it gives. Only the United States' states for
#: now, where an office's people are (exf, exw); another country's regions are a line here.
REGIONS = {
    "US": {
        "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado",
        "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia", "FL": "Florida", "GA": "Georgia",
        "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas",
        "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts",
        "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri", "MT": "Montana",
        "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico",
        "NY": "New York", "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma",
        "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
        "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
        "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
    },
}
#: …and the Hebrew the owner reads, where the office has one; any other region keeps its English name
REGIONS_HE = {"US-TX": "טקסס"}

# The same regions by their English names (CLDR's «en», as Intl.DisplayNames gives them), for an English office's
# notices (DGO-3313): `name_en`.
EN = {
    "AC": "Ascension Island", "AD": "Andorra", "AE": "United Arab Emirates", "AF": "Afghanistan",
    "AG": "Antigua & Barbuda", "AI": "Anguilla", "AL": "Albania", "AM": "Armenia", "AO": "Angola",
    "AQ": "Antarctica", "AR": "Argentina", "AS": "American Samoa", "AT": "Austria", "AU": "Australia", "AW": "Aruba",
    "AX": "Åland Islands", "AZ": "Azerbaijan", "BA": "Bosnia & Herzegovina", "BB": "Barbados", "BD": "Bangladesh",
    "BE": "Belgium", "BF": "Burkina Faso", "BG": "Bulgaria", "BH": "Bahrain", "BI": "Burundi", "BJ": "Benin",
    "BL": "St. Barthélemy", "BM": "Bermuda", "BN": "Brunei", "BO": "Bolivia", "BQ": "Caribbean Netherlands",
    "BR": "Brazil", "BS": "Bahamas", "BT": "Bhutan", "BV": "Bouvet Island", "BW": "Botswana", "BY": "Belarus",
    "BZ": "Belize", "CA": "Canada", "CC": "Cocos (Keeling) Islands", "CD": "Congo - Kinshasa",
    "CF": "Central African Republic", "CG": "Congo - Brazzaville", "CH": "Switzerland", "CI": "Côte d’Ivoire",
    "CK": "Cook Islands", "CL": "Chile", "CM": "Cameroon", "CN": "China", "CO": "Colombia",
    "CP": "Clipperton Island", "CQ": "Sark", "CR": "Costa Rica", "CU": "Cuba", "CV": "Cape Verde", "CW": "Curaçao",
    "CX": "Christmas Island", "CY": "Cyprus", "CZ": "Czechia", "DE": "Germany", "DG": "Diego Garcia",
    "DJ": "Djibouti", "DK": "Denmark", "DM": "Dominica", "DO": "Dominican Republic", "DZ": "Algeria",
    "EA": "Ceuta & Melilla", "EC": "Ecuador", "EE": "Estonia", "EG": "Egypt", "EH": "Western Sahara",
    "ER": "Eritrea", "ES": "Spain", "ET": "Ethiopia", "FI": "Finland", "FJ": "Fiji", "FK": "Falkland Islands",
    "FM": "Micronesia", "FO": "Faroe Islands", "FR": "France", "GA": "Gabon", "GB": "United Kingdom",
    "GD": "Grenada", "GE": "Georgia", "GF": "French Guiana", "GG": "Guernsey", "GH": "Ghana", "GI": "Gibraltar",
    "GL": "Greenland", "GM": "Gambia", "GN": "Guinea", "GP": "Guadeloupe", "GQ": "Equatorial Guinea", "GR": "Greece",
    "GS": "South Georgia & South Sandwich Islands", "GT": "Guatemala", "GU": "Guam", "GW": "Guinea-Bissau",
    "GY": "Guyana", "HK": "Hong Kong SAR China", "HM": "Heard & McDonald Islands", "HN": "Honduras", "HR": "Croatia",
    "HT": "Haiti", "HU": "Hungary", "IC": "Canary Islands", "ID": "Indonesia", "IE": "Ireland", "IL": "Israel",
    "IM": "Isle of Man", "IN": "India", "IO": "British Indian Ocean Territory", "IQ": "Iraq", "IR": "Iran",
    "IS": "Iceland", "IT": "Italy", "JE": "Jersey", "JM": "Jamaica", "JO": "Jordan", "JP": "Japan", "KE": "Kenya",
    "KG": "Kyrgyzstan", "KH": "Cambodia", "KI": "Kiribati", "KM": "Comoros", "KN": "St. Kitts & Nevis",
    "KP": "North Korea", "KR": "South Korea", "KW": "Kuwait", "KY": "Cayman Islands", "KZ": "Kazakhstan",
    "LA": "Laos", "LB": "Lebanon", "LC": "St. Lucia", "LI": "Liechtenstein", "LK": "Sri Lanka", "LR": "Liberia",
    "LS": "Lesotho", "LT": "Lithuania", "LU": "Luxembourg", "LV": "Latvia", "LY": "Libya", "MA": "Morocco",
    "MC": "Monaco", "MD": "Moldova", "ME": "Montenegro", "MF": "St. Martin", "MG": "Madagascar",
    "MH": "Marshall Islands", "MK": "North Macedonia", "ML": "Mali", "MM": "Myanmar (Burma)", "MN": "Mongolia",
    "MO": "Macao SAR China", "MP": "Northern Mariana Islands", "MQ": "Martinique", "MR": "Mauritania",
    "MS": "Montserrat", "MT": "Malta", "MU": "Mauritius", "MV": "Maldives", "MW": "Malawi", "MX": "Mexico",
    "MY": "Malaysia", "MZ": "Mozambique", "NA": "Namibia", "NC": "New Caledonia", "NE": "Niger",
    "NF": "Norfolk Island", "NG": "Nigeria", "NI": "Nicaragua", "NL": "Netherlands", "NO": "Norway", "NP": "Nepal",
    "NR": "Nauru", "NU": "Niue", "NZ": "New Zealand", "OM": "Oman", "PA": "Panama", "PE": "Peru",
    "PF": "French Polynesia", "PG": "Papua New Guinea", "PH": "Philippines", "PK": "Pakistan", "PL": "Poland",
    "PM": "St. Pierre & Miquelon", "PN": "Pitcairn Islands", "PR": "Puerto Rico", "PS": "Palestinian Territories",
    "PT": "Portugal", "PW": "Palau", "PY": "Paraguay", "QA": "Qatar", "RE": "Réunion", "RO": "Romania",
    "RS": "Serbia", "RU": "Russia", "RW": "Rwanda", "SA": "Saudi Arabia", "SB": "Solomon Islands",
    "SC": "Seychelles", "SD": "Sudan", "SE": "Sweden", "SG": "Singapore", "SH": "St. Helena", "SI": "Slovenia",
    "SJ": "Svalbard & Jan Mayen", "SK": "Slovakia", "SL": "Sierra Leone", "SM": "San Marino", "SN": "Senegal",
    "SO": "Somalia", "SR": "Suriname", "SS": "South Sudan", "ST": "São Tomé & Príncipe", "SV": "El Salvador",
    "SX": "Sint Maarten", "SY": "Syria", "SZ": "Eswatini", "TA": "Tristan da Cunha", "TC": "Turks & Caicos Islands",
    "TD": "Chad", "TF": "French Southern Territories", "TG": "Togo", "TH": "Thailand", "TJ": "Tajikistan",
    "TK": "Tokelau", "TL": "Timor-Leste", "TM": "Turkmenistan", "TN": "Tunisia", "TO": "Tonga", "TR": "Türkiye",
    "TT": "Trinidad & Tobago", "TV": "Tuvalu", "TW": "Taiwan", "TZ": "Tanzania", "UA": "Ukraine", "UG": "Uganda",
    "UM": "U.S. Outlying Islands", "US": "United States", "UY": "Uruguay", "UZ": "Uzbekistan", "VA": "Vatican City",
    "VC": "St. Vincent & Grenadines", "VE": "Venezuela", "VG": "British Virgin Islands", "VI": "U.S. Virgin Islands",
    "VN": "Vietnam", "VU": "Vanuatu", "WF": "Wallis & Futuna", "WS": "Samoa", "XK": "Kosovo", "YE": "Yemen",
    "YT": "Mayotte", "ZA": "South Africa", "ZM": "Zambia", "ZW": "Zimbabwe",
}
REGIONS_EN = {"US-TX": "Texas"}


def split(code: str) -> tuple[str, str]:
    """`IL` → ("IL", ""); `US-TX` → ("US", "Texas"), the region by the name the location database gives it;
    ("", "") for anything that is neither a country nor a region this module knows."""
    code = (code or "").strip().upper()
    if len(code) == 2 and code.isalpha() and code.isascii():
        return code, ""
    cc, _, sub = code.partition("-")
    region = REGIONS.get(cc, {}).get(sub, "")
    return (cc, region) if region else ("", "")


def valid(code: str) -> bool:
    """A home an office may name: a two-letter country, or a region of REGIONS (`US-TX`)."""
    return bool(split(code)[0])


def flag(cc: str) -> str:
    """The country's flag: its two letters as regional indicators. '' for anything that is not two letters."""
    cc = (cc or "").upper()
    if len(cc) != 2 or not cc.isalpha() or not cc.isascii():
        return ""
    return "".join(chr(0x1F1E6 + ord(c) - ord("A")) for c in cc)


def name(cc: str) -> str:
    """The country as the owner reads it: «🇿🇦 דרום אפריקה»; the code itself for one the table lacks. A region
    is its country and itself: «🇺🇸 ארצות הברית — טקסס»."""
    cc = (cc or "").upper()
    country, region = split(cc)
    if region:
        return f"{name(country)} — {REGIONS_HE.get(cc, region)}"
    return " ".join(x for x in (flag(cc), HE.get(cc, cc)) if x)


def name_en(cc: str) -> str:
    """`name` in English, for an English office's notices: «🇿🇦 South Africa», «🇺🇸 United States — Texas»."""
    cc = (cc or "").upper()
    country, region = split(cc)
    if region:
        return f"{name_en(country)} — {REGIONS_EN.get(cc, region)}"
    return " ".join(x for x in (flag(cc), EN.get(cc, cc)) if x)
