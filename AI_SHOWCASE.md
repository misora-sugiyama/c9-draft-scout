# How I used JetBrains tools

## What I built

C9 Draft Scout is a League of Legends tool for coaches. It scouts an opponent before match day and helps pick by pick in the draft room, and it is built for Fearless Draft and the official GRID data.

## JetBrains tools I used

- PyCharm for the whole project. The five build steps, the Streamlit app and the tests are saved as run configurations, so the full pipeline runs from the toolbar. My first scripts that explored the GRID event files were also written in PyCharm, and they are kept in `scripts/explore`. I used its Git tools to share the project on GitHub.
- Junie for the test suite.

## The task I gave Junie

```
Add pytest tests for draft.py in a new tests/ folder. Cover:
1. The pro draft order: step 7 is B1 for the first pick team, and the second ban phase (steps 13 to 16) starts with the second pick team.
2. DraftState.window_after_now and window_until_last. For example, at B1 the opponent makes 2 picks and 0 bans before our next pick.
3. A game where the first pick team plays on red side (Riot's First Selection rule).
4. DraftState.unavailable ignores "(no ban)" and includes Fearless locks.
5. macro.counter_pick_value and draft.first_selection_advice on small hand-made DataFrames.
The tests must not need the GRID data. Add pytest to a requirements-dev.txt file and a PyCharm run configuration called "Tests". Run the tests and show me the results. If a test finds a bug, explain it before you change draft.py.
```

The project also has a `.junie/guidelines.md` file, so Junie knew the project rules before it started. For example, it must never commit GRID data, and in `draft.py` "blue" and "red" mean the draft order and not the map side.

## What happened

Junie wrote `tests/test_draft.py` and `tests/test_macro.py`, and it added `requirements-dev.txt` and a "Tests" run configuration. To make its tests pass, it also changed two methods in `draft.py`. My prompt said "at B1 the opponent makes 2 picks and 0 bans", and Junie read "at B1" as "after B1 is entered". So it started the draft window one step earlier than the app does.

What I did not expect was that Junie found the problem by itself. In its summary it wrote that the app calls these methods before our pick is entered, so its change would break the pick advice. Before B1 the method now returned (0, 0) instead of (2, 0). It did not change anything more and left the decision to me.

I checked the call in `app.py` and agreed with it. The tests were wrong, not the code. I sent a second prompt that asked Junie to revert both methods, rewrite the tests for the timing the app really uses (6 actions entered at B1, 7 at R1 and 18 at B5), and add one sentence to each docstring about when the method is called. After that, the only change left in `draft.py` was the two docstrings, and all 8 tests passed. I also replayed a real pro draft in the app to check that the advice at B1 still says the opponent makes 2 picks before our next pick.

The tests are in their own commit, "Add pytest tests (written with Junie)", so the history shows what Junie wrote.

## How I split the work

- Junie: the test suite. It is a well defined task, and the result is easy to check because each test either passes or fails.
- Me: reading every diff before keeping it, deciding which side was wrong when the tests and the code disagreed, and the League of Legends side of the project, such as the support rules and what a coach needs to see at each turn.
- I also used Claude (Anthropic) as a pair programmer for most of the analysis code and the app.

## What I learned

A passing test does not mean the code is right. When a test and the code disagree, an agent can make the code fit the test if it does not know how the code is used. In my case the problem was not the agent but my prompt. I wrote what the method should return, but not when it is called. Next time I will write the expected values in the same way the app calls the code.

Reading the diff was more important than reading the summary. Junie's summary was honest and even warned me about the regression, but the decision still had to come from me.
