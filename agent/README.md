# Agent

## Weight units

The agent always outputs weights in **lbs**. Any weight recorded in kg is converted
using the gym-equipment equivalence below, not the exact math (1 kg = 2.2046 lb).
Each kg plate or dumbbell maps to the lb plate or dumbbell that people treat as its
counterpart.

| kg    | lbs  |
|-------|------|
| 1.25  | 2.5  |
| 2.5   | 5    |
| 5     | 10   |
| 10    | 25   |
| 15    | 35   |
| 20    | 45   |
| 25    | 55   |

Weights not in the table: multiply by 2.2046 and round to the nearest 5 lbs.
