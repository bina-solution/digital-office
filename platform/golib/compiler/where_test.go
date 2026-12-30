package compiler

// whereYouRun (DGO-3636, the owner's msg 5735: «המחשב הלבן זה המחשב שאתה רץ עליו»): asked about «המחשב הלבן», Azaria did
// not know it is the machine it runs on — the index said what is installed and never where. The index now says which
// office this is and every name people call it, from .env and apps/computers/herd.yaml, as reconcile.py says it.

import (
	"bytes"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// whereHerd is a herd file of two offices, and a client of the same name as an office's alias that is never this one.
const whereHerd = "herd: Bina Solutions\noffices:\n  white-laptop:\n    aliases: [hp-laptop, hp, white]\n" +
	"    label: {he: המחשב הלבן, en: HP}\n  vps1:\n    label: vps1\nclients:\n  hp-laptop:\n" +
	"    label: a client of the same name, never this office\n"

func TestAgentContextSaysWhereItRuns(t *testing.T) {
	real, err := os.ReadFile(filepath.Join(officeRoot(t), stateName))
	if err != nil {
		t.Fatal(err)
	}
	c := renderCase{name: "where", argv: []string{"render"}, files: map[string]string{
		".env": "BUSINESS_NAME=Bina\nDGO_OFFICE_ID= HP-Laptop \n", "apps/computers/herd.yaml": whereHerd}}
	dir := generatorTree(t, c, withoutPublish(string(real)))
	var out, errb bytes.Buffer
	if code := genCmds["render"](dir, nil, &out, &errb); code != 0 {
		t.Fatalf("render: exit %d\n%s%s", code, out.String(), errb.String())
	}
	reg := filepath.Join(dir, ".generated", "registry")
	md, err := os.ReadFile(filepath.Join(reg, "agent-context.md"))
	if err != nil {
		t.Fatal(err)
	}
	section := "## איפה אתה רץ — where you run\n\n" +
		"- This office's herd id is `HP-Laptop` (`DGO_OFFICE_ID` in .env): the herd's office `white-laptop`" +
		" in apps/computers/herd.yaml, named «המחשב הלבן» (HP).\n" +
		"- The names people call this machine: המחשב הלבן · HP · white-laptop · hp-laptop · hp · white —" +
		" whoever says one of them means the machine you run on.\n\n## "
	if !strings.Contains(string(md), " app(s) with a brief: ") || !strings.Contains(string(md), section) {
		t.Errorf("agent-context.md does not say where the agent runs, before the apps:\n%s", md)
	}
	raw, err := os.ReadFile(filepath.Join(reg, "agent-context.json"))
	if err != nil {
		t.Fatal(err)
	}
	var doc struct {
		Where struct {
			Office     string   `json:"office"`
			HerdOffice *string  `json:"herd_office"`
			Names      []string `json:"names"`
			Text       string   `json:"text"`
		} `json:"where"`
	}
	if err := json.Unmarshal(raw, &doc); err != nil {
		t.Fatal(err)
	}
	w := doc.Where
	if w.Office != "HP-Laptop" || w.HerdOffice == nil || *w.HerdOffice != "white-laptop" ||
		strings.Join(w.Names, "|") != "המחשב הלבן|HP|white-laptop|hp-laptop|hp|white" ||
		w.Text+"\n\n## " != section {
		t.Errorf("agent-context.json's where: %+v", w)
	}
}

func TestWhereYouRunMatchesPython(t *testing.T) {
	render := []string{"render"}
	runRenderCases(t, []renderCase{
		{name: "where you run: the herd file as committed, on the HP's own id", argv: render,
			files: map[string]string{".env": "BUSINESS_NAME=Bina\nDGO_OFFICE_ID=hp-laptop\n"}},
		{name: "where you run: an alias of the herd's office, in another case, spaces around it", argv: render,
			files: map[string]string{".env": "BUSINESS_NAME=Bina\nDGO_OFFICE_ID= HP-Laptop \nDGO_HERD=bina SOLUTIONS\n",
				"apps/computers/herd.yaml": whereHerd}},
		{name: "where you run: a label that is one word, the office's own id", argv: render,
			files: map[string]string{".env": "DGO_OFFICE_ID=vps1\n", "apps/computers/herd.yaml": whereHerd}},
		{name: "where you run: an office of another herd is none of these, whatever it is called", argv: render,
			files: map[string]string{".env": "DGO_OFFICE_ID=hp-laptop\nDGO_HERD=Someone Else\n", "apps/computers/herd.yaml": whereHerd}},
		{name: "where you run: no id, never a guess", argv: render,
			files: map[string]string{".env": "BUSINESS_NAME=Bina\nDGO_HERD=Bina Solutions\n", "apps/computers/herd.yaml": whereHerd}},
		{name: "where you run: odd offices — a number, a bad id and a list skipped; odd aliases and labels", argv: render,
			files: map[string]string{".env": "DGO_OFFICE_ID=odd-1\nDGO_HERD=Another\n", "apps/computers/herd.yaml": "herd: 7\n" +
				"offices:\n  7: {aliases: [odd-1]}\n  Bad_Id: {aliases: [odd-1]}\n  listed: [odd-1]\n" +
				"  odd:\n    aliases: [odd-1, 7, Bad, odd-1, null, odd]\n    label: {he: '  ', en: 2024}\n" +
				"  odd-2: {aliases: [odd-1]}\n"}},
		{name: "where you run: a label the same in both languages, and one in English alone", argv: render,
			files: map[string]string{".env": "DGO_OFFICE_ID=twin\n", "apps/computers/herd.yaml": "offices:\n" +
				"  twin:\n    label: {he: ' Twin ', en: Twin}\n  en-only:\n    aliases: [twin]\n    label: {en: Only}\n"}},
		{name: "where you run: the English label alone", argv: render,
			files: map[string]string{".env": "DGO_OFFICE_ID=en-only\n", "apps/computers/herd.yaml": "offices:\n" +
				"  en-only:\n    label: {en: Only}\n    aliases: hp\n"}},
		{name: "where you run: the herd's name folded for ASCII letters alone (a final Σ is not ς here)", argv: render,
			files: map[string]string{".env": "DGO_OFFICE_ID=VPS1\nDGO_HERD=οδοσ\n", "apps/computers/herd.yaml": "herd: ΟΔΟΣ\n" +
				"offices:\n  vps1: {label: vps1}\n"}},
		// each names hp-laptop and is refused for one fault elsewhere: a reader that let the fault pass would find the
		// office — the first case is the same file without its fault, and finds it
		{name: "where you run: the file the refusals below are made from, without a fault, names the office", argv: render,
			files: map[string]string{".env": "DGO_OFFICE_ID=hp-laptop\n", "apps/computers/herd.yaml": whereOurs + "clients: [x]\n"}},
		{name: "where you run: a herd file PyYAML refuses names no office", argv: render,
			files: map[string]string{".env": "DGO_OFFICE_ID=hp-laptop\n", "apps/computers/herd.yaml": whereOurs + "clients: [x\n"}},
		{name: "where you run: a herd file not UTF-8 names no office", argv: render,
			files: map[string]string{".env": "DGO_OFFICE_ID=hp-laptop\n", "apps/computers/herd.yaml": whereOurs + "# \xff\n"}},
		{name: "where you run: no herd file names no office", argv: render,
			files: map[string]string{".env": "DGO_OFFICE_ID=hp-laptop\n", "apps/computers/herd.yaml": removed}},
	})
}

// whereOurs is a herd file that names hp-laptop, for the refusals above.
const whereOurs = "offices:\n  white-laptop: {aliases: [hp-laptop]}\n"
