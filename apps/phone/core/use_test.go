package phone

import "testing"

func TestAskOfIsTheAppsOwnDoor(t *testing.T) {
	for _, c := range []struct{ app, act, q, key, want string }{
		{"waze", "go", "רמי לוי תלפיות", "uri", "https://waze.com/ul?q=%D7%A8%D7%9E%D7%99%20%D7%9C%D7%95%D7%99%20%D7%AA%D7%9C%D7%A4%D7%99%D7%95%D7%AA&navigate=yes"},
		{"maps", "go", "a&b", "uri", "google.navigation:q=a%26b"},
		{"music", "play", " הנני זושא ", "q", "הנני זושא"},
		{"music", "video", "https://www.youtube.com/watch?v=GquoPOIRlrk&t=3", "uri", "https://music.youtube.com/watch?v=GquoPOIRlrk"},
		{"youtube", "play", "https://youtu.be/-JLCWfV3jms", "uri", "https://www.youtube.com/watch?v=-JLCWfV3jms"},
		{"chrome", "go", "example.com/a", "uri", "https://example.com/a"},
		{"chrome", "go", "example.com/in?next=https://a.com", "uri", "https://example.com/in?next=https://a.com"},
		{"youtube", "play", "youtube.com/shorts/GquoPOIRlrk", "uri", "https://www.youtube.com/watch?v=GquoPOIRlrk"},
		{"youtube", "play", "GquoPOIRlrk", "uri", "https://www.youtube.com/watch?v=GquoPOIRlrk"},
		{"waze", "go", "32.06, 34.78", "uri", "https://waze.com/ul?ll=32.06%2C34.78&navigate=yes"},
	} {
		got, ok := askOf(c.app, c.act, c.q)
		if !ok || got[c.key] != c.want || got["package"] == "" {
			t.Errorf("%s %s %q: %v %v, want %s", c.app, c.act, c.q, got, ok, c.want)
		}
	}
}

func TestAskOfRefusesWhatIsNotAnAct(t *testing.T) {
	for _, c := range [][3]string{
		{"waze", "go", ""}, {"waze", "play", "x"}, {"bank", "go", "x"}, {"ramilevy", "search", "חלב"},
		{"chrome", "go", "javascript://x/%0aalert(1)"}, {"chrome", "go", "file:///sdcard/x"}, {"chrome", "go", "intent://x"},
		{"chrome", "go", "http://console.localhost:8080"}, {"chrome", "go", "127.0.0.1:8080"}, {"chrome", "go", "http://127.1/"},
		{"chrome", "go", "http://[::1]:8080"}, {"chrome", "go", "http://2130706433"}, {"chrome", "go", "LOCALHOST."},
		{"youtube", "play", "a song"}, {"youtube", "play", "https://evil.example/watch?v=GquoPOIRlrk"}, {"maps", "go", "a\nb"},
	} {
		if got, ok := askOf(c[0], c[1], c[2]); ok {
			t.Errorf("%v was let through: %v", c, got)
		}
	}
}

func TestAPlayersKeyTakesNoWords(t *testing.T) {
	got, ok := askOf("music", "pause", " ")
	if !ok || got["how"] != "media" || got["key"] != "pause" {
		t.Fatalf("pause: %v %v", got, ok)
	}
	if got, ok := askOf("music", "next", "a song"); ok {
		t.Fatalf("words went with a key: %v", got)
	}
}
