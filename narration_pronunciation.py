"""Spoken currency forms only; source documents and editorial text stay intact."""
import re
from decimal import Decimal

VERSION='za-rand-v1'
SMALL='zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'.split()
TENS=['','','twenty','thirty','forty','fifty','sixty','seventy','eighty','ninety']

def cardinal(n):
    if n<20:return SMALL[n]
    if n<100:return TENS[n//10]+(' '+SMALL[n%10] if n%10 else '')
    if n<1000:return SMALL[n//100]+' hundred'+(' and '+cardinal(n%100) if n%100 else '')
    for value,label in ((10**12,'trillion'),(10**9,'billion'),(10**6,'million'),(1000,'thousand')):
        if n>=value:return cardinal(n//value)+' '+label+(' '+cardinal(n%value) if n%value else '')

AMOUNT=re.compile(r'(?<![\w])R\s*(\d+(?:[ ,\u00a0\u202f]\d{3})*(?:[.,]\d{1,2})?)(?:\s+(thousand|million|billion|trillion))?(?!\w|[.,]\d)',re.I)

def spoken_currency(text):
    def replace(match):
        # R21 can also identify a road. Preserve explicit road/route references.
        nearby=text[max(0,match.start()-24):match.start()].lower()
        following=text[match.end():match.end()+12].lower()
        if re.search(r'(?:road|route|highway|along|on the)\s*$',nearby) or re.match(r'\s+(?:road|route|highway)\b',following):return match.group(0)
        raw=re.sub(r'[ \u00a0\u202f]','',match.group(1));scale=match.group(2)
        if ',' in raw:
            if re.fullmatch(r'\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?',raw):raw=raw.replace(',','')
            elif '.' not in raw:raw=raw.replace(',','.')
            else:return match.group(0)
        value=Decimal(raw)
        if value>=Decimal(10)**15:return match.group(0)
        whole=int(value)
        if scale:
            fraction=raw.partition('.')[2]
            number=cardinal(whole)+(' point '+' '.join(SMALL[int(c)] for c in fraction) if fraction else '')
            return number+' '+scale.lower()+' rand'
        cents=int((value-whole)*100)
        return cardinal(whole)+(' rand' if whole!=1 else ' rand')+(' and '+cardinal(cents)+(' cent' if cents==1 else ' cents') if cents else '')
    return AMOUNT.sub(replace,str(text))
