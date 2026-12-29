-- meet_language — what the server says in a meeting's chat, in the DGO's language (DGO-3313): no English beside the
-- Hebrew on a Hebrew DGO, and no Hebrew before an American client's guests on an English one. One text holds both,
-- "<Hebrew>" .. OR .. "<English>" (string.format goes through it: first the Hebrew half's values, then the English
-- one's), and said(text, room) is the half to send. A text with one half is sent as it is: meet-start and
-- jibri/watch.py choose their language before they send.
-- The language is the DGO's one (.generated/registry/locale.json, mounted at /registry), read again every few seconds,
-- so a switch in Settings needs no restart. A room the services app opened (svc-…) is its English-speaking owner's, as
-- in web/custom-config.js.
local OR = "\31";
local FILE = os.getenv("OFFICE_LOCALE_FILE") or "/registry/locale.json";
local active, read_at = "he", 0;

local function language(room)
    if room and room.jid and room.jid:match("^svc%-") then return "en"; end
    local now = os.time();
    if now - read_at >= 5 then
        read_at = now;
        local file = io.open(FILE, "r");
        if file then
            active = (file:read("*a") or ""):match('"active"%s*:%s*"(%a+)"') or active;
            file:close();
        end
    end
    return active;
end

local function said(text, room)
    local at = text:find(OR, 1, true);
    if not at then return text; end
    if language(room) == "he" then return (text:sub(1, at - 1)); end
    return (text:sub(at + 1));
end

return { OR = OR, said = said };
