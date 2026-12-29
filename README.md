# NFL Forecast Feed

Publiczny plik prognoz NFL dla prywatnej aplikacji Android. Repozytorium zawiera kod automatycznej aktualizacji oraz `public/forecast.json` i `public/status.json`. Nie zawiera danych użytkownika, kodu aplikacji Android ani pełnego archiwum danych.

## Automatyczna aktualizacja

Workflow `.github/workflows/update-forecasts.yml` działa w poniedziałki, wtorki i piątki o 09:27 UTC oraz po ręcznym uruchomieniu. Pobiera publiczny harmonogram i play-by-play z [nflverse](https://github.com/nflverse/nflverse-data/releases), odtwarza dane treningowe i prognozy w chronologicznym porządku, a następnie aktualizuje tylko małe pliki JSON. Nie korzysta z komputera użytkownika ani z płatnego API. Właściciel repozytorium musi mieć włączone GitHub Actions oraz prawo `contents: write` dla workflow. Przed każdą aktualizacją repozytorium powinno być publiczne, aby standardowy runner pozostawał bezpłatny.

Adres feedu: `https://raw.githubusercontent.com/marcingrien-prog/nfl-forecast-feed/main/public/forecast.json`. Aplikacja ma go wpisanego domyślnie.

Schemat v2 zachowuje prognozy punktów i szans z v1 oraz dodaje `prob_home_elo` i `preweek_context`. Kontekst zawiera liczniki zagrywek ofensywy i defensywy z tygodni wcześniejszych niż prognozowana kolejka, wraz z jawnym `cutoff`. Są to opisowe profile drużyn, nie przyczynowe wyjaśnienia predykcji. Gdy brakuje próby, aplikacja nie wyświetla procentów jako wartości zerowych.

W sezonie regularnym parametr Elo jest wybierany przed sezonem na podstawie wyników wcześniejszych sezonów. Model sytuacyjny uczy się na danych wcześniejszych lat, a waga połączenia jego szansy z Elo jest dopasowana wyłącznie do prognoz historycznych uzyskanych poza próbą treningową. Plik JSON zawiera też `prob_home_situational` i `blend_weight_situational`, aby wynik był audytowalny. Przy zmianie danych źródłowych lub modelu należy ocenić wyniki ponownie.

Po sezonie regularnym workflow obsługuje także rundy `WC`, `DIV`, `CON` i `SB`, kiedy harmonogram nflverse zawiera już konkretne pary drużyn. Prognozę punktów wyznacza model trenowany wyłącznie na wcześniejszych sezonach REG. Szansa zwycięstwa wynika z rozkładów tych punktów; Elo pozostaje punktem odniesienia. Profile zagrywek w play-offach pochodzą z zakończonego sezonu regularnego. W backteście 243 meczów play-off 2005–2025 model punktowy uzyskał Brier 0,22634 dla zwycięzcy, a Elo 0,22785; to mała różnica na ograniczonej próbie. Super Bowl nie otrzymuje przewagi gospodarza, bo rozgrywa się na neutralnym stadionie.

## Ograniczenia

W trakcie offseason zachowuje ostatni plik prognoz i aktualizuje `status.json`. Gdy harmonogram play-off zawiera jeszcze miejsca bez wskazanych drużyn, workflow czeka na konkretne pary. Harmonogram GitHub Actions może się opóźniać; według dokumentacji GitHuba zadania planowane w publicznym repozytorium mogą wyłączyć się po 60 dniach bez aktywności. Regularne zmiany `status.json` mają utrzymać aktywność, ale nie są gwarancją wykonania. Należy okresowo sprawdzić historię workflow. Dane źródłowe mogą być korygowane po czasie, więc daty i SHA-256 źródeł są zapisywane przy prognozie.

PBP i inne dane nflverse są na ogół [CC BY 4.0](https://github.com/nflverse), a FTN ma CC BY-SA 4.0. Ten feed używa PBP i harmonogramu, nie FTN. Źródło: nflverse i Lee Sharpe; prognozy są przekształceniem tych danych.

## Równoległy test prognoz sezonu regularnego

Po publikacji `public/forecast.json` workflow uruchamia dwa warianty badawcze. Wariant punktowy łączy aktualną średnią punktów z oceną ofensywy i defensywy opartą na wynikach wcześniejszych tygodni. Wariant zwycięzcy koryguje bieżącą szansę na podstawie efektywności wcześniejszych serii ofensywnych po uwzględnieniu przeciwnika, czasu i pola. Aplikacja korzysta z głównego feedu.

Dodatkowo od pierwszej kolejki, którą można jeszcze zapisać przed rozpoczęciem spotkań, archiwum porównuje korektę QB z tą samą prognozą główną. Używa ostatniego znanego startera oraz jego formy z maksymalnie 16 występów względem QB z sześciu wcześniejszych spotkań drużyny. Odcięcie przypada 24 godziny przed pierwszym kickoffem kolejki. Jeżeli workflow startuje wcześniej, używa wcześniejszej godziny. W historii QB przyjmujemy konserwatywny bufor 12 godzin od rozpoczęcia wcześniejszego meczu. Do oszacowania wielkości korekty służą wyłącznie zakończone poprzednie sezony. Wariant wykorzystuje ten sam harmonogram i play-by-play, które workflow już pobiera.

Archiwum zapisuje także oczekiwaną łączną liczbę posiadań obu drużyn w regulaminowym czasie oraz średnią ligi z dwóch poprzednich sezonów do porównania. Model używa wcześniejszej liczby posiadań i tempa przy prowadzeniu, wyrównanym wyniku oraz odrabianiu strat. Rozliczenie MAE wymaga końcowego wyniku i kompletnego zapisu play-by-play z oznaczeniem końca meczu. Dogrywka jest pomijana. Ten eksperyment ocenia liczbę posiadań bez modyfikowania głównej prognozy punktów.

Dla spotkań wyrównanych, w których główna prognoza daje faworytowi najwyżej 55%, archiwum zapisuje też dwa dodatkowe prawdopodobieństwa. Pierwsze koryguje oceny Elo i modelu sytuacyjnego z uwzględnieniem gospodarza. Drugie szacuje historyczny błąd prognozy głównej wśród 80 meczów o podobnych cechach przedmeczowych. Uwzględnia skuteczność pierwszych dwóch prób, pozycję początku serii oraz formę poprzedniego QB. Zapis zawiera pięć najbliższych przykładów dla audytu i znacznik rozbieżności Elo z modelem sytuacyjnym. Oba warianty trenują wyłącznie na wcześniejszych sezonach. Ponadto dane dla rozgrywanej kolejki są ograniczone do tego, co wiadomo najpóźniej 24 godziny przed jej pierwszym meczem. Jeśli workflow ruszy wcześniej, obowiązuje wcześniejsza godzina.

Sekcja `balanced` w scorecardzie zawiera Brier, log loss, trafione typy i liczbę typów na dokładnie tych samych meczach. Wyniki są dostępne dla wszystkich zapisanych spotkań wyrównanych oraz osobno dla rozbieżności modeli. Prognoza 50/50 liczy się do metryk prawdopodobieństwa i nie ma przypisanego typu. Kolejki zapisane przed dodaniem wariantów zachowują swój pierwotny zapis.

Sekcja `market` porównuje główny model, prawdopodobieństwa rynkowe i mieszankę 75% modelu z 25% rynku. Kursy na zwycięstwo obu stron pochodzą z tej samej migawki harmonogramu nflverse, której użyto do prognozy. Model przelicza je na prawdopodobieństwa i dzieli przez ich sumę, aby usunąć łączny narzut. Archiwum przechowuje tylko obliczone prawdopodobieństwa i godzinę pobrania migawki, bez surowych kursów. Godzina pobrania nie określa czasu wystawienia kursu.

Porównanie pokazuje pokrycie danych i ocenia trzy warianty na tej samej grupie zakończonych, rozstrzygniętych meczów. Zakresy obejmują całą kolejkę i mecze wyrównane według głównego modelu. Brak jednej strony rynku lub niepoprawne wartości wyłączają mecz z oceny obu wariantów rynkowych. Wpisy powstają tylko przy pierwszym zapisie kolejki przed jej pierwszym meczem. Dane widoczne w aplikacji pochodzą nadal z niezależnego modelu.

Dodatkowy wariant `model_on_market` używa 75% rynku i 25% modelu. W scorecardzie porównujemy go z samym rynkiem na tych samych meczach, także w wyrównanych spotkaniach z rozbieżnym faworytem. Obie wagi są stałe na potrzeby testu i nie korzystają z dopasowania na historycznych kursach o nieznanym czasie kwotowania.

Archiwum QB może też zapisać osobną prognozę używającą datowanej hierarchii nflverse. Przy rozbieżności QB1 z poprzednim starterem używa stałych wag 63%, 29% i 8% dla scenariuszy z QB1, poprzednim starterem i neutralną korektą. Wagi zaokrąglono z historycznego pilota identyfikacji starterów i zamrożono przed oceną nowych spotkań. Jeśli źródło jest niedostępne, pozostałe eksperymenty działają według dotychczasowych zasad. Scorecard zestawia warianty na wspólnych meczach z hierarchią i osobno przy różnicy między wskazaniami startera.

Sekcja `points.paired` rozlicza błąd sumy i różnicy punktów oraz liczy dokładne wyniki po zaokrągleniu. Decyzję o zmianie modelu punktów opieramy przede wszystkim na MAE na drużynę, CRPS i pokryciu przedziałów, z weryfikacją sumy i różnicy. Jeden dobry tydzień ani liczba trafionych wyników co do punktu nie wystarczają do zastąpienia głównej prognozy.

`quarterback` w scorecardzie ocenia wyłącznie sparowane prognozy zapisane razem z korektą i osobno pokazuje wyniki, gdy oceniono obu starterów. Starsze kolejki pozostają w archiwum bez korekty. Przy braku oceny zawodnika nie korygujemy szans przez jego stronę boiska. Korekta nie zmienia głównej prognozy ani plików używanych przez aplikację.

`public/experiments/shadow-v1/forecasts.jsonl` zawiera pierwszy zapis porównawczy dla każdego meczu. Prognozy obu wariantów i wartości odniesienia zapisujemy razem przed pierwszym zaplanowanym kickoffem kolejki. Po odcięciu kolejka bez zapisu nie trafia do badania. Źródła i rewizję kodu można odtworzyć po zapisanych identyfikatorach. Ewentualna zmiana algorytmu porównania powinna rozpocząć osobną serię wyników.

`public/experiments/shadow-v1/scorecard.json` ocenia pary po pojawieniu się wyników w harmonogramie. MAE opisuje błąd punktów na drużynę, CRPS ocenia rozkłady normalne, a osobne metryki opisują pokrycie i szerokość przedziałów 80%. Brier i log loss oceniają prawdopodobieństwa, a odsetek poprawnych typów uwzględnia mecze rozstrzygnięte. Porównanie ma sens na wspólnych meczach i po zebraniu kilku pełnych kolejek. Gdy nie ma jeszcze rozegranych spotkań z zapisaną prognozą, wynik porównania pozostaje pusty.

## Analiza przedmeczowa

Prognozy REG mogą zawierać obiekt `analysis` w tym samym rekordzie co prognoza meczu. Uzasadnienie generuje kod na podstawie ratingów Elo i wpływu grup cech na składową sytuacyjną przy ustalonym Elo i średnich profilach jako punkcie odniesienia. Pole `watch` opisuje zestawienie ataku z obroną, gdy próbka z wcześniejszych tygodni jest wystarczająca. Ten opis nie jest oddzielną prognozą przebiegu meczu.

Plik `editorial_context.json` jest listą krótkich, ręcznie zweryfikowanych informacji. Każdy wpis podaje źródło, datę publikacji i datę weryfikacji. Wpisy dołącza się tylko po dacie weryfikacji i przed kickoffem. Żaden wpis nie jest wejściem modelu. Starsze aplikacje ignorują opcjonalne pole `analysis`.

## Skuteczność prognoz

`public/performance.json` udostępnia rozliczenia pojedynczych meczów oraz podsumowania obejmujące całą próbę i poszczególne sezony. Archiwum w `public/performance/forecasts.jsonl` zachowuje pierwszy zapis danej kolejki sezonu regularnego sprzed pierwszego kickoffu. Początkowa próbka obejmuje prognozy głównego modelu zachowane wcześniej w archiwum eksperymentu. Archiwalne backtesty nie są publikowane w tym raporcie.

Trafiony typ to zwycięstwo drużyny z prawdopodobieństwem powyżej 50%. Remis i prognoza dokładnie 50% są wyłączane z odsetka trafionych typów. Brier obejmuje wszystkie rozliczone spotkania i używa 0,5 jako wyniku dla remisu. MAE opisuje przeciętną różnicę między prognozowaną liczbą punktów i wynikiem na drużynę.

Raport rozlicza również składowe Elo i model sytuacyjny, jeśli obie lub jedna były dostępne przy zapisie prognozy. Podsumowanie skuteczności składowych porównuje mecze, w których obie wskazały faworyta, a mecz zakończył się bez remisu. Osobny licznik obejmuje rozbieżne typy obu modeli. Pierwsze 16 rekordów uzupełniono z przypiętej rewizji feedu opublikowanej przed kolejką. Zachowano oryginalną prognozę aplikacji.



## Rozliczenia i wstępne prognozy

Archiwum wyniku bazowego zapisuje identyczny zestaw składowych niezależnie od kolejności zadań. Przy uzupełnianiu historycznych porównań wymagane są zgodne dane źródłowe, prawdopodobieństwo i udokumentowana wersja sprzed rozpoczęcia kolejki. Pliki w `component_seeds/` zawierają też prognozy punktów do weryfikacji. Historia typów pozostaje bez zmian.

Sezon regularny jest zamykany całymi kolejkami. W play-offach obowiązuje osobne odcięcie dla każdego spotkania z potwierdzoną parą i czasem rozpoczęcia. Raport dodaje `kickoff_utc`, `game_type` i sekcję `phases`. Wpis zarejestrowany dopiero po skorygowanym czasie startu nie wchodzi do statystyk.

Pole `provisional` sygnalizuje brak wcześniejszych wyników lub plików akcji. Harmonogram ponawia kontrolę także w tym samym dniu. Testy offline uruchamia polecenie `python -B -m unittest discover`.
