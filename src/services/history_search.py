"""Score local titles without opening any media files."""
import re
import unicodedata


_words=re.compile(r'[^\W_]+')
_turkish=str.maketrans('ıöçşüğ','iocsug')


def fold(text):
    text=text.casefold()
    if not text.isascii():
        text=text.translate(_turkish).replace('i\u0307','i')
        if not text.isascii():
            text=''.join(c for c in unicodedata.normalize('NFKD',text) if not unicodedata.combining(c))
    return ' '.join(_words.findall(text))


def near(a,b):
    if abs(len(a)-len(b))>1 or min(len(a),len(b))<3:return False
    if len(a)>len(b):a,b=b,a
    for i,(x,y) in enumerate(zip(a,b)):
        if x!=y:
            if len(a)<len(b):return a[i:]==b[i+1:]
            return a[i+1:]==b[i+1:] or (a[i:i+2]==b[i:i+2][::-1] and a[i+2:]==b[i+2:])
    return True


def rank(row, query, tokens):
    title=fold(row['title'])
    if query==title:return 5
    if query in title:return 4
    if query.replace(' ','') in title.replace(' ',''):return 3
    if query in row['url'].casefold():return 2
    words=title.split()
    score=2
    for token in tokens:
        if token in title:continue
        if not any(near(token,w) for w in words):return 0
        score=1
    return score
