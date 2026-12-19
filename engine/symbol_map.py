"""Font-specific mappings verified against the Adobe names of the legacy Symbol font."""
_PAIRS = """
22:2200 24:2203 28:0028 29:0029 2A:2217 2B:002B 2D:2212 2F:002F
3C:003C 3D:003D 3E:003E 44:2206 46:03A6 47:0393 5B:005B 5D:005D
61:03B1 62:03B2 64:03B4 65:03B5 66:03C6 67:03B3 68:03B7 6A:03D5
6C:03BB 6D:00B5 70:03C0 72:03C1 74:03C4 77:03C9 78:03BE 79:03C8
7B:007B 7D:007D A2:2032 A3:2264 A5:221E AB:2194 AE:2192 AF:2193
B1:00B1 B2:2033 B3:2265 B4:00D7 B6:2202 B9:2260 BA:2261
C4:2297 C5:2295 C8:222A CC:2282 CE:2208 D7:22C5 D9:2227
DB:21D4 DE:21D2 E5:2211 F2:222B
"""
_SYMBOL = {0xF000+int(a,16): chr(int(b,16)) for a,b in (s.split(":") for s in _PAIRS.split())}

def map_symbol(font, char):
    code=ord(char)
    family=font.rsplit("+",1)[-1].casefold()
    if family in ("symbol","symbolmt","symbol-mt"):
        return _SYMBOL.get(code,char)
    if family in ("euclidextra","mt-extra","mtextra") and code==0xf04b:
        return "…"
    if family in ("mt-extra","mtextra") and code==0xf04c:
        return "⋯"
    return char
