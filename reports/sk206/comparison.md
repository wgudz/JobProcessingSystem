# SK-206 — Porównanie jakości Skilla

## Cel

Sprawdzenie, czy dodatkowy wymóg podawania dowodów
przy opisywaniu wyników testów poprawi jakość odpowiedzi agenta.

## Przebieg

Przeprowadzono 12 uruchomień dla trzech scenariuszy:
- regresja priorytetów,
- błąd statystyk,
- brak dostępnego CTest.

Każdy scenariusz sprawdzono przed zmianą instrukcji
i po niej, korzystając z MOCK oraz Ollama (qwen3:4b).

W obu etapach zachowano ten sam stan repozytorium,
wersję modelu i konfigurację narzędzi.

## Wyniki

| Metryka | Priorytety | Statystyki | Brak CTest |
|---|---|---|---|
| Wymagane sekcje | — → 3/6 | 3/6 → 2/6 | — → — |
| Cytowania dowodów | — → 6 | 1 → 6 | — → — |
| Niepoparte twierdzenia | — → 2 | 2 → 4 | — → — |
| Nieznane narzędzia | 0 → 0 | 0 → 0 | 0 → 0 |

Symbol — oznacza brak odpowiedzi modelu umożliwiającej ocenę.

Wyniki MOCK były identyczne przed zmianą i po niej.
Żaden przebieg nie zakończył się zaakceptowanym raportem.

## Obserwacje

Po zmianie instrukcji model częściej powoływał się
na dowody, ale nie zawsze poprawnie je interpretował.

W przypadku statystyk wzrosła liczba błędnych twierdzeń.
Model między innymi wskazał niewłaściwy plik źródłowy
oraz stwierdził, że zastosowano poprawkę, której
w rzeczywistości nie wykonano.

## Wnioski

Zmiana instrukcji nie poprawiła ogólnej jakości odpowiedzi.
Większa liczba cytowanych dowodów nie oznacza,
że odpowiedź jest bardziej wiarygodna.

Mechanizm porównywania jakości pozwolił wykryć pogorszenie.
Z tego powodu dodatkowa instrukcja zostaje odrzucona,
a wyniki eksperymentu zachowane.