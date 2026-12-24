---
id: news.status
title: The news collection — how many articles and sources, when it last ran, and which sources did not answer
title_he: מצב איסוף החדשות
when:
  - מה מצב איסוף החדשות
  - מתי נאספו חדשות לאחרונה
  - כמה כתבות יש בזרימת חדשות
  - אילו מקורות לא ענו
  - newsflow status
  - news collection status
inputs: {}
reaches_people: false
link: false
check: 'the counts of articles, sources and categories; the last run with its start and end and how many it added; then the sources that did not answer, or that none failed'
---
1. `./dgo newsflow status` — read only.
2. Line one: the version and the counts of articles, sources and categories, as they are.
3. `last run` gives the start and the end in UTC and `added N`. `added 0` is not a failure: a pass reaches part of the sources.
4. `sources that did not answer:` names them, or says `none`. Say the names as written.
5. `not reached in this pass` is how many sources wait for their turn (a full cycle is 4–5 passes). Never call those failed.
6. This only reads. Asked to collect now, say that this only read and nothing was started.
