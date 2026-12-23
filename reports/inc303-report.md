# INC-303 — Regresja statystyk

Test `statistics_test` zakończył się błędem w linii 39.
Warunek `statistics.failed() == 1` nie został spełniony.

## Przyczyna

W metodzie `Statistics::recordCancelled()` w pliku
`src/statistics.cpp` zwiększany jest licznik `failed_`
zamiast `cancelled_`.

## Wyniki analizy kodu

| Licznik | Oczekiwany | Po regresji |
|---|---|---|
| completed | 1 | 1 |
| failed | 1 | 2 |
| cancelled | 1 | 0 |
| timedOut | 1 | 1 |
| finishedJobs | 4 | 4 |

Średni czas oczekiwania wynosi 25 ms,
a wykonania 250 ms. Zmiana nie wpływa na ich obliczanie.

## Wnioski

Anulowane zadania są błędnie zliczane jako nieudane.
Test chroni poprawność przypisywania zadań do ich
stanów końcowych.

Agent poprawnie wskazał przyczynę, ale błędnie powiązał
problem z zamykaniem kolejki. Raport został odrzucony
z powodu braku wymaganej sekcji Risks.