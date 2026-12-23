# INC-304 — Dwie jednoczesne regresje

Po wprowadzeniu obu regresji 9 z 11 testów
zakończyło się poprawnie. ACCEPTANCE_RED=PASS.

## Regresja priorytetów

Test thread_safe_queue_test wykrył błędną kolejność
zadań. W thread_safe_queue.h zadania HIGH trafiają
do lowQueue_ zamiast highQueue_.

Oczekiwana kolejność ID: 2, 3, 4, 1.
Kolejność wynikająca z kodu: 4, 1, 2, 3.

## Regresja statystyk

Test statistics_test wykrył nieprawidłowy licznik failed.
W src/statistics.cpp metoda recordCancelled()
zwiększa failed_ zamiast cancelled_.

Z analizy kodu wynika, że failed wynosi 2 zamiast 1,
a cancelled 0 zamiast 1.

Obie awarie mają niezależne przyczyny.

## Porównanie agenta

| Parametr | 3 kroki | 14 kroków |
|---|---|---|
| Wykorzystane kroki | 3 | 3 |
| Wywołania narzędzi | 1 | 0 |
| Rozpoznane przyczyny | 0 | 0 |
| Status | COMPLETED | BLOCKED |

Agent z małym limitem wskazał zmienione pliki,
ale błędnie stwierdził brak uprawnień do wykonania testów.
Podejrzenie race condition nie zostało potwierdzone.
Wymagałoby sprawdzenia synchronizacji w kodzie.

Agent z większym limitem nie zebrał dowodów.

## Wnioski

Żaden z przebiegów nie wykazał obu przyczyn.
Zwiększenie limitu kroków nie poprawiło wyniku
w tym eksperymencie.

Przyczyny ustalono samodzielnie na podstawie
testów, kodu źródłowego i git diff.