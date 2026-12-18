"""Read only dated, team-specific NFL.com inactives. Never infer absence from a depth chart."""
import hashlib
import re
from datetime import datetime, timedelta
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

CLUBS = dict(item.split(':') for item in (
    'ARI:Cardinals ATL:Falcons BAL:Ravens BUF:Bills CAR:Panthers CHI:Bears CIN:Bengals '
    'CLE:Browns DAL:Cowboys DEN:Broncos DET:Lions GB:Packers HOU:Texans IND:Colts '
    'JAX:Jaguars KC:Chiefs LA:Rams LAC:Chargers LV:Raiders MIA:Dolphins MIN:Vikings '
    'NE:Patriots NO:Saints NYG:Giants NYJ:Jets PHI:Eagles PIT:Steelers SEA:Seahawks '
    'SF:49ers TB:Buccaneers TEN:Titans WAS:Commanders').split())
NEWS = 'https://www.nfl.com/news'

def allowed(url):
    p = urlsplit(url)
    return p.scheme == 'https' and p.netloc == 'www.nfl.com' and p.path.startswith('/news/')

def download(url):
    if url != NEWS and not allowed(url):
        raise ValueError('Unexpected URL')
    with urlopen(Request(url, headers={'User-Agent':'NFLForecastLab/1.0'}), timeout=12) as res:
        if res.url != NEWS and not allowed(res.url):
            raise ValueError('Invalid redirect')
        raw = res.read(4000001)
    if len(raw)>4000000:
        raise ValueError('Oversized article')
    return raw.decode('utf-8')

class Article(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self.dates, self.lines = set(), [], []
        self.tag = None
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag=='a' and a.get('href'):
            u=urljoin(NEWS,a['href']).split('?')[0]
            if allowed(u) and 'inactives' in u:self.links.add(u)
        if tag=='meta' and a.get('property')=='article:published_time':
            self.dates.append(a.get('content',''))
        if tag in ('h1','h2','h3','h4','li'):
            self.tag,self.parts=tag,[]
    def handle_data(self,data):
        if self.tag:self.parts.append(data)
    def handle_endtag(self,tag):
        if self.tag==tag:
            self.lines.append((tag,' '.join(''.join(self.parts).split())))
            self.tag=None

def parse(html,url,game,kick,now):
    if not allowed(url) or 'inactives' not in url or now>=kick:return None
    doc=Article()
    doc.feed(html)
    dates=doc.dates+re.findall(r'"datePublished"\s*:\s*"([^"]+)"',html)
    if not any(t=='h1' and 'inactives' in s.lower() for t,s in doc.lines):return None
    if not dates:return None
    published=datetime.fromisoformat(dates[0].replace('Z','+00:00'))
    if not published.tzinfo or not kick-timedelta(hours=26)<=published<=now:return None
    clubs=[game[k+'_team'] for k in ('away','home')]
    names={CLUBS[t].lower():t for t in clubs}
    lists={}
    current=None
    for tag,s in doc.lines:
        if tag.startswith('h'):
            current=names.get(s.lower().strip(':'))
            if current:lists[current]=[]
        elif current and tag=='li':
            if not re.fullmatch(r'[A-Z]{1,5}\s+.{2,80}',s):
                current=None
            else:lists[current].append(s)
    if not all(1<=len(lists.get(t,[]))<=12 for t in clubs):return None
    return dict(url=url,published_utc=published.isoformat(),sha256=hashlib.sha256(html.encode()).hexdigest(),
                counts={t:len(lists[t]) for t in clubs},entries=lists)

def articles():
    doc=Article()
    doc.feed(download(NEWS))
    for url in sorted(doc.links)[:8]:
        try:yield url,download(url)
        except (ValueError,OSError):continue
