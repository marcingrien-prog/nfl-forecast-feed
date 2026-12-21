# Audyt błędnych faworytów — NFL, kolejka 15 sezonu 2026

Stan danych: 21.12.2026, 04:19 UTC. Zakres: zamrożony publiczny model, **nie** prywatny rejestr typów aplikacji Android. Publiczny raport: `public/performance.json` (rewizja 786483ba91f52ec5904c75a53448978246995e76). Prognozy pochodzą z archiwum `public/performance/forecasts.jsonl`, zapis 16.12.2026 o 19:26 UTC. Składowe i kontekst przedmeczowy: `public/forecast.json` w rewizji 62daec0b35b181ca385346c2cb1add55276082f0. Migawki składów: `public/intel/archive.json` w rewizji 7e7a7b16a60217b183cb07020c7322690d523524. Dane wynikowe: nflverse.

## Wynik

16 prognoz: 8 trafień, 5 porażek wskazanego faworyta, 1 remis, 2 oczekujące. Trafność na rozstrzygniętych: 8/13 = 61,54%. Brier 0,1970; MAE punktowe 6,79 na drużynę. Oba komponenty indywidualnie 8/13; ich rozbieżności: 1 trafienie każdego w dwóch rozstrzygniętych meczach. Wariant drive-efficiency: 9/13, Brier 0,19085, ale nadal 4 porażki; za mała próba do awansu. Inne badania QB/rynku nie mają rozliczonych wspólnych prognoz tej kolejki w scorecardzie.

## Pięć niepoprawnych wskazań

| Faworyt | Szansa | Prognoza pkt (faw.–rywal) | Wynik | Sygnały |
|---|---:|---:|---:|---|
| ARI | 50,36% | 23,28–23,32 | 14–35 | Elo 51,91%, sytuacyjny 47,50%, punktowy wskazywał NYJ, wariant drive 49,91% na ARI |
| TB | 71,55% | 25,14–18,25 | 20–32 | oba modele zgodne, sprzeczność oficjalnej dostępności QB NO i prognozowanej hierarchii, osłabienia TB |
| IND | 59,45% | 23,98–19,29 | 14–20 | odstęp komponentów 8,34 pp; rywal po zmianie LG, wariant drive tylko 55,15% na IND |
| CIN | 58,27% | 25,79–22,50 | 20–45 | oba modele zgodne, niewielka przewaga punktowa; CAR po 52 punktach w poprzednim meczu |
| WAS | 68,40% | 24,34–18,69 | 21–22 | brak widocznej sprzeczności komponentów; wszystkie badane warianty wskazały WAS |

### ARI–NYJ: wymuszony faworyt i niedoszacowana niepewność QB

Przed meczem znana była decyzja o drugim starcie Kedona Slovisa; wcześniejszy starter wracał po ograniczonych treningach. Wybór Arizona przy 50,36% nie był mocnym sygnałem. Po rozpoczęciu NYJ skutecznie bronili trzecich prób (ARI 4/14); Cardinals mieli dwa przechwyty, a Slovis doznał urazu i został zastąpiony. Pierwsze dwa elementy (niskie prawdopodobieństwo i sprzeczne modele, niewielka próba QB) są przedmeczowe; uraz w meczu i rezultat akcji nie są.

Źródła:
- [Arizona Cardinals, decyzja QB, 16.12](https://www.azcardinals.com/news/kedon-slovis-earns-second-start-at-qb-carson-beck-to-be-backup-against-jets)
- [New York Jets, relacja, 20.12](https://www.newyorkjets.com/news/jets-cardinals-nfl-game-recap-12-20-2026)
- [Reuters, relacja](https://www.reuters.com/sports/nfl/jets-score-first-27-points-while-pounding-cardinals--flm-2026-12-21/)

### TB–NO: priorytet, znane absencje i konflikt danych

Prognoza początkowa była zgodna w obu komponentach, ale zespół TB oficjalnie wykluczył Bucky'ego Irvinga, Antoine'a Winfielda Jr. i Justina Skule'a przed meczem. W migawce dzień przed meczem i w migawce oficjalnej NO nadal widniał Tyler Shough jako QB1, mimo iż był nieaktywny; Rattler miał za sobą 327 jardów podaniowych w poprzednim meczu. Archiwum oficjalne potwierdza konflikt `inactive_roles` na QB NO; nie oznacza on automatycznej zmiany szans w którąkolwiek stronę. Produkcyjny model nie ma ilościowej korekty tych informacji ani wiarygodnego stanu odmowy klasyfikacji po wykryciu konfliktu. Po meczu: NO odrobiło 11 pkt straty; Chase Young miał przechwyt i odzyskał dwie straty piłki, Baker Mayfield rzucił dwa przechwyty. To wyjaśnia część przebiegu, nie dowodzi że automatyczna korekta zmieniłaby wynik przed meczem.

Źródła:
- [TB, oficjalny raport kontuzji 18.12](https://www.buccaneers.com/news/buccaneers-saints-injury-report-dec-18-week-15-2026)
- [TB, zapowiedź z informacją o Rattlerze 14.12](https://www.buccaneers.com/news/next-game-new-orleans-saints-vs-tampa-bay-buccaneers-nfl-season-week-15-2026)
- [NO, relacja](https://www.neworleanssaints.com/news/tampa-bay-buccaneers-vs-new-orleans-saints-2026-week-15-game-recap)
- [Reuters, relacja](https://www.reuters.com/sports/nfl/big-plays-both-sides-boost-saints-win-over-bucs--flm-2026-12-20/)

### IND–TEN: niedoszacowany matchup i zmienność ofensywy

Już 18.10 TEN pokonało IND 26–20, z sześcioma sackami, trzema przejęciami piłki i zablokowanym puntem zakończonym przyłożeniem. Przed rewanżem istnieje sygnał do zbadania dopasowania pass protection do pass rush; pojedynczy H2H nie dowodzi trwałej przewagi. Migawka oficjalna odnotowała zmianę LG gospodarza (Zavala -> Skoronski). W rewanżu TEN wygrało 20–14, ograniczyło Jonathana Taylora do 16 jardów na 11 prób; Tony Pollard miał 143 jardy, Cam Ward 249 podaniowych. Główna prognoza zawyżyła dorobek IND o 9,98 pkt. Testować aktualne formy ataku biegowego, ochrony QB, obrony biegu i interakcje, nie blanketową regułę H2H.

Źródła:
- [TEN, zapowiedź 15.12](https://www.tennesseetitans.com/news/game-preview-titans-host-colts-in-week-15)
- [Reuters, relacja](https://www.reuters.com/sports/nfl/cam-ward-leads-titans-sweep-colts--flm-2026-12-20/)

### CIN–CAR: bieżąca forma i niepewność zdrowotna

Przed meczem oficjalne zestawienie NFL dawało CAR 27,8 punktu i 372,2 jarda ofensywnego średnio na mecz, wobec CIN 27,5 i 362,6. CAR zdobyło 52 pkt przeciw NO w kolejce 14. Joe Burrow uczestniczył w ograniczonym zakresie w treningach po urazie żeber, choć nie został oznaczony jako niedostępny. Po meczu Bryce Young uzyskał 340 jardów podaniowych i 4 przyłożenia. Model zaniżył liczbę punktów CAR o 22,50; CIN zdobyło o 5,79 mniej od prognozy. Dane uzasadniają test krótszej, skorygowanej siłą rywala formy ofensywy i stanu zdrowia QB, nie przypisanie porażki urazowi Burrowa bez dowodu.

Źródła:
- [NFL, oficjalne kapsuły przedmeczowe, str. 4](https://media.nfl.com/content/dam/communications/football-communications/2026/capsules/Week%2015%20Capsules.pdf#page=4)
- [CIN, raport urazów 18–19.12](https://www.bengals.com/news/week-15-2026-injury-report-panthers-bengals)
- [Reuters, relacja](https://www.reuters.com/sports/nfl/bryce-young-led-panthers-rout-bengals-clinch-nfc-south--flm-2026-12-20/)

### WAS–ATL: porażka minimalna; brak dowodu na błąd możliwy do wyeliminowania

Przed meczem WAS wygrało 5 z 7, ATL przegrało 6 z rzędu. ATL wygrało 22–21, zdobyło 400 jardów przy 277 WAS, a pod koniec spotkania skutecznie zdobyło przyłożenie na czwartej próbie i dwa punkty. Prognozowany margines WAS +5,65, faktyczny -1. Nie ma wystarczających dowodów, by przypisać tę porażkę konkretnemu przedmeczowemu błędowi. Nie stroimy modelu pod pojedynczą końcówkę.

Źródła:
- [ATL, zapowiedź 19.12](https://www.atlantafalcons.com/news/where-watch-atlanta-falcons-washington-commanders-stream-tv-radio)
- [ATL, relacja](https://www.atlantafalcons.com/news/game-breakdown-what-happened-in-falcons-vs-commanders)
- [ATL, centrum meczu](https://www.atlantafalcons.com/game-day/2026/reg-week15/falcons-at-commanders/)

## Decyzja badawcza — selektywność, nie obietnica braku porażek

| Minimalna szansa | Zwycięstwa | Porażki | Remisy | Trafność bez remisów |
|---:|---:|---:|---:|---:|
| 50% | 8 | 5 | 1 | 61,5% |
| 60% | 6 | 2 | 1 | 75,0% |
| 65% | 5 | 2 | 1 | 71,4% |
| 70% | 5 | 1 | 1 | 83,3% |
| 75% | 3 | 0 | 0 | 100,0% |
| 80% | 2 | 0 | 0 | 100,0% |

To analiza tej samej kolejki, bez wartości dowodowej dla wyboru najlepszego progu na przyszłość. Dla 3/3 dolna granica Wilsona 95% wynosi tylko 43,85%. Próg 70% przepuścił porażkę Tampa Bay; próg 75% zostawił zaledwie 3 z 14 zakończonych spotkań. Żadna reguła nie gwarantuje zwycięstw.

Nowy moduł `nfl_forecast.favorite_audit` pokazuje rozbieżności, brak danych i konflikt składu, wylicza wynik punktowy reszt, porównuje progi 50–85% oraz dodatkowy warunek zgodności modeli i kierunku punktów. Próg nie zmienia produkcji. Historyczna rekonstrukcja wymaga rocznych prognoz OOS; odtwarza wagę Elo/sytuacyjnego wyłącznie z lat wcześniejszych. Ocenia okres 2005–2018 i osobno 2019–2025. Traktować przedmeczowe sygnały jako hipotezy; bez zweryfikowanej chronologii nie dopisywać danych o absencjach do historii. Wybór reguł po obejrzeniu wyników wymaga nowej prospektywnej próby.

**Kolejne badania:** pełniejsza dostępność RB/WR/TE/OL/DEF z miarą udziału i jakości zastępstwa, korekta składu QB oraz stanu zdrowia, dynamiczna forma i matchup pass rush/pass protection, rozkłady krańcowe i kalibracja; porównywać na tych samych meczach, kontrolować odsetek pozostawionych typów, nie tylko trafność.

Moduł nie zmienia `public/forecast.json`, modeli ani aplikacji. Pole prywatnych typów aplikacji różni się potencjalnie od publicznego faworyta; przed pełnym audytem Androida potrzebny jest prawidłowo zamrożony lokalny rejestr. Wynik SPLOT nie jest niezależnym dowodem — modele mogą używać wspólnych danych. 


## Aktualizacja po zakończeniu DET–MIN

Początkowy raport rozliczał stan z 04:19 UTC. Nowszy wynik: Detroit 27, Minnesota 24. MIN miała 54,48% szans modelu (Elo 55,94%; sytuacyjny 51,78%), punktowo 22,95–22,06; wariant drive-efficiency wskazywał przeciwnie, 46,44% dla MIN. Przed spotkaniem w oficjalnej kapsule ligi DET miało 399,3 jarda ofensywnego i 45 sacków, a MIN 298,7 jarda ofensywnego oraz bardzo silną defensywę. Przedmeczowy raport Detroit opisywał słabą grę Cousinsa pod presją w poprzednim meczu. Po meczu relacja potwierdza przechwyt rozgrywającego Cousinsa w końcówce i zwycięstwo Detroit. Testować presję defensywy kontra ochronę QB oraz aktualną efektywność pod presją; nie opierać selekcji na samym H2H. Brak dowodu, że jedna zmiana modelu gwarantowałaby poprawne wskazanie.

- [NFL, kapsuły przedmeczowe, str. 15](https://media.nfl.com/content/dam/communications/football-communications/2026/capsules/Week%2015%20Capsules.pdf#page=15)
- [DET, analiza przedmeczowa 16.12](https://www.detroitlions.com/news/nfc-north-where-all-four-teams-stand-heading-into-week-15-gibbs-miller-williams-cousins)
- [Reuters, relacja](https://www.reuters.com/sports/nfl/interceptions-jahmyr-gibbs-2-tds-spark-lions-victory-over-vikings--flm-2026-12-21/)

Po dodaniu potwierdzonego wyniku MIN: 8/14 = 57,14% na rozstrzygniętych, 6 porażek, 1 remis i 1 spotkanie jeszcze oczekujące. Pierwotne dane w pliku pozostają opatrzone godziną, by nie nadpisywać stanu historycznego.

## Weryfikacja wielosezonowa

GitHub Actions [run 50776550240](https://github.com/marcingrien-prog/nfl-forecast-feed/actions/runs/50776550240) zakończył się sukcesem, odtwarzając 5455 prognoz OOS 2005–2025. W okresie 2019–2025 (1871 meczów): 50% próg 1183/1865 = 63,4%; 65% próg 565/760 = 74,3%; 75% 235/302 = 77,8%; 80% 117/148 = 79,1%; 85% 47/57 = 82,5%. Ostatni próg odrzuca 97% próby i nadal ma 10 porażek. Pełne porównanie dostępne w [scorecardzie JSON](favorite-risk-holdout-2019-2025.json). Zgodność modeli i przewidywanego marginesu pomaga lekko w grupie niskich szans, ale od 70% nie usunęła żadnego dodatkowego meczu z tej próby. To rekonstrukcja historii na dzisiejszych danych, nie wynik prospektywny. Nie promujemy progu do produkcji.

Uruchomiono drugie badanie: roczne uczenie korekty kalibracji oraz reszt punktowych ostatnich pięciu meczów (skorygowanych o pierwotne prognozy punktów), z odcięciem czasowym i buforem dla wcześniejszych spotkań. To eksperyment naprawiający niedoszacowaną aktualną formę, bez ingerencji w aplikację.
