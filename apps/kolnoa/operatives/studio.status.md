---
id: studio.status
title: The film studio — how many projects, which tools are ready, and on which DGO it runs
title_he: מצב אולפן הסרטים
when:
  - מה מצב אולפן הסרטים
  - האולפן של קולנוע עובד
  - כמה פרויקטים יש בקולנוע
  - איפה רץ אולפן הסרטים
  - kolnoa status
  - film studio status
inputs: {}
reaches_people: false
link: false
check: 'the count of projects with the load and the disk, one line per tool with what serves it, then whether the studio runs here or on which DGO'
---
1. `./dgo kolnoa status` — read only.
2. Line one: `projects N under <folder>`, then the machine's `load` and `disk`. Numbers as they are.
3. One line per tool (hyperframes, chatterbox, fluidsynth, whisper, html-vector, blender) with the image or the app that serves it. `ready` means it is usable here now; an image named is what it would run in.
4. The last line says where the studio is. «not running here — the herd runs it on <DGO>» is not a fault: say on which DGO it runs, and that its own state is `./dgo via <DGO> kolnoa status`, as the line gives it.
5. `projects 0` on a DGO where the studio does not run says nothing about the films: they are on the DGO that runs it.
6. This only reads. Nothing is rendered or started.
