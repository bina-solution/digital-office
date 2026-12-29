---
id: phone.order
title: Fill a cart at Rami Levy (or another shop's app) on the phone
title_he: הזמנה ברמי לוי בטלפון
when:
  - תזמין ברמי לוי
  - תוסיף לעגלה ברמי לוי
  - תוסיף חלב להזמנה
  - order groceries at Rami Levy
  - add to the cart on the phone
inputs: {items: "each product as the person said it, with how many (one, when not said)"}
reaches_people: false
acts: true
herd: true
check: '`read` shows the cart open, with a line for every product that was added'
---
1. `./dgo phone open com.superup.ramilevy`, then `./dgo phone read`. A sign-in, an address or a delivery-time question: stop and ask the person — those are theirs. Another shop: its package from `./dgo phone apps`.
2. For each product: `tap` the search field, `./dgo phone type "$(cat <<'Q'` , the product on its own line, `Q` , `)"`, then `read`. Take the row whose name fits the words. Several that fit and differ in brand, size or price: ask once, for all the products together, with the price of each. None: say so and go on; never put another product in its place unasked.
3. `tap` that row's «הוספה» or «+», once for each unit, and `read` after every tap: the count on the row must grow by one. A count that did not move is read again before a second tap, or two arrive.
4. Open the cart and `read` it. Give the person its lines, each with its amount and price, and the total as written there.
5. Stop there. Never tap «לתשלום», «סיום הזמנה», «שלח הזמנה», or a card: the person pays, on the phone, by their own hand — also when they said «תזמין».
