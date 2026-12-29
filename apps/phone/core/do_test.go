package phone

import (
	"encoding/json"
	"strings"
	"testing"
)

func group(t *testing.T, raw string) ([]any, string, string) {
	t.Helper()
	var v any
	if err := json.Unmarshal([]byte(raw), &v); err != nil {
		t.Fatal(err)
	}
	return steps(v)
}

func TestAGroupOfStepsReachesThePhoneAsAsked(t *testing.T) {
	out, what, wrong := group(t, `[
		{"do":"use","app":"music","act":"search","q":"זושא הנני","say":"מחפש במיוזיק","next":"בוחר את השיר"},
		{"do":"tap","to":"Songs","expect":"Zusha"},
		{"do":"type","text":"שלום","to":"הודעה","enter":true},
		{"do":"open","app":"ramilevy"},
		{"do":"done","say":"מתנגן","at":[0,1880,1080,2064]}]`)
	if wrong != "" || len(out) != 5 {
		t.Fatalf("refused: %q %v", wrong, out)
	}
	first := out[0].(map[string]any)
	if first["do"] != "open" || first["how"] != "view" || !strings.HasPrefix(first["uri"].(string), "https://music.youtube.com/search?q=") || first["say"] != "מחפש במיוזיק" {
		t.Errorf("an app's own door: %v", first)
	}
	if p := out[3].(map[string]any)["package"]; p != "com.superup.ramilevy" {
		t.Errorf("an app by its short name: %v", p)
	}
	if what != "use music search, tap, type, open com.superup.ramilevy, done" {
		t.Errorf("the log's words: %q", what)
	}
}

func TestTheLogOfAGroupHoldsNoneOfItsWords(t *testing.T) {
	_, what, _ := group(t, `[{"do":"type","text":"הסוד שלי","to":"אמא","say":"כותב לאמא"},{"do":"tap","to":"אמא"}]`)
	if strings.Contains(what, "סוד") || strings.Contains(what, "אמא") {
		t.Errorf("the owner's words are in the log: %q", what)
	}
}

func TestAGroupWithOneWrongStepIsRefusedWhole(t *testing.T) {
	for _, raw := range []string{
		`[]`, `{}`, `[{"do":"pay","to":"x"}]`, `[{"do":"tap"}]`, `[{"do":"tap","to":""}]`, `[{"do":"tap","to":"x","x":5}]`,
		`[{"do":"tap","to":"x","nth":1.5}]`, `[{"do":"tap","to":"x","risk":"none"}]`, `[{"do":"key","key":"power"}]`,
		`[{"do":"open","app":"not a package"}]`, `[{"do":"use","app":"chrome","act":"go","q":"http://localhost:8080"}]`,
		`[{"do":"use","app":"music","act":"pause"}]`, `[{"do":"ask","say":"מה?","options":[]}]`, `[{"do":"done","say":"x","at":[1,2]}]`,
		`[{"do":"open","package":"com.a.b","app":"com.a.b"}]`, `[{"do":"open","app":"com.a.b","uri":"intent://x"}]`,
		`[{"do":"say","say":"` + strings.Repeat("א", 121) + `"}]`,
		`[` + strings.TrimSuffix(strings.Repeat(`{"do":"enter"},`, mostSteps+1), ",") + `]`,
	} {
		if out, _, wrong := group(t, raw); wrong == "" {
			t.Errorf("%s was let through: %v", raw, out)
		}
	}
}
