---
id: news.search
title: Search the news, what was published and the web for a subject
title_he: חיפוש נושא בחדשות, בפרסומים וברשת
when:
  - תחפש ברשת
  - תחפש באינטרנט
  - חפש בענן הכנסת
  - תביא לי חדשות על
  - מה החדשות האחרונות על
  - מה פורסם בחדשות על
  - מה אומרים בחדשות על
  - search the web for
  - what is in the news about
inputs: {q: "the subject, in the person's own words, without «תחפש» and «חדשות על»"}
reaches_people: false
link: false
check: 'numbered results, each with its source and its address, then a line that counts them'
---
1. Only a public subject. A client, a document, a task or a file of the office is `./dgo search find`, and a private person's details are never searched here: what the index does not hold is asked of engines outside.
2. ONE bash command, exactly these three lines, the subject on its own:
```
./dgo knesset-cloud search - -n 8 <<'Q'
<q>
Q
```
3. Answer the question itself from the results, in a few lines, and give the link of each one you used. Say when it was published: today's before last week's. A headline is what its source claims: name the source, and where two differ say so.
4. Few results, or none that answer: once more with `--web` after `-n 8`, or with fewer words. Then say what was not found; never fill it in from memory as if it were found.
5. «הרשת לא ענתה»: give what there is, and say that the web did not answer now.
