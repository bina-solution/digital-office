# skycity — «סקיי סיטי», the DGO as a world you walk through (DGO-4560)

A phone opens it and stands in a building: Azaria at the reception, a desk for every conversation that works now, the
group's table, a hall where the ended ones rest, a place for whoever is on the sites, and Cloud Boulevard, above the real Tel Aviv.

## How it is made

- **The visitor's device draws everything** (three.js, WebGL 2, MIT). The server only hands out files.
- `static/world/kit.js` materials (boards and tiles laid out in code; their grain is a photograph, `static/photo/`, CC0:
  `tools/bake_photos.py`), the builder that joins parts into one draw a material, and the ground.
- `hall.js` the building: `PLACES` (where a tap takes you), `DESKS`, `GROUP`, by the published plan of the real place. No photograph,
  logo or name of theirs is in it, and none may be added.
- `city.js` the slab and its earth, the street, the free plots, the sky, the clouds, and Tel Aviv from `static/baked/`
  (never a folder named `data/`: the public copy holds back every one of them, wherever it is).
- `apps.js` the apps' hall (DGO-4690): a desk for every app of the herd, from `herd` in `/api/world`; the app itself opens on the desk one
  sits down to. **No app is named here.** `icons.js` a copy of the shared glyphs (G27).
- `active.js`, `active.py` who is at an app now, a plate over its desk (DGO-4678): Azaria by the verb he ran (`dgo <app> …`, ten minutes), a person
  by what his own page says is open (`at=` of `/api/world`), here and in the console round it (`open` of `bina:tiles`).
- `tower.js` under the slab (DGO-4691): a floor an app, the lift, and how high the city hangs for them (`height`).
- **Building** (DGO-4701): `pieces.js` the catalogue, the core's own things; an app draws none, it says on which of them its page stands.
  `build.js` the two places one builds in (a floor, and the city with the DGO), one draw a material whatever is put there, and the hand.
  `workshop.js` the screen of whoever builds, the button «לבנות כאן». `built.py` keeps a place as one file with a version
  (`data/skycity/built`, `GET|PUT /api/built`): who saves over a newer one is refused with what stands. A floor nobody touched is
  `plain()`, and those are pieces too. **What an app gives of its own**: `GET /.well-known/world.json` in the app, `{"schema": "world.v1",
  "pieces": [{"id", "he", "en", "on": "wall", "path": "/week"}]}` (`giving.py`); with none it still has its desk, wall, stand, tablet, laptop and sign.
- **What is so now with an app's things** (DGO-4674): `"now": "/its/path"` in its world.json, and there `{"now": {"<id>": {"s": "ok|look|off|quiet", "he", "en"}}}`
  (`standing.py`, `GET /api/now?app=`), asked only while somebody is on its floor. `stations.js` draws it: the pieces `book` and `rack` on their own face, any other on a plate over it.
- **What the DGO has, on the bar** (DGO-4796): `"tanks": "/.well-known/world-tanks.json"` in an app's world.json, and there its groups (their shape: `tanks.py`,
  `GET /api/tanks`). `tanks.js` stands them: as large as the thing, as full as it is taken. The app in charge measures; here no computer and no provider is named.
- `azaria.js` Azaria in the body: `POSES` (and the chat's loops, `lineman.js`), `Crew` (all who move, two draws), `crowd` (who rest),
  `way` (the paths). `mien.js` moves him by what is said (DGO-4582): the chat's own reader and movements, `static/body*.js`, **copies
  of `apps/azaria/web/`, never edited here**.
- `bubble.js` he is talked to in the console's own «עזריה בבועה» (DGO-4648; app.js WORLD, azaria-bubble.js `over`): asked for by message, never drawn
  here; `orderOf` is what he does on his feet (`errand` in main.js). `talk.py` and the card are for a page that stands alone.
- `pause.js` a short rest (DGO-4663): who has just finished (`paused` in `/api/world`, `SHORT` seconds) sits on the sofas by the desks and
  goes back to a desk when his conversation goes on; and the telephone in the hand of whoever walks or sits here, with his own last lines.
- `leave.js` the two doors of the rest hall (DGO-4668), cut out of its wall as it is drawn (`hall.js` keeps its baked light): whoever is deleted
  walks out of the north one on a plank over the island's edge and jumps; whoever is archived goes in at the south one, and there every archived
  conversation is a box (`/api/boxes`) with its card and the way out (`/api/out`, Azaria's `unarchive`). Who left is said by `Gone` in `app.py`
  (`left`, `boxed`, `boxed_rev` of `/api/world`), once each; many missing at once is an agent that starts again, and nobody jumps for it.
- `lies.js` what lies before whoever works (DGO-4662), read off his conversation by `desk.py`: the talk going by on his screen, his steps on the
  small one, a sheet for each task he is at (a touch opens it, `/go/<key>`), a cube for each picture, film and recording, the books for the
  context he holds. A cube shows the picture itself, and a touch opens it: `/media/<who>/<step>` in `app.py` asks Azaria's door for what that step
  opened (`/v1/sessions/{id}/media/{key}`), and only for what lies on a desk now; what the door does not hand over is a cube with a sign.
  `/api/world?desk=<rev>` sends only the desks that changed. **A command is never told**, only his own words for a step.
- `place.js` the clock (the DGO's own zone), the board over the entrance (`SKYCITY_NAME`), the gallery's ceiling, and `lens()`: how near the eye may see from each height.
- `start.js` the way in (DGO-4671): one flight from the sky (`PATH`) to a desk of his own in the gallery, and on into the telephone or the computer
  on it, which has the shape of the picture he holds, until the live page fills it (`deep`, post.js). `#out` or his «back» brings him out.
- `start.js` also lays what waits for him on that desk (`ask`, `PAPERS`; DGO-4670): his own browser asks the DGO's projects
  (`/timeline/book.json?p=me`, apps/project-pln/book.py), so this server never hears of a task. A touch on a sheet opens it on his screen.
- `people.py` whose desks stand beside his (DGO-4670): everybody the sign-in door named here in the last month, ten at most; who asked for the
  world in the last 25 seconds, or is a guest that `guests.py` knows by name, sits at his (`Folk`, start.js) and not on the terrace.
- `map.js` where one is (DGO-4738): the small map that turns with him, the whole one (key M), a place marked on it, and the way there on the floor.
  `chart.js` is how it looks (msg 9437): an island in lines and fills, a mark for every place. Its edges are asked of the floor and its walls are `ground.walls`,
  so what is built is on it by itself; the terrace and the pond are read off the floors as laid (`rims`), the road and the trees are in city.js's `plan`; a new room needs its name in
  `whereIs` and `labels` and its mark in `MARKS`. **Look at it 384 wide and in its first second before it is shown to anyone.** `paths.js` finds the way over the whole island, a helping a picture; `self.js` has the short one, to a chair.
- `self.js` the person himself: his figure (`#self`, key V), a long touch that points, every free chair (`free()` in main.js, `route()`), and
  what stands loose (`Loose`). **A chair that is for sitting on is given to `free()`; a thing that moves is never in hall.js** (its light is baked).
- `main.js` the screen: walking, the view from above, one zoom from a desk to the country's map (`nearer`), the tour, the card, and `take()`, which moves the people by what is true.
- `light.js` the light, computed once on the old Dell (`tools/bake_light.py`) and only read here. **hall.js or the sky changed: compute it
  again** (`tests/test_light.py` fails until then).
- `street.js` a house for another organisation, a bay for every app it shows. `address.js` its card, and the sheet of ours («הבית שלנו ברחוב»).
- `street_net.py` who else stands on the street, and our own house there (DGO-4702): the network is another app, `apps/skycity-net`, held by one
  DGO for all. An admin publishes: the name, the apps he picked one by one, and a door if he ticked it. The account and its key are
  `telling.js` a guest's card and the words of a tour; like the card of a house, brought when it is first asked for (`LATER` in shelf.py).
  `data/skycity/built/net/account.json`; one DGO of a herd holds it. Seen from outside: everyone. The door is that DGO's own console, where
  whoever comes signs in: **nobody is let into a DGO from here.**
- `post.js` a real page on a desk's screen, behind a hole in the picture, in the visitor's own sign-in: the console's desk by the entrance, and any app's.
  Every free desk is a computer too (DGO-4660): who sits down at one leans to its screen a second later and has the same page there, on a
  tall phone on a slate before the screen. One page for the whole world, and it goes with him (`lend`, `onto`); «חזרה לעולם» leans him back.
  «לשיחה איתו» on a card opens that conversation on the same screen in the air before him (`show`, DGO-4662); it is gone when he walks on.
  Its address carries the tile's name, `<alias>.<office>` (`named` in app.py): the app's id is a tile on its own DGO alone.
- `sound.js` steps, keys, wind. `green.js` the oaks and the lawn. `ar.js` «אצלי בחדר»: the same world on a shelf or as large as life, through the phone's camera
  (WebXR: Chrome on Android, no iPhone).
- `nest.js`, `scan.js` a person's own room (DGO-4580, `#/home`), scanned by his phone. **It stays in his browser (IndexedDB) and is sent nowhere.**
- `guests.py` who sits with the guests: every address that asked our sites, apps or doors for anything (`did`: page, knock, file), from the
  security app's reading of the edge on the herd's DGOs, never a client's. Person or robot is a judgement. `guests_all` is how many.
- `terrace.js` where they sit (DGO-4672): a table for a site, then benches round the pond, a bench out only while somebody sits on it. In his
  hands is what his browser says (`on`), beside him the sign of the site, app or door. Whoever is far is an instanced draw; the nearest few are
  handed to `Crew`. The Dell reads the sites' edge by vps1's `security` in `give:` (herd.yaml): **no line there, no guests.**
- `neighbours.py` the herd by the registry (never a client's), up when a door answers: one organisation is one building.
- `app.py` `GET /api/world` (who works, on what, what he does this minute, who the guests are, the herd) and `GET /api/resting` (the names of the rest).
- `land.js`, `dwelling.js`, `country.js` the whole country (DGO-4577), a second screen that comes only when it is asked for
  (`#/land`): the map, a building opened into rooms, the search. The chosen home is kept on his device alone (`sky.home`).
- `country.py` hands that country out of one file, `data/skycity/country/country.sqlite`: `/land/<version>/…` a tile, `POST /api/find` an
  address, or what stands at a point. **An address a person looks for is answered here and sent to nobody**, unlogged. No file: no country.
- `earth.js`, `earth.py` above the land, the whole Earth (NASA's globe, `vendor/earth-tiles.min.js`): its tiles from Mapterhorn by us,
  kept in `data/skycity/earth/`, with the world's towns (`tools/bake_earth.py`). What is looked for goes to no maker.
- `there.js` the streets and houses of any other place (DGO-4694): `land.js`' engine round that place, OpenStreetMap by OpenFreeMap (`town`)
- `talk.py` a person's words to Azaria at the reception (`POST /api/say`, `GET /api/said`): a new conversation at his door, its
  answer in the card and over his head. The browser holds a pass for its own conversation; no other can be written to.
- `shelf.py` how the files are handed out (read once, at the start), and the opening screen (DGO-4599). A module stands under
  `/static/<version>/`; after an update the old one answers 410 and the page opens again. Nothing the first screen says may move into a module.

## Where it runs

On the old Dell (`skycity: dell`, apps/computers/herd.yaml; the owner, msg 9119): the app, its builds and its test
pictures run on the Dell, never on the HP. The people stay the HP's conversations: the Dell's `.env` says `SKYCITY_AGENT_OFFICE=hp-laptop`, and `Door` takes that
Azaria's key from the Dell's own vault and reaches it over the link. Empty, the world is the Azaria of the DGO it runs on.
The hub gets it by name (`give: dell: vps1`), and the phone's app from the hub.

## Rules

- Nothing in the world is invented: a figure at a desk is a running conversation, the books are the context it holds, the
  words over his head are the last step it said. A thing with no source stays empty or is not there.
- What a conversation says is for admins only.
- The address is the place: `#/reception`, `#/work`, … (`PLACES`), `#/above`, `#/land`, `#/home`, `#/desk`; `/start` (`#/start`) is the way in.
- `?q=0|1|2` holds a quality (light, phone, full); without it a slow device draws fewer points by itself.

## Change it

- The city below: `tools/bake_city.py` (the municipality's survey, OpenStreetMap) → `city.bin`, `ground.webp`.
- The country: `tools/bake_country.py <sources> <out.sqlite> [read town ground names]` on the Dell. The
  file is data, never committed: a new office bakes it or takes it.
- A wall, a floor or a roof changed: `tools/holes.js` in the page says where the sky is seen through the building.
- Look at a change at a phone's size and a desk's. `tests/` checks each of these; `qa/qa.json` says what.
- `static/vendor/`: `tools/pack_vendor.sh`. Of three.js only the names in use are packed: a new `THREE.X` needs it run again (`tests/test_shelf.py` says so).
- A canvas that becomes a picture asks for `willReadFrequently`, or a phone low on memory keeps black walls.
