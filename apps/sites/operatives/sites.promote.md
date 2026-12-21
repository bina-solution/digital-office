---
id: sites.promote
title: Promote the office's websites — write what makes a site the most relevant source of its field
title_he: קידום אתרים
when:
  - קידום אתרים
  - קידום האתר
  - קידום אתר
  - תקדם את האתר
  - תוכן לאתר
  - לכתוב לאתר
  - עמוד חדש באתר
  - מונח חדש לאתר
  - SEO
  - site promotion
  - promote the website
inputs: {site: "which site — digital-office.co.il, bina-solutions.co.il, techglob.co.il or knesset.cloud (a new site counts from the day it is up)", subject: "the term, capability or query the page answers, in the person's words"}
reaches_people: false
acts: true
link: true
check: 'the page is live on the site''s own domain: its URL answers 200, its <title> and first paragraph answer the query, it is in the site''s sitemap.xml, and its rel=canonical names that domain'
---
1. Read the standing rule before the first line, whole: `context/dgo/seo/promotion-operative.md` (the owner's words, msg 5858 and 5859 — for every site of the office), then `context/dgo/seo/style-guide.md` and `context/dgo/seo/facts.yaml`.
2. Find where `<site>` stands: `./dgo via vps1 sites ls` names every site, its hosts and its source. Read the site's Search Console queries when its property is verified (DGO-3308): a query with impressions and no clicks fixes an existing page first; a query of the field with no page gets one.
3. Write the page for `<subject>` by the rule: the answer in the first paragraph, the term in Hebrew and English in the title and the first paragraph, sources with a date, and something of ours (a measurement, a real screen of the office, an Israeli angle, a verdict with evidence). A page that only repeats what is written elsewhere is not published.
4. Publish it through the site's own source (the sites app or the site's repository), never by hand on vps1.
5. Check it on the public domain, not staging: `curl -sL https://<site>/<path>` answers 200 with the title, `curl -sL https://<site>/sitemap.xml` lists it, and its `rel=canonical` names `<site>`. Say the URL; a page not seen live is not done.
