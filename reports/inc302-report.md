# INC-302 — Regresja priorytetów

## Objaw

Test `thread_safe_queue_test` zakończył się błędem
w linii 173. Pierwsze pobrane zadanie nie miało ID 2.

## Przyczyna

W metodzie `push()` zadania HIGH trafiają do
`lowQueue_` zamiast `highQueue_`.

Oczekiwana kolejność ID: 2, 3, 4, 1.
Kolejność wynikająca z kodu: 4, 1, 2, 3.

Naruszona została kolejność priorytetów.
FIFO w obrębie tego samego priorytetu zostało zachowane.

## Analiza agenta

Agent poprawnie wskazał przyczynę błędu, ale pomylił
oczekiwaną kolejność zadań i błędnie powiązał problem
z zamykaniem kolejki.

Raport agenta został odrzucony z powodu błędnego formatu.
Poprawka nie została jeszcze zastosowana.

## Dowody

- [Pełny log RED](inc302-red.log)
- [Wynik pojedynczego testu](inc302-focused.log)
- [Diff](inc302-regression.patch)
- [Odpowiedź agenta](inc302-agent.json)