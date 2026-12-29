-- mod_meet_no_picture — apps/meet: tells a recorded room that its recording shows nothing
-- (MEET-53, the owner 2026-11-21: «תראה שדווחת באג מפורט שאין מצב שזה יקרה שוב»).
--
-- WHAT HAPPENED. On 2026-11-20 (room bina-261120-uhwuwt, 72 minutes) two people sat at one laptop at
-- the shop and went through the cap calculator piece by piece: «this one», «here», «let's do save». The
-- laptop was in the meeting with its microphone only — no camera, and nobody pressed «Share screen».
-- jicofo's log has the host's sources as `audio=[565925452], video=[]` for the whole call, and the
-- recording is 72 minutes of a purple «AA» circle on black. Every number they pointed at is gone from
-- the record; what was on the screen had to be rebuilt afterwards from the edge's access log and the
-- app's database. Nothing during the call said the recording saw nothing.
--
-- THE GUARD. Every TICK seconds, for each room being recorded (jicofo's jibri-recording-status «on» or
-- «pending»), it reads each person's presence (SourceInfo — what Jitsi's clients write about their
-- own tracks; mod_meet_silent_mic and mod_meet_share_notice read the same) and asks one thing: does
-- ANYONE send a picture — a video source (`<endpoint>-v<n>`: the camera, or a shared screen) that is
-- not muted? When nobody has for MEET_NO_PICTURE_SECONDS (60) since the recording was seen on, every
-- person in the room gets a room message (the kind that pops up on the page and in the phone apps) with
-- the fix: press «Share screen» if something is being shown on a computer, or turn a camera on. While it
-- stays empty it is said again every MEET_NO_PICTURE_REPEAT_SECONDS (300): one warning that is closed
-- and forgotten is how a 72-minute recording stays empty. When a picture appears, «✅» once.
--
-- The page shows its own amber banner with «Share screen» and «Camera» buttons (web/plugin.head.html,
-- «THE NO-PICTURE BANNER»); this message is what the phone apps and a page that blocks it get.
-- A client that writes no SourceInfo at all is counted as showing a picture (nothing is claimed about
-- it). Not for jicofo, the recorder, or jicofo's health-check rooms. Loaded on the conference MUC
-- component (XMPP_MUC_MODULES). Off with MEET_NO_PICTURE_SECONDS=0.
local st = require "util.stanza";
local json = require "cjson.safe";
local util = module:require "util";
local is_focus = util.is_focus;
local is_jibri = util.is_jibri;
local is_healthcheck_room = util.is_healthcheck_room;
local get_focus_occupant = util.get_focus_occupant;

local AFTER = tonumber(os.getenv("MEET_NO_PICTURE_SECONDS") or "") or 60;
if AFTER <= 0 then
    module:log("info", "the no-picture guard is off (MEET_NO_PICTURE_SECONDS=%s)", tostring(AFTER));
    return;
end
local REPEAT = tonumber(os.getenv("MEET_NO_PICTURE_REPEAT_SECONDS") or "") or 300;
local TICK = 10;

local lang = module:require "meet_language";
local said, OR = lang.said, lang.OR;
local SENDER = "פגישות לשכה" .. OR .. "DGO Meetings";
local EMPTY = "📺 ההקלטה לא רואה כלום — כבר %s אף אחד לא משתף מסך ואף מצלמה לא פתוחה, וההקלטה מראה רק עיגול עם שם."
    .. " אם מראים משהו על מחשב (מחשבון, מסמך, אתר) — לחצו «שיתוף מסך» (סמל המסך בסרגל התחתון) ובחרו את החלון; אחרת מה שרואים לא יישמר."
    .. " בטלפון: שיתוף מסך בתפריט «עוד» (⋯), או הפעילו מצלמה."
    .. OR .. "📺 The recording sees nothing — for %s nobody has shared a screen and no camera is on; it records only a name in a circle."
    .. " If you are showing something on a computer, click «Share screen» (the screen icon in the bottom bar) and pick the window, or what you see will not be kept."
    .. " On a phone: Share screen in the «More» (⋯) menu, or turn a camera on.";
local BACK = "✅ ההקלטה רואה עכשיו תמונה (%s)." .. OR .. "✅ The recording now has a picture (%s).";

local function person(occupant)
    return not is_focus(occupant.nick) and not is_jibri(occupant);
end

local function name_of(room, occupant)
    local presence = occupant:get_presence();
    local nick = presence and presence:get_child_text("nick", "http://jabber.org/protocol/nick");
    return (nick and nick ~= "") and nick or said("משתתף" .. OR .. "Participant", room);
end

-- What this person sends as picture: "screen" (an unmuted desktop source), "camera" (an unmuted
-- camera), "none" (no unmuted video source), or "unknown" (a client that writes no SourceInfo).
local function picture(occupant)
    local presence = occupant:get_presence();
    local text = presence and presence:get_child_text("SourceInfo");
    local sources = text and json.decode(text);
    if type(sources) ~= "table" then return "unknown"; end
    local found = "none";
    for name, source in pairs(sources) do
        if type(name) == "string" and name:match("%-v%d+$") and type(source) == "table" and source.muted == false then
            if source.videoType == "desktop" then return "screen"; end
            found = "camera";
        end
    end
    return found;
end

-- Is the room being recorded? jicofo says so in its own presence ("pending" while the recorder joins).
local function recorded(room)
    local focus = get_focus_occupant(room);
    local presence = focus and focus:get_presence();
    local status = presence and presence:get_child("jibri-recording-status", "http://jitsi.org/protocol/jibri");
    return status ~= nil and (status.attr.status == "on" or status.attr.status == "pending");
end

-- A live room message from the room itself: the page and the phone apps pop it up (mod_meet_share_notice).
local function tell_all(room, message)
    for _, occupant in room:each_occupant() do
        if person(occupant) then
            for real_jid in occupant:each_session() do
                room:route_stanza(st.message({ from = room.jid, to = real_jid, type = "groupchat" })
                    :tag("body"):text(said(message, room)):up()
                    :tag("display-name", { xmlns = "http://jitsi.org/protocol/display-name" }):text(said(SENDER, room)):up());
            end
        end
    end
end

local function minutes(seconds)
    local m = math.floor(seconds / 60 + 0.5);
    if m < 2 then return ("%d שניות"):format(math.floor(seconds)), ("%d s"):format(math.floor(seconds)); end
    return ("%d דקות"):format(m), ("%d min"):format(m);
end

local function check(room, now)
    if not recorded(room) then room.meet_picture = nil; return; end
    local s = room.meet_picture or { since = now };
    local shown, who = nil, nil;
    local people = 0;
    for _, occupant in room:each_occupant() do
        if person(occupant) then
            people = people + 1;
            local p = picture(occupant);
            if p ~= "none" then shown, who = p, name_of(room, occupant); break; end
        end
    end
    if people == 0 then room.meet_picture = nil; return; end
    if shown then
        if s.told_at then
            local what = shown == "screen" and ("המסך של " .. who) or shown == "camera" and ("המצלמה של " .. who) or who;
            local what_en = shown == "screen" and (who .. "'s screen") or shown == "camera" and (who .. "'s camera") or who;
            tell_all(room, BACK:format(what, what_en));
            module:log("info", "%s: the recording has a picture again (%s, %s) after %d s without one", room.jid, shown, who, now - s.since);
        end
        room.meet_picture = { since = now };
        return;
    end
    if now - s.since >= AFTER and (not s.told_at or now - s.told_at >= REPEAT) then
        local he, en = minutes(now - s.since);
        tell_all(room, EMPTY:format(he, en));
        s.told_at = now;
        module:log("warn", "%s: recorded for %d s and nobody sends a picture (no unmuted camera or screen in any SourceInfo) — told the room",
            room.jid, now - s.since);
    end
    room.meet_picture = s;
end

module:add_timer(TICK, function ()
    local muc = prosody.hosts[module.host] and prosody.hosts[module.host].modules.muc;
    if muc and muc.each_room then
        local now = os.time();
        for room in muc.each_room() do
            if not is_healthcheck_room(room.jid) then
                local ok, err = pcall(check, room, now);
                if not ok then module:log("error", "%s: %s", room.jid, tostring(err)); end
            end
        end
    end
    return TICK;
end);

module:log("info", "the no-picture guard: a recorded room where nobody shares a screen or a camera for %d s is told, again every %d s",
    AFTER, REPEAT);
