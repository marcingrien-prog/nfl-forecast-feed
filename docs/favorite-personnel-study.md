# NFL · rozgrywający i ochrona podania

[Przebieg badania](https://github.com/marcingrien-prog/nfl-forecast-feed/actions/runs/50782798453) · [Kod](https://github.com/marcingrien-prog/nfl-forecast-feed/tree/cc10cbda9159185e105bafef8e3d885eef58beba) · [Wyniki i sumy kontrolne](./favorite-personnel-results.json)

## Decyzja

Pozostawiamy prognozy produkcyjne bez zmian. Łączna korekta poprawiła 79 błędów i zepsuła 65 trafień w latach 2019–2025. W pierwszych 14 kolejkach 2026 poprawiła 10 błędów kosztem 7 trafień. Wszystkie te zmiany dotyczyły meczów poniżej 70% w bazowej prognozie. Wśród mocnych faworytów praktyczny ranking tygodniowy przy 105 ostrzeżeniach wychwycił 30 porażek wobec 35 w modelu bazowym. Badanie porównuje modele na tych samych meczach. Każdą zmianę wskazania w rozstrzygniętym meczu klasyfikujemy jako naprawiony błąd albo utracone trafienie. W meczu rozstrzygniętym wskazanie zwycięzcy jednoznacznie określa przegranego. Osobno mierzymy, czy można przed meczem ostrzec o zagrożeniu porażką silnego faworyta.

## Wyniki

### Sezony 2019–2025

| Model | Trafienia | Błędy | Trafność | Naprawione | Utracone | Bilans | Naprawione ≥70% | Utracone ≥70% | Brier |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Publiczny model bazowy | 1183 | 682 | 63,43% | 0 | 0 | 0 | 0 | 0 | 0.22236 |
| Korekta QB | 1181 | 684 | 63,32% | 44 | 46 | -2 | 0 | 0 | 0.22196 |
| Linia i kontakt z QB | 1193 | 672 | 63,97% | 59 | 49 | 10 | 0 | 0 | 0.22315 |
| Korekta łączna | 1197 | 668 | 64,18% | 79 | 65 | 14 | 0 | 0 | 0.22271 |
| Samodzielny model akcji | 1147 | 718 | 61,50% | 183 | 219 | -36 | 2 | 5 | 0.22854 |
| Model bazowy i akcje | 1186 | 679 | 63,59% | 91 | 88 | 3 | 0 | 0 | 0.22188 |

### Sezon 2026, kolejki 1–14

| Model | Trafienia | Błędy | Trafność | Naprawione | Utracone | Bilans | Naprawione ≥70% | Utracone ≥70% | Brier |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Publiczny model bazowy | 135 | 72 | 65,22% | 0 | 0 | 0 | 0 | 0 | 0.20969 |
| Korekta QB | 138 | 69 | 66,67% | 7 | 4 | 3 | 0 | 0 | 0.20760 |
| Linia i kontakt z QB | 140 | 67 | 67,63% | 8 | 3 | 5 | 0 | 0 | 0.20850 |
| Korekta łączna | 138 | 69 | 66,67% | 10 | 7 | 3 | 0 | 0 | 0.20734 |
| Samodzielny model akcji | 127 | 80 | 61,35% | 23 | 31 | -8 | 0 | 2 | 0.22993 |
| Model bazowy i akcje | 133 | 74 | 64,25% | 12 | 14 | -2 | 0 | 0 | 0.21175 |

Remisy pominięto w trafności, zachowano w Brier jako 0,5. Niższy Brier oznacza lepszą jakość prawdopodobieństw. Próg 70% zawsze dotyczy modelu bazowego. Korekty QB i linii korzystają z bazowych szans. Wariant linii obejmuje rotację pięciu najczęściej grających liniowych, odsetek prób podaniowych z kontaktem lub sackiem po obu stronach piłki oraz ich interakcję. Nie da się przypisać wyniku wyłącznie liniowym.

Roczny bilans zmian wariantu linii względem bazowego wyniósł 2019 (-6), 2020 (+1), 2021 (+2), 2022 (+5), 2023 (+10), 2024 (-2), 2025 (0), 2026 (+5). Sezon 2026 obejmuje 14 kolejek. Przybliżony przedział 95% różnicy trafności w punktach procentowych wyniósł od -0,53 do 1,61 dla lat 2019–2025 i od -0,48 do 5,34 dla 2026. Losowano całe kolejki, 5000 powtórzeń, stałe wytrenowane prognozy. Zależności między kolejkami i wybór spośród kilku wariantów ograniczają wnioskowanie.

## Zmiana wyjściowego QB

Diagnoza retrospektywna porównuje rzeczywistego startera z ostatnim dostępnym starterem w tym sezonie. Faktyczny skład badanego meczu nie wpływa na prognozę tego spotkania. W grupie ≥70% w latach 2019–2025, gdy tylko faworyt zmienił QB, przegrał 14 z 27 razy. Model oczekiwał w tej grupie około 6 porażek (suma ryzyk 5,84). Gdy obaj starterzy pozostali bez zmian, faworyt przegrał 91 z 389 spotkań. Zmiana samego rywala to 18 porażek w 72 meczach.

Po wyłączeniu ostatniej kolejki każdego sezonu odnotowano 9/21 porażek przy zmianie wyłącznie u silnego faworyta. W ostatnich kolejkach wynik wyniósł 5/6. W pierwszych 14 kolejkach 2026 był tylko jeden taki mecz. To zależność opisowa. Nie kontroluje klasy rezerwowego, przyczyn zmiany i wszystkich innych absencji.

### Możliwość wykrycia zmiany przed meczem

| Sezon | Termin | Z aktualną hierarchią | Porównywalne występy drużyn | Wykryte zmiany | Wszystkie zmiany | Trafiony nowy QB | Fałszywe alarmy | Alarmy u faworyta ≥70% | Jego porażki przy alarmie |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 2025 | 24 h przed kolejką | 512 | 512 | 30 | 55 | 27 | 24 | 2 | 1 |
| 2025 | 90 min przed meczem | 512 | 512 | 30 | 55 | 28 | 22 | 2 | 1 |
| 2026 | 24 h przed kolejką | 384 | 384 | 28 | 45 | 22 | 13 | 4 | 2 |
| 2026 | 90 min przed meczem | 384 | 384 | 32 | 45 | 27 | 13 | 4 | 2 |

Łącznie w 2025 i w kolejkach 1–14 sezonu 2026 hierarchia dostępna 90 minut przed meczem wykryła 62 ze 100 zmian startera. Prawidłowo wskazała 55 zastępców. Dała 35 fałszywych alarmów. Spośród 6 ostrzeżeń u faworytów ≥70% trzy zakończyły się ich porażką. To zbyt mało, żeby na tej podstawie wycofywać wskazania.

Jedna drużyna w jednym meczu to jeden występ. Porównujemy pierwszy wybór z ostatniej dostępnej hierarchii ze starterem z ostatniego kwalifikującego się meczu. Odrzucamy hierarchie starsze niż 14 dni, niejednoznaczne i przyszłe. Wykryta zmiana oznacza trafną zapowiedź zmiany QB, nawet jeśli ostatecznie zagrał inny zastępca. Zestawienie silnych faworytów przy alarmie uwzględnia również przypadki zmiany QB u rywala. Hierarchia ma znacznik czasu i nie stanowi gwarancji występu.

## Dane i ograniczenia

- Model kadrowy uczony corocznie od 2016 na wcześniejszych sezonach. Regresja logistyczna z regularyzacją 10 koryguje bazowy logarytm szans. W obu fazach tożsamość rozgrywającego ustalana jest według tej samej reguły.
- Dane kadrowe tylko z wcześniejszych kolejek, przy założeniu 48 godzin na ich udostępnienie i zamknięciu prognozy 24 godziny przed pierwszym spotkaniem kolejki. Założenie opóźnienia nie gwarantuje historycznej dostępności każdego rekordu. Dane zrekonstruowano z obecnych plików. Prywatne typy aplikacji Android pozostają poza zakresem.
- Obie drużyny miały wcześniejsze dane NGS w 1748/1871 i 192/208 spotkaniach. Dla wcześniejszych par składów linii było to 1628/1871 i 176/208. Brak informacji traktowany neutralnie. Seria PFR odpowiada plikom używanym przez nflreadr. Pominięto równoległą wersję snap_counts_new.
- Alarmy tygodniowe przydzielono wśród faworytów ≥70%, zaokrąglając 20% ich liczby w każdej kolejce. Warianty porównano przy równej liczbie alarmów, bez znajomości wyników. Ranking obejmujący cały okres jest wyłącznie opisowy.
- Źródła z nflverse obejmują [Next Gen Stats](https://nflreadr.nflverse.com/reference/load_nextgen_stats.html), [PFR snap counts](https://nflreadr.nflverse.com/reference/load_snap_counts.html), [hierarchię składów](https://nflreadr.nflverse.com/articles/nflverse_data_schedule.html), terminarz i dane akcja po akcji. Pełne wyniki jednostkowe znajdują się w artefakcie GitHub Actions. Badanie nie modyfikuje głównej gałęzi.
