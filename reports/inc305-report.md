# INC-305 — Naprawa regresji

Przywrócono dodawanie zadań HIGH do highQueue_
oraz poprawiono zliczanie anulowanych zadań.

Po pierwszej poprawce test kolejki przeszedł,
a test statystyk nadal wykrywał błąd.

Po obu poprawkach:
- 171/171 testów Python przeszło.
- 11/11 testów CTest przeszło.
- Oba testy krytyczne przeszły po 10 razy.

Nie zmieniano testów ani ich oczekiwanych wyników.

Powtórzenia potwierdziły stabilność w badanych
przypadkach. Nie przeprowadzono dodatkowych testów
obciążeniowych ani analizy ThreadSanitizer.