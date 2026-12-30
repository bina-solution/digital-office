# skycity-net — «רשת סקיי סיטי», the street everybody shares

DGO-4702 (the owner, msg 9269). Two apps, and they are not the same thing:

- **«סקיי סיטי»** (`apps/skycity`) is a DGO's own world: its building, its floors, its people. Every new DGO is given one.
- **This** is the one street all of them stand on: «שדרות ענן», a number for each organisation. One DGO holds it for all the others.

## What it knows, and what it never knows

- An **account** is an organisation: a short name, a key (kept here as a hash), a number. An organisation has one, whatever number of
  computers it runs on: it publishes from the DGO whose Sky City its people open.
- A **house** is what that organisation's admin chose to show: its name, the apps he picked for its front, and its **door**, the address of
  its own console. Whether it answers now is known by its beat, every four minutes; its lamps go out after fifteen.
- A house stands on the street when **two** agreed: its DGO published it, and whoever runs the network opened it. What was opened is that
  name and that door: another name or another door waits to be opened again, so nobody stands there in the name of a business that is not
  his, or sends people to a door that is not its.
- What is inside a house never comes here: no screens, no people, no conversations. Whoever goes in signs in at that DGO's own console.

## Its doors

`server.py` lists them. `/v1/…` is for DGOs: reading the city is open to everyone, the rest takes the organisation's key, and one address
opens five accounts an hour. `/api/accounts…` answers only from inside its own container, and that is the CLI:

    ./dgo skycity-net list
    ./dgo skycity-net open bina 1

Read the name and the door in `list` before you open. An organisation that lost its key: `remove` it, and it publishes again.

## Where a DGO finds it

`SKYCITY_NET_URL` of «סקיי סיטי», by default `http://skycity-net:8962`: the network beside it. A DGO elsewhere needs the public address of
the one that holds it, over https: a key travels there.

## Checks

`python3 apps/skycity-net/test_net.py`, and against the client's own code `python3 apps/skycity/tests/test_street_net.py`.
